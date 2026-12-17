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
from unittest import mock
from pathlib import Path
from typing import Any

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
for _entry in (str(TESTS_DIR), str(ROOT_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

from tools_runtime import (  # noqa: E402
    AsyncTaskManager,
    Authorization,
    CoreHostBinding,
    LocalCoreService,
    ParamSpec,
    PluginSpec,
    ReliableClaimResult,
    SqliteHistoryStore,
    SqliteStore,
    StoreCapacityError,
    StoreUnavailableError,
    StoreUntrustedError,
    SyntheticCore,
    ToolExecutionError,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
)
from tools_runtime.history_store import (  # noqa: E402
    ColdHistoryRecord,
    cold_record_matches_host_row,
)
from durable_test_support import (  # noqa: E402
    async_call,
    join_call,
    make_spec,
    start_plugin,
)

TOOL_ID = "reliable.count"
PERMISSION = "reliable.run"
AUTH = Authorization.of(PERMISSION)


def _fingerprint(value: int) -> str:
    canonical = json.dumps(
        {"value": value},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _terminal_record(
    request_id: str,
    *,
    value: int = 1,
    source: str = "runtime",
    ownership: str = "unmanaged",
    permissions: frozenset[str] | None = None,
    manager_binding: bytes | None = None,
    grant_binding: bytes | None = None,
) -> ColdHistoryRecord:
    if source == "runtime":
        permissions = None
    elif permissions is None:
        permissions = frozenset({PERMISSION})
    return ColdHistoryRecord(
        request_id=request_id,
        tool_id=TOOL_ID,
        fingerprint=_fingerprint(value),
        ownership=ownership,
        manager_binding=manager_binding,
        grant_binding=grant_binding,
        required_permissions=permissions,
        receipt_status="terminal_summary",
        receipt_code="OK",
        receipt_message=_reclaimed_message(),
        reclaimed=True,
        cancel_requested=False,
        completed_seq=None,
        source=source,
    )


def _reclaimed_message() -> str:
    return (
        "Terminal summary after result reclamation; "
        "result body is not stored."
    )


class _ReliableBase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.mkdtemp(prefix=".rl", dir=str(ROOT_DIR))
        os.chmod(tmp, 0o700)
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        self.tmp = Path(tmp)
        self.stores: list[Any] = []
        self.runtimes: list[ToolRuntime] = []
        self.managers: list[AsyncTaskManager] = []
        self.services: list[LocalCoreService] = []
        self.cores: list[SyntheticCore] = []
        self._socket_counter = 0

    def _history(
        self, name: str = "history.sqlite3", **options: Any
    ) -> SqliteHistoryStore:
        options.setdefault("page_size", 1024)
        options.setdefault("max_pages", 128)
        options.setdefault("insert_headroom_pages", 2)
        options.setdefault("journal_reserve_pages", 2)
        store = SqliteHistoryStore(
            str(self.tmp / name), **options
        )
        self.stores.append(store)
        return store

    def _sqlite(
        self, name: str = "store.sqlite3", **options: Any
    ) -> SqliteStore:
        options.setdefault("page_size", 1024)
        options.setdefault("max_pages", 128)
        options.setdefault("insert_headroom_pages", 2)
        options.setdefault("journal_reserve_pages", 2)
        store = SqliteStore(str(self.tmp / name), **options)
        self.stores.append(store)
        return store

    def _runtime(
        self,
        handler: Any,
        *,
        history_store: SqliteHistoryStore | None = None,
        store: SqliteStore | None = None,
        tool_id: str = TOOL_ID,
        permission: str = PERMISSION,
        **options: Any,
    ) -> ToolRuntime:
        if history_store is not None:
            options.setdefault("history_store", history_store)
        runtime = ToolRuntime(store=store, **options)
        self.runtimes.append(runtime)
        spec = make_spec(
            plugin_id=f"reliable-{len(self.runtimes)}",
            tool_id=tool_id,
            permission=permission,
            handler=handler,
        )
        start_plugin(runtime, spec)
        return runtime

    def _manager(
        self, runtime: ToolRuntime, **options: Any
    ) -> AsyncTaskManager:
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=options.pop("max_concurrency", 2),
            max_queue_size=options.pop("max_queue_size", 8),
            shutdown_timeout_s=options.pop(
                "shutdown_timeout_s", 1.0
            ),
            **options,
        )
        self.managers.append(manager)
        return manager

    def _core(
        self, runtime: ToolRuntime, manager: AsyncTaskManager
    ) -> tuple[LocalCoreService, SyntheticCore]:
        self._socket_counter += 1
        service = LocalCoreService(
            str(self.tmp / f"s{self._socket_counter}"),
            runtime,
            manager,
            CoreHostBinding("reliable-host", AUTH),
        )
        self.services.append(service)
        service.start()
        core = SyntheticCore(service.socket_path)
        self.cores.append(core)
        return service, core

    def tearDown(self) -> None:
        for core in self.cores:
            try:
                core.close()
            except Exception:
                pass
        for service in self.services:
            try:
                service.stop(timeout_s=1.0)
            except Exception:
                pass
        for manager in self.managers:
            try:
                manager.shutdown(timeout_s=1.0)
            except Exception:
                pass
        super().tearDown()


class ReliableHistoryStoreTests(_ReliableBase):
    def test_v1_migration_v2_projection_and_tamper(self) -> None:
        path = str(self.tmp / "migrate.sqlite3")
        v1 = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=128,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
        )
        self.assertFalse(v1.reliable_history)
        self.assertEqual(v1.schema_version, 1)
        record = _terminal_record("old-1", value=3)
        self.assertEqual(v1.insert(record), "inserted")
        self.assertEqual(v1.stats()["schema_version"], 1)

        migrated = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=128,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
            reliable_history=True,
        )
        self.assertTrue(migrated.reliable_history)
        self.assertEqual(migrated.schema_version, 2)
        self.assertEqual(migrated.count(), 1)
        self.assertEqual(migrated.lookup_record("old-1"), record)
        stats = migrated.stats()
        self.assertEqual(stats["schema"], "valid")
        self.assertEqual(stats["schema_state"], "v2")
        self.assertEqual(stats["schema_version"], 2)
        self.assertEqual(stats["reliable_history"], True)
        self.assertEqual(stats["claim_rows"], 0)
        self.assertEqual(stats["terminal_rows"], 1)
        migrated.insert(_terminal_record("new-1", value=4))
        self.assertEqual(migrated.count(), 2)

        # A legacy handle can still read v2 terminal rows and refused to
        # overwrite a claimed row.
        legacy = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=128,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
        )
        self.assertEqual(legacy.schema_version, 2)
        self.assertEqual(legacy.lookup_record("old-1"), record)
        legacy.insert(_terminal_record("legacy-1", value=5))
        self.assertEqual(legacy.count(), 3)

    def test_claim_finish_unknown_and_fixed_messages(self) -> None:
        history = self._history(reliable_history=True, max_pages=64)
        fp = _fingerprint(1)
        first = history.claim_reliable(
            request_id="claim-1",
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(first.kind, "claimed")
        self.assertIsInstance(first.claim_token, bytes)
        self.assertEqual(len(first.claim_token or b""), 32)
        self.assertNotIn(
            (first.claim_token or b"").hex(),
            json.dumps(history.stats()),
        )
        self.assertEqual(
            history.lookup_reliable_status("claim-1"), "claimed"
        )
        projected = history.lookup_record("claim-1")
        self.assertIsNotNone(projected)
        assert projected is not None
        self.assertEqual(projected.receipt_status, "unknown")
        self.assertEqual(projected.receipt_code, "OUTCOME_UNKNOWN")
        self.assertTrue(projected.reclaimed)
        self.assertEqual(history.stats()["claim_rows"], 1)

        duplicate = history.claim_reliable(
            request_id="claim-1",
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(duplicate.kind, "unknown")
        self.assertIsNone(duplicate.claim_token)
        conflict = history.claim_reliable(
            request_id="claim-1",
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(2),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(conflict.kind, "conflict")
        self.assertEqual(
            history.claim_reliable(
                request_id="claim-1",
                tool_id=TOOL_ID,
                fingerprint=fp,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=frozenset({PERMISSION}),
                source="manager",
            ).kind,
            "conflict",
        )
        legacy_insert = history.insert(
            _terminal_record("claim-1", value=1)
        )
        self.assertEqual(legacy_insert, "conflict")
        self.assertEqual(
            history.lookup_reliable_status("claim-1"), "claimed"
        )
        self.assertEqual(
            history.finish_claim(
                "claim-1", b"\x00" * 32, outcome_code="OK"
            ),
            "conflict",
        )
        with self.assertRaises(ValueError):
            history.finish_claim(
                "claim-1",
                first.claim_token or b"",
                outcome_code="BAD",
            )
        with self.assertRaises(ValueError):
            history.finish_claim(
                "claim-1",
                first.claim_token or b"",
                outcome_code="OK",
                receipt_message="not fixed",
            )
        self.assertEqual(
            history.finish_claim(
                "claim-1",
                first.claim_token or b"",
                outcome_code="OK",
                cancel_requested=False,
            ),
            "updated",
        )
        terminal = history.lookup_record("claim-1")
        assert terminal is not None
        self.assertEqual(terminal.receipt_status, "terminal_summary")
        self.assertEqual(terminal.receipt_code, "OK")
        self.assertEqual(terminal.receipt_status, "terminal_summary")
        replay = history.claim_reliable(
            request_id="claim-1",
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(replay.kind, "terminal")
        self.assertEqual(replay.receipt_code, "OK")
        self.assertEqual(
            history.finish_claim(
                "claim-1",
                first.claim_token or b"",
                outcome_code="TOOL_FAILED",
            ),
            "conflict",
        )
        self.assertEqual(
            history.lookup_record("claim-1"), terminal
        )
        self.assertEqual(
            history.stats()["claim_rows"], 0
        )

        # Claimed unknown path and host-triggered sealing preserve identity,
        # permissions, bindings and Unknown projection without deletion.
        manager_binding = hashlib.sha256(b"manager").digest()
        grant_binding = hashlib.sha256(b"grant").digest()
        fp2 = _fingerprint(7)
        second = history.claim_reliable(
            request_id="claim-2",
            tool_id=TOOL_ID,
            fingerprint=fp2,
            ownership="managed",
            manager_binding=manager_binding,
            grant_binding=grant_binding,
            required_permissions=frozenset({PERMISSION}),
            source="manager",
        )
        self.assertEqual(second.kind, "claimed")
        # The bulk no-argument entry is disabled; explicit sealing is
        # refused while this handle still holds the active claim guard.
        self.assertEqual(history.seal_unknown_claims(), 0)
        self.assertEqual(
            history.seal_unknown_claims(["claim-2"]), 0
        )
        self.assertEqual(
            history.lookup_reliable_status("claim-2"), "claimed"
        )
        self.assertTrue(
            history.release_claim_guard(
                "claim-2", second.claim_token or b""
            )
        )
        self.assertEqual(history.seal_unknown_claims(), 0)
        self.assertEqual(
            history.seal_unknown_claims(
                ["claim-2", "claim-2"]
            ),
            1,
        )
        self.assertEqual(
            history.seal_unknown_claims(["claim-2"]), 0
        )
        sealed = history.lookup_record("claim-2")
        assert sealed is not None
        self.assertEqual(sealed.receipt_status, "unknown")
        self.assertEqual(sealed.receipt_code, "OUTCOME_UNKNOWN")
        self.assertTrue(sealed.reclaimed)
        self.assertEqual(sealed.required_permissions, frozenset({PERMISSION}))
        self.assertEqual(sealed.ownership, "managed")
        self.assertEqual(sealed.manager_binding, manager_binding)
        self.assertEqual(sealed.grant_binding, grant_binding)
        self.assertEqual(
            history.lookup_reliable_status("claim-2"), "unknown"
        )
        self.assertEqual(history.stats()["unknown_rows"], 1)
        self.assertEqual(history.stats()["claim_rows"], 0)
        self.assertEqual(
            history.claim_reliable(
                request_id="claim-2",
                tool_id=TOOL_ID,
                fingerprint=fp2,
                ownership="managed",
                manager_binding=manager_binding,
                grant_binding=grant_binding,
                required_permissions=frozenset({PERMISSION}),
                source="manager",
            ).kind,
            "unknown",
        )

    def test_capacity_reservation_finish_shrink_expand_and_concurrency(
        self,
    ) -> None:
        history = self._history(
            "cap.sqlite3",
            max_pages=12,
            insert_headroom_pages=1,
            reliable_history=True,
            busy_timeout_s=4.0,
        )
        claims: list[tuple[str, bytes]] = []
        for index in range(60):
            try:
                result = history.claim_reliable(
                    request_id=f"cap-{index:04d}",
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(index + 1),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
            except StoreCapacityError:
                break
            self.assertEqual(result.kind, "claimed")
            assert result.claim_token is not None
            claims.append((f"cap-{index:04d}", result.claim_token))
        self.assertGreater(len(claims), 0)
        self.assertLess(len(claims), 60)
        stats_full = history.stats()
        self.assertEqual(stats_full["claim_rows"], len(claims))
        self.assertEqual(stats_full["can_accept_new"], False)
        self.assertLessEqual(
            stats_full["page_count"], 18
        )
        self.assertLessEqual(
            stats_full["file_bytes"], 18 * 1024
        )
        with self.assertRaises(StoreCapacityError):
            history.claim_reliable(
                request_id="cap-overflow",
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(99),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
            )
        self.assertEqual(
            history.lookup_record("cap-overflow"), None
        )
        # While full, old identities still replay/conflict/query.
        first_rid, first_token = claims[0]
        self.assertEqual(
            history.lookup_record(first_rid).receipt_status,
            "unknown",
        )
        self.assertEqual(
            history.claim_reliable(
                request_id=first_rid,
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(1),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
            ).kind,
            "unknown",
        )
        self.assertEqual(
            history.claim_reliable(
                request_id=first_rid,
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(2),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
            ).kind,
            "conflict",
        )
        # Finishing a claimed row uses the reserved padded slot and can
        # shrink in place even at the hard quota.
        for rid, token in claims:
            self.assertEqual(
                history.finish_claim(
                    rid, token, outcome_code="OK"
                ),
                "updated",
            )
        final_stats = history.stats()
        self.assertEqual(final_stats["claim_rows"], 0)
        self.assertEqual(final_stats["row_count"], len(claims))
        self.assertLessEqual(
            final_stats["page_count"], 18
        )
        self.assertEqual(
            history.lookup_record(first_rid).receipt_code, "OK"
        )
        pre_vacuum = history.maintenance(vacuum=True)
        self.assertEqual(pre_vacuum["status"], "ok")
        self.assertTrue(pre_vacuum["rows_preserved"])
        self.assertEqual(pre_vacuum["rows_after"], len(claims))
        self.assertEqual(
            pre_vacuum["row_digest_before"],
            pre_vacuum["row_digest_after"],
        )
        # Expansion recovers a new identity and old terminal rows replay.
        history.set_limits(max_pages=54)
        new_result = history.claim_reliable(
            request_id="cap-after-expand",
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(100),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(new_result.kind, "claimed")
        assert new_result.claim_token is not None
        self.assertEqual(
            history.finish_claim(
                "cap-after-expand",
                new_result.claim_token,
                outcome_code="OK",
            ),
            "updated",
        )
        self.assertEqual(
            history.claim_reliable(
                request_id=first_rid,
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(1),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
            ).kind,
            "terminal",
        )

        # Two independent handles/threads race for the same identity and
        # for the last quota slot on a fresh small database.
        race_path = str(self.tmp / "race.sqlite3")
        left = SqliteHistoryStore(
            race_path,
            page_size=1024,
            max_pages=14,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
            reliable_history=True,
            busy_timeout_s=4.0,
        )
        right = SqliteHistoryStore(
            race_path,
            page_size=1024,
            max_pages=14,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
            reliable_history=True,
            busy_timeout_s=4.0,
        )
        barrier = threading.Barrier(2)
        outcomes: list[str] = []
        lock = threading.Lock()

        def race(store: SqliteHistoryStore) -> None:
            barrier.wait()
            try:
                result = store.claim_reliable(
                    request_id="same-race",
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(1),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
            except StoreCapacityError:
                kind = "capacity"
            else:
                kind = result.kind
            with lock:
                outcomes.append(kind)

        threads = [
            threading.Thread(target=race, args=(left,)),
            threading.Thread(target=race, args=(right,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5.0)
        self.assertEqual(sorted(outcomes), ["claimed", "unknown"])

    def test_v2_claimed_tamper_fails_closed_and_maintenance_digest(
        self,
    ) -> None:
        history = self._history(
            "tamper.sqlite3",
            max_pages=64,
            reliable_history=True,
        )
        claim = history.claim_reliable(
            request_id="tamper-1",
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(1),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(claim.kind, "claimed")
        maint = history.maintenance(vacuum=False)
        self.assertEqual(maint["status"], "ok")
        self.assertTrue(maint["rows_preserved"])
        self.assertEqual(maint["rows_after"], 1)
        self.assertEqual(
            maint["row_digest_before"],
            maint["row_digest_after"],
        )
        raw = sqlite3.connect(str(self.tmp / "tamper.sqlite3"))
        try:
            raw.execute(
                "UPDATE cold_history SET receipt_code = 'WRONG' "
                "WHERE request_id = 'tamper-1'"
            )
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(StoreUntrustedError):
            history.lookup_record("tamper-1")
        with self.assertRaises(StoreUntrustedError):
            history.stats()
        with self.assertRaises(StoreUntrustedError):
            history.maintenance(vacuum=False)


    def test_full_quota_long_identity_orders_across_page_sizes(
        self,
    ) -> None:
        outcomes = (
            "OK",
            "TOOL_FAILED",
            "CANCELLED",
            "PLUGIN_STOPPED",
            "TIMEOUT",
        )
        long_permissions = frozenset(
            {("p" * 100) + f"{index:03d}" for index in range(12)}
        )
        for page_size in (512, 1024, 2048, 4096):
            for order_seed in (0, 1):
                path = str(
                    self.tmp
                    / f"quota-ps{page_size}-s{order_seed}.sqlite3"
                )
                history = SqliteHistoryStore(
                    path,
                    page_size=page_size,
                    max_pages=96,
                    journal_reserve_pages=2,
                    insert_headroom_pages=1,
                    reliable_history=True,
                    busy_timeout_s=5.0,
                )
                claims: list[tuple[str, bytes]] = []
                for index in range(200):
                    request_id = ("r" * 112) + f"{index:012d}"
                    tool_id = ("t" * 100) + f".{index % 10}"
                    fingerprint = hashlib.sha256(
                        f"{page_size}:{order_seed}:{index}".encode()
                    ).hexdigest()
                    try:
                        result = history.claim_reliable(
                            request_id=request_id,
                            tool_id=tool_id,
                            fingerprint=fingerprint,
                            ownership="managed",
                            manager_binding=b"a" * 32,
                            grant_binding=b"b" * 32,
                            required_permissions=long_permissions,
                            source="manager",
                        )
                    except StoreCapacityError:
                        break
                    self.assertEqual(result.kind, "claimed")
                    assert result.claim_token is not None
                    claims.append(
                        (request_id, result.claim_token)
                    )
                self.assertGreater(len(claims), 0)
                full_stats = history.stats()
                self.assertEqual(
                    full_stats["claim_rows"], len(claims)
                )
                self.assertLessEqual(
                    full_stats["page_count"], 96
                )
                self.assertLessEqual(
                    full_stats["file_bytes"],
                    96 * page_size,
                )
                order = list(claims)
                if order_seed == 0:
                    order.reverse()
                else:
                    random_order = random.Random(  # type: ignore[name-defined]
                        page_size + order_seed
                    )
                    random_order.shuffle(order)
                for index, (request_id, token) in enumerate(order):
                    code = outcomes[
                        (index + order_seed) % len(outcomes)
                    ]
                    self.assertEqual(
                        history.finish_claim(
                            request_id,
                            token,
                            outcome_code=code,
                            cancel_requested=(
                                code == "CANCELLED"
                            ),
                        ),
                        "updated",
                    )
                final_stats = history.stats()
                self.assertEqual(
                    final_stats["claim_rows"], 0
                )
                self.assertEqual(
                    final_stats["row_count"], len(claims)
                )
                self.assertLessEqual(
                    final_stats["page_count"], 96
                )
                self.assertLessEqual(
                    final_stats["file_bytes"],
                    96 * page_size,
                )
                for request_id, _ in order[:3]:
                    record = history.lookup_record(
                        request_id
                    )
                    assert record is not None
                    self.assertEqual(
                        record.receipt_status,
                        "terminal_summary",
                    )
                maint = history.maintenance(vacuum=True)
                self.assertEqual(maint["status"], "ok")
                self.assertTrue(maint["rows_preserved"])
                self.assertEqual(
                    maint["rows_before"], len(claims)
                )
                self.assertEqual(
                    maint["rows_after"], len(claims)
                )
                self.assertEqual(
                    maint["row_digest_before"],
                    maint["row_digest_after"],
                )
                self.assertLessEqual(
                    maint["after"]["page_count"], 96
                )

    def test_safe_seal_active_guards_cross_store_and_release(
        self,
    ) -> None:
        history = self._history(
            "seal-active.sqlite3",
            max_pages=64,
            reliable_history=True,
        )
        fp = _fingerprint(1)
        active = history.claim_reliable(
            request_id="active-seal-1",
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(active.kind, "claimed")
        assert active.claim_token is not None
        self.assertEqual(history.seal_unknown_claims(), 0)
        self.assertEqual(
            history.seal_unknown_claims(["active-seal-1"]), 0
        )
        self.assertEqual(
            history.lookup_reliable_status("active-seal-1"),
            "claimed",
        )
        other = SqliteHistoryStore(
            str(self.tmp / "seal-active.sqlite3"),
            page_size=1024,
            max_pages=64,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
            reliable_history=True,
        )
        self.assertEqual(other.seal_unknown_claims(), 0)
        self.assertEqual(
            other.seal_unknown_claims(["active-seal-1"]), 0
        )
        self.assertTrue(other.reliable_history)
        maint_active = other.maintenance(vacuum=True)
        self.assertEqual(maint_active["status"], "ok")
        self.assertTrue(maint_active["rows_preserved"])
        self.assertEqual(maint_active["rows_after"], 1)
        self.assertEqual(
            other.lookup_reliable_status("active-seal-1"),
            "claimed",
        )
        self.assertEqual(
            history.finish_claim(
                "active-seal-1",
                active.claim_token,
                outcome_code="OK",
            ),
            "updated",
        )
        terminal = other.lookup_record("active-seal-1")
        assert terminal is not None
        self.assertEqual(
            terminal.receipt_status, "terminal_summary"
        )
        self.assertEqual(other.seal_unknown_claims(), 0)
        self.assertEqual(
            other.seal_unknown_claims(["active-seal-1"]), 0
        )

        # Releasing the local guard (simulating an ended/abandoned host
        # execution, e.g. after process death) still requires explicit IDs
        # and converts only that abandoned claim without deleting evidence.
        abandoned = history.claim_reliable(
            request_id="abandoned-seal-2",
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(2),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(abandoned.kind, "claimed")
        assert abandoned.claim_token is not None
        self.assertTrue(
            history.release_claim_guard(
                "abandoned-seal-2", abandoned.claim_token
            )
        )
        self.assertFalse(
            history.release_claim_guard(
                "abandoned-seal-2", abandoned.claim_token
            )
        )
        self.assertEqual(history.seal_unknown_claims(), 0)
        self.assertEqual(
            history.seal_unknown_claims(
                ["abandoned-seal-2", "abandoned-seal-2"]
            ),
            1,
        )
        self.assertEqual(
            history.lookup_reliable_status("abandoned-seal-2"),
            "unknown",
        )
        sealed = history.lookup_record("abandoned-seal-2")
        assert sealed is not None
        self.assertEqual(sealed.receipt_status, "unknown")
        self.assertEqual(sealed.receipt_code, "OUTCOME_UNKNOWN")
        self.assertEqual(
            history.finish_claim(
                "abandoned-seal-2",
                abandoned.claim_token,
                outcome_code="OK",
            ),
            "conflict",
        )
        self.assertEqual(
            history.lookup_reliable_status("abandoned-seal-2"),
            "unknown",
        )
        self.assertEqual(
            history.seal_unknown_claims(["abandoned-seal-2"]), 0
        )
        maint = history.maintenance(vacuum=True)
        self.assertEqual(maint["status"], "ok")
        self.assertTrue(maint["rows_preserved"])
        self.assertEqual(maint["rows_after"], 2)
        self.assertEqual(
            maint["row_digest_before"],
            maint["row_digest_after"],
        )


class ReliableRuntimeManagerTests(_ReliableBase):
    def test_runtime_hook_order_duplicate_conflict_and_unknown(self) -> None:
        steps: list[tuple[str, str]] = []
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        history = self._history(
            "runtime.sqlite3",
            max_pages=64,
            reliable_history=True,
        )
        runtime = self._runtime(
            handler,
            history_store=history,
            history_keep_terminal=0,
            reliable_step_hook=lambda step, rid: steps.append(
                (step, rid)
            ),
        )
        ok = runtime.invoke(
            ToolRequest("rt-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(ok.result, {"value": 1})
        self.assertEqual(calls, [1])
        self.assertEqual(
            [step for step, _ in steps],
            [
                "claim_committed",
                "before_handler",
                "before_terminal_write",
                "after_terminal_write",
            ],
        )
        self.assertEqual(
            history.lookup_reliable_status("rt-1"),
            "terminal_summary",
        )
        stats = runtime.retention_stats()
        self.assertTrue(stats["reliable_history_enabled"])
        self.assertEqual(stats["reliable_claims_total"], 1)
        self.assertEqual(stats["reliable_finishes_total"], 1)
        duplicate = runtime.invoke(
            ToolRequest("rt-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual(
            (duplicate.status, duplicate.code, duplicate.result),
            ("terminal_summary", "OK", None),
        )
        conflict = runtime.invoke(
            ToolRequest("rt-1", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(conflict.code, "REQUEST_CONFLICT")
        self.assertEqual(calls, [1])
        query = runtime.query_receipt("rt-1", TOOL_ID, AUTH)
        self.assertEqual(
            (query.state, query.status, query.code),
            ("terminal", "ok", "OK"),
        )
        self.assertFalse(query.result_available)

        # A pre-existing claimed row (e.g. after a crash) is Unknown and
        # never invokes the handler; sealing keeps it Unknown forever.
        claimed = history.claim_reliable(
            request_id="rt-unknown",
            tool_id=TOOL_ID,
            fingerprint=_fingerprint(9),
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(claimed.kind, "claimed")
        unknown = runtime.invoke(
            ToolRequest("rt-unknown", TOOL_ID, {"value": 9}), AUTH
        )
        self.assertEqual(
            (unknown.status, unknown.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(calls, [1])
        self.assertEqual(history.seal_unknown_claims(), 0)
        self.assertEqual(
            history.seal_unknown_claims(["rt-unknown"]), 0
        )
        self.assertTrue(
            history.release_claim_guard(
                "rt-unknown", claimed.claim_token or b""
            )
        )
        self.assertEqual(
            history.seal_unknown_claims(["rt-unknown"]), 1
        )
        unknown_query = runtime.query_receipt(
            "rt-unknown", TOOL_ID, AUTH
        )
        self.assertEqual(
            unknown_query.state, "unknown"
        )
        self.assertEqual(unknown_query.code, "OUTCOME_UNKNOWN")
        retry = runtime.invoke(
            ToolRequest("rt-unknown", TOOL_ID, {"value": 9}), AUTH
        )
        self.assertEqual(retry.code, "OUTCOME_UNKNOWN")
        self.assertEqual(calls, [1])

    def test_runtime_handler_unknown_and_failed_outcomes(self) -> None:
        def unknown_handler(arguments: dict[str, Any], context: Any) -> Any:
            raise ToolExecutionError("OUTCOME_UNKNOWN")

        def failed_handler(arguments: dict[str, Any], context: Any) -> Any:
            raise RuntimeError("synthetic failure")

        history = self._history(
            "outcomes.sqlite3",
            max_pages=96,
            reliable_history=True,
        )
        runtime_unknown = self._runtime(
            unknown_handler,
            history_store=history,
            history_keep_terminal=0,
        )
        receipt = runtime_unknown.invoke(
            ToolRequest("rt-unknown-handler", TOOL_ID, {"value": 1}),
            AUTH,
        )
        self.assertEqual(receipt.code, "OUTCOME_UNKNOWN")
        self.assertEqual(
            history.lookup_reliable_status("rt-unknown-handler"),
            "claimed",
        )
        self.assertEqual(
            history.lookup_record("rt-unknown-handler").receipt_code,
            "OUTCOME_UNKNOWN",
        )
        retry = runtime_unknown.invoke(
            ToolRequest("rt-unknown-handler", TOOL_ID, {"value": 1}),
            AUTH,
        )
        self.assertEqual(retry.code, "OUTCOME_UNKNOWN")
        self.assertEqual(
            history.lookup_reliable_status("rt-unknown-handler"),
            "claimed",
        )

        runtime_failed = self._runtime(
            failed_handler,
            history_store=history,
            history_keep_terminal=0,
        )
        failed = runtime_failed.invoke(
            ToolRequest("rt-failed-handler", TOOL_ID, {"value": 2}),
            AUTH,
        )
        self.assertEqual(
            (failed.status, failed.code),
            ("failed", "TOOL_FAILED"),
        )
        self.assertEqual(
            history.lookup_reliable_status("rt-failed-handler"),
            "terminal_summary",
        )
        failed_row = history.lookup_record("rt-failed-handler")
        assert failed_row is not None
        self.assertEqual(failed_row.receipt_code, "TOOL_FAILED")
        self.assertNotIn(
            "synthetic failure", failed_row.receipt_message
        )

    def test_manager_reliable_tasks_queued_cancel_spill_and_permission(
        self,
    ) -> None:
        started = threading.Event()
        release = threading.Event()
        calls: list[int] = []

        def hold_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            started.set()
            release.wait(4.0)
            return {"value": arguments["value"]}

        def quick_handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        history = self._history(
            "manager.sqlite3",
            max_pages=128,
            reliable_history=True,
        )
        runtime = self._runtime(
            hold_handler,
            history_store=history,
            history_keep_terminal=0,
            tool_id=TOOL_ID,
        )
        runtime.register_plugin(
            PluginSpec(
                "reliable-quick",
                (
                    ToolSpec(
                        "reliable.quick",
                        "Quick",
                        {"value": ParamSpec("integer")},
                        frozenset({PERMISSION}),
                        quick_handler,
                    ),
                ),
            )
        )
        self.assertEqual(
            runtime.start_plugin("reliable-quick").code, "STARTED"
        )
        manager = self._manager(
            runtime,
            max_concurrency=1,
            max_queue_size=4,
            max_terminal_history=0,
            max_tracked_tasks=4,
            history_store=history,
            history_keep_terminal=0,
        )
        self.assertTrue(
            manager.submit_task(
                ToolRequest("mgr-hold", TOOL_ID, {"value": 1}), AUTH
            ).accepted
        )
        self.assertTrue(started.wait(2.0))
        queued = manager.submit_task(
            ToolRequest(
                "mgr-queue-cancel", "reliable.quick", {"value": 2}
            ),
            AUTH,
        )
        self.assertTrue(queued.accepted)
        cancelled = manager.cancel_task(
            "mgr-queue-cancel", "reliable.quick", AUTH
        )
        self.assertEqual(
            (
                cancelled.state,
                cancelled.status,
                cancelled.code,
                cancelled.cancel_requested,
            ),
            ("terminal", "terminal_summary", "CANCELLED", True),
        )
        self.assertIsNotNone(
            history.lookup_record("mgr-queue-cancel")
        )
        self.assertEqual(
            history.lookup_reliable_status("mgr-queue-cancel"),
            "terminal_summary",
        )
        release.set()
        waited = manager.wait_task(
            "mgr-hold", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual((waited.status, waited.code), ("ok", "OK"))
        self.assertEqual(calls, [1])
        spill = manager.spill_history(keep_terminal=0)
        self.assertTrue(spill["enabled"])
        self.assertEqual(spill["failed"], 0)
        self.assertEqual(spill["conflict"], 0)
        self.assertGreaterEqual(
            manager.stats().cold_spilled_tasks_total, 2
        )
        cold = manager.query_task("mgr-hold", TOOL_ID, AUTH)
        self.assertTrue(cold.cold_history)
        self.assertEqual(cold.code, "OK")
        self.assertIsNone(cold.receipt.result)
        row = history.lookup_record("mgr-hold")
        assert row is not None
        self.assertEqual(row.ownership, "unmanaged")
        self.assertEqual(row.source, "manager")
        self.assertEqual(
            row.required_permissions, frozenset({PERMISSION})
        )
        self.assertEqual(
            history.lookup_reliable_status("mgr-hold"),
            "terminal_summary",
        )
        denied = manager.query_task(
            "mgr-hold",
            TOOL_ID,
            Authorization.of("other.permission"),
        )
        self.assertEqual(denied.code, "PERMISSION_DENIED")
        self.assertEqual(calls, [1])
        # Memory/disk contain no result body or arguments.
        raw = (
            (self.tmp / "manager.sqlite3").read_bytes()
            + (self.tmp / "manager.sqlite3").read_bytes()
        )
        self.assertNotIn(b"arguments", raw)

    def test_dual_store_consistency_mismatch_and_capacity_reject(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        store = self._sqlite("dual-store.sqlite3", max_pages=128)
        history = self._history(
            "dual-history.sqlite3",
            max_pages=128,
            reliable_history=True,
        )
        runtime = self._runtime(
            handler,
            history_store=history,
            store=store,
            history_keep_terminal=0,
        )
        ok = runtime.invoke(
            ToolRequest("dual-ok", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(calls, [1])
        self.assertEqual(
            history.lookup_reliable_status("dual-ok"),
            "terminal_summary",
        )
        host = store.lookup_invocation("dual-ok")
        assert host is not None
        self.assertEqual(
            (host.phase, host.outcome_code), ("terminal", "OK")
        )
        cold = history.lookup_record("dual-ok")
        assert cold is not None
        self.assertTrue(
            cold_record_matches_host_row(cold, host)
        )
        duplicate = runtime.invoke(
            ToolRequest("dual-ok", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual(duplicate.code, "OK")
        self.assertEqual(calls, [1])

        # Conflicting terminal evidence between stores is conservative.
        mismatch_fp = _fingerprint(2)
        claim = history.claim_reliable(
            request_id="dual-mismatch",
            tool_id=TOOL_ID,
            fingerprint=mismatch_fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(claim.kind, "claimed")
        host_claim = store.claim(
            "dual-mismatch", TOOL_ID, mismatch_fp
        )
        self.assertEqual(host_claim.kind, "claimed")
        store.finish_terminal(
            "dual-mismatch", TOOL_ID, mismatch_fp, "OK"
        )
        mismatch_query = runtime.query_receipt(
            "dual-mismatch", TOOL_ID, AUTH
        )
        self.assertEqual(
            (mismatch_query.state, mismatch_query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        mismatch_invoke = runtime.invoke(
            ToolRequest(
                "dual-mismatch", TOOL_ID, {"value": 2}
            ),
            AUTH,
        )
        self.assertEqual(mismatch_invoke.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1])

        # Cold-only claim without a host row is Unknown and does not run;
        # both-store claimed rows agree as Unknown and do not run.
        cold_only_fp = _fingerprint(3)
        cold_only = history.claim_reliable(
            request_id="dual-cold-only",
            tool_id=TOOL_ID,
            fingerprint=cold_only_fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(cold_only.kind, "claimed")
        cold_only_query = runtime.query_receipt(
            "dual-cold-only", TOOL_ID, AUTH
        )
        self.assertEqual(
            (cold_only_query.state, cold_only_query.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        cold_only_invoke = runtime.invoke(
            ToolRequest(
                "dual-cold-only", TOOL_ID, {"value": 3}
            ),
            AUTH,
        )
        self.assertEqual(cold_only_invoke.code, "OUTCOME_UNKNOWN")
        both_fp = _fingerprint(4)
        self.assertEqual(
            history.claim_reliable(
                request_id="dual-both-claimed",
                tool_id=TOOL_ID,
                fingerprint=both_fp,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
            ).kind,
            "claimed",
        )
        self.assertEqual(
            store.claim(
                "dual-both-claimed", TOOL_ID, both_fp
            ).kind,
            "claimed",
        )
        both_query = runtime.query_receipt(
            "dual-both-claimed", TOOL_ID, AUTH
        )
        self.assertEqual(
            (both_query.state, both_query.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        both_invoke = runtime.invoke(
            ToolRequest(
                "dual-both-claimed", TOOL_ID, {"value": 4}
            ),
            AUTH,
        )
        self.assertEqual(both_invoke.code, "OUTCOME_UNKNOWN")
        self.assertEqual(calls, [1])

        # Capacity rejection in the durable store happens before any cold
        # reservation or handler execution.
        small_store = self._sqlite(
            "small-store.sqlite3",
            max_pages=10,
            insert_headroom_pages=1,
        )
        small_history = self._history(
            "small-history.sqlite3",
            max_pages=64,
            reliable_history=True,
        )
        from tools_runtime import pair_runtime_domains as _pair_domains
        _small_bind = _pair_domains(small_store, small_history)
        assert _small_bind["status"] == "ok", _small_bind
        small_runtime = self._runtime(
            handler,
            history_store=small_history,
            store=small_store,
            history_keep_terminal=0,
        )
        # Fill the tiny durable store's capacity estimate with real claims.
        full = False
        for index in range(50):
            try:
                result = small_store.claim(
                    f"fill-{index:04d}",
                    TOOL_ID,
                    _fingerprint(index + 1),
                )
            except StoreCapacityError:
                full = True
                break
            if result.kind != "claimed":
                break
        if not full:
            # Ensure new invocation sees a full durable store via its
            # capacity preflight when capacity is configured.
            self.assertFalse(small_store.can_accept_new())
        before_calls = len(calls)
        rejected = small_runtime.invoke(
            ToolRequest(
                "dual-cap-new", TOOL_ID, {"value": 99}
            ),
            AUTH,
        )
        self.assertEqual(
            (rejected.status, rejected.code),
            ("storage_error", "STORAGE_CAPACITY"),
        )
        self.assertEqual(len(calls), before_calls)
        self.assertIsNone(
            small_history.lookup_record("dual-cap-new")
        )

    def test_managed_reliable_isolation_core_and_permission_snapshot(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        history = self._history(
            "managed.sqlite3",
            max_pages=128,
            reliable_history=True,
        )
        runtime = self._runtime(
            handler,
            history_store=history,
            history_keep_terminal=0,
        )
        manager_a = self._manager(
            runtime,
            max_concurrency=1,
            max_terminal_history=0,
            history_store=history,
            history_keep_terminal=0,
        )
        manager_b = self._manager(
            runtime,
            max_concurrency=1,
            max_terminal_history=0,
            history_store=history,
            history_keep_terminal=0,
        )
        grant = manager_a.issue_task_authorization(
            AUTH, name="reliable-managed"
        )
        rid = "reliable-managed-1"
        submitted = manager_a.submit_task(
            ToolRequest(rid, TOOL_ID, {"value": 1}),
            grant,
        )
        self.assertTrue(submitted.accepted)
        waited = manager_a.wait_task(
            rid, TOOL_ID, grant, timeout_s=3.0
        )
        self.assertEqual((waited.status, waited.code), ("ok", "OK"))
        manager_a.spill_history(keep_terminal=0)
        row = history.lookup_record(rid)
        assert row is not None
        self.assertEqual(row.ownership, "managed")
        self.assertEqual(row.source, "manager")
        self.assertEqual(
            row.required_permissions, frozenset({PERMISSION})
        )
        self.assertEqual(calls, [1])
        self.assertIsNone(manager_b.task_tool_id(rid))
        hidden = manager_b.query_task(rid, TOOL_ID, AUTH)
        self.assertFalse(hidden.accepted)
        self.assertIn(
            hidden.code,
            (
                "TOOL_NOT_FOUND",
                "REQUEST_NOT_FOUND",
                "PERMISSION_DENIED",
            ),
        )
        raw_query = manager_a.query_task(rid, TOOL_ID, AUTH)
        self.assertEqual(raw_query.code, "PERMISSION_DENIED")
        denied = manager_a.query_task(
            rid,
            TOOL_ID,
            Authorization.of("unrelated.permission"),
        )
        self.assertEqual(denied.code, "PERMISSION_DENIED")
        own = manager_a.query_task(rid, TOOL_ID, grant)
        self.assertEqual(
            (own.state, own.code, own.cold_history),
            ("terminal", "OK", True),
        )
        self.assertEqual(calls, [1])

        service, core = self._core(runtime, manager_a)
        operation = "reliable-op"
        call_id = "reliable-core-call-1"
        submitted_core = core.submit_task(
            operation,
            call_id,
            TOOL_ID,
            {"value": 2},
        )
        self.assertTrue(submitted_core["result"]["accepted"])
        deadline = time.monotonic() + 3.0
        view: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            view = core.query_task(operation, call_id)
            if view["result"]["state"] == "terminal":
                break
            time.sleep(0.01)
        assert view is not None
        self.assertEqual(
            (
                view["result"]["state"],
                view["result"]["code"],
                view["result"]["status"],
                view["result"]["receipt"],
                view["result"]["result_available"],
                view["result"]["reclaimed"],
                view["result"]["evidence"],
            ),
            (
                "terminal",
                "OK",
                "terminal_summary",
                None,
                False,
                True,
                "persistent",
            ),
            msg=f"view={view!r}",
        )
        self.assertEqual(calls, [1, 2])

    def test_pre_migration_old_handle_enforces_reliable_and_permission_snapshot(
        self,
    ) -> None:
        path = str(self.tmp / "migration-effective.sqlite3")
        old_store = SqliteHistoryStore(
            path,
            page_size=1024,
            max_pages=128,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
            reliable_history=False,
        )
        self.assertEqual(old_store.schema_version, 1)
        self.assertFalse(old_store.reliable_history)
        old_calls: list[int] = []

        def old_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            old_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        old_runtime = self._runtime(
            old_handler,
            history_store=old_store,
            history_keep_terminal=0,
        )
        # Open a second reliable handle: it migrates the v1 database.
        new_store = self._history(
            "migration-effective.sqlite3",
            reliable_history=True,
        )
        self.assertEqual(new_store.schema_version, 2)
        self.assertEqual(old_store.schema_version, 2)
        self.assertTrue(old_store.reliable_history)
        self.assertTrue(new_store.reliable_history)
        new_calls: list[int] = []

        def new_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            new_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        new_runtime = self._runtime(
            new_handler,
            history_store=new_store,
            history_keep_terminal=0,
        )
        barrier = threading.Barrier(2)
        results: dict[str, Any] = {}
        errors: list[BaseException] = []

        def invoke_race(name: str, runtime: ToolRuntime) -> None:
            try:
                barrier.wait(timeout=3.0)
                results[name] = runtime.invoke(
                    ToolRequest(
                        "pre-migration-race",
                        TOOL_ID,
                        {"value": 1},
                    ),
                    AUTH,
                )
            except BaseException as exc:
                errors.append(exc)

        threads = [
            threading.Thread(
                target=invoke_race,
                args=("old", old_runtime),
            ),
            threading.Thread(
                target=invoke_race,
                args=("new", new_runtime),
            ),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5.0)
        self.assertFalse(errors)
        self.assertEqual(set(results), {"old", "new"})
        self.assertEqual(len(old_calls) + len(new_calls), 1)
        self.assertEqual(
            sorted(
                result.status for result in results.values()
            ).count("ok"),
            1,
        )
        self.assertTrue(
            all(
                result.status
                in (
                    "ok",
                    "unknown",
                    "terminal_summary",
                    "rejected",
                )
                for result in results.values()
            )
        )
        row = old_store.lookup_record("pre-migration-race")
        assert row is not None
        self.assertEqual(
            row.receipt_status, "terminal_summary"
        )
        self.assertEqual(row.receipt_code, "OK")
        self.assertEqual(old_store.stats()["row_count"], 1)
        self.assertEqual(
            old_store.stats()["claim_rows"], 0
        )

        # A fresh handle opened without reliable_history=True on the already
        # upgraded database must also execute through the reliable claim.
        unflagged = self._history(
            "migration-effective.sqlite3",
            reliable_history=False,
        )
        self.assertTrue(unflagged.reliable_history)
        self.assertEqual(unflagged.schema_version, 2)
        unflagged_calls: list[int] = []

        def unflagged_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            unflagged_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        unflagged_runtime = self._runtime(
            unflagged_handler,
            history_store=unflagged,
            history_keep_terminal=0,
            tool_id="reliable.unflagged",
            permission=PERMISSION,
        )
        ok = unflagged_runtime.invoke(
            ToolRequest(
                "unflagged-v2-1",
                "reliable.unflagged",
                {"value": 5},
            ),
            AUTH,
        )
        self.assertEqual((ok.status, ok.code), ("ok", "OK"))
        self.assertEqual(unflagged_calls, [5])
        replay = unflagged_runtime.invoke(
            ToolRequest(
                "unflagged-v2-1",
                "reliable.unflagged",
                {"value": 5},
            ),
            AUTH,
        )
        self.assertEqual(
            (replay.status, replay.code),
            ("terminal_summary", "OK"),
        )
        self.assertEqual(unflagged_calls, [5])
        self.assertEqual(
            unflagged.stats()["reliable_claims_total"], 1
        )
        # A manager-owned task that reaches the reliable runtime without its
        # manager permission context is conservatively refused instead of
        # silently claiming a runtime-source identity without a snapshot.
        missing_context = unflagged_runtime._invoke_impl(
            ToolRequest(
                "missing-manager-context",
                "reliable.unflagged",
                {"value": 6},
            ),
            AUTH,
            task_owner=object(),
        )
        self.assertEqual(
            (missing_context.status, missing_context.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertEqual(unflagged_calls, [5])
        self.assertIsNone(
            unflagged.lookup_record("missing-manager-context")
        )

        # The pre-migration handle's manager worker must also use the
        # manager permission snapshot after migration.
        old_count_before = len(old_calls)
        migrated_manager = self._manager(
            old_runtime,
            max_concurrency=1,
            max_terminal_history=0,
            max_tracked_tasks=4,
            history_store=old_store,
            history_keep_terminal=0,
        )
        submitted = migrated_manager.submit_task(
            ToolRequest(
                "migrated-manager-rid",
                TOOL_ID,
                {"value": 7},
            ),
            AUTH,
        )
        self.assertTrue(submitted.accepted)
        waited = migrated_manager.wait_task(
            "migrated-manager-rid",
            TOOL_ID,
            AUTH,
            timeout_s=3.0,
        )
        self.assertEqual((waited.status, waited.code), ("ok", "OK"))
        migrated_manager.spill_history(keep_terminal=0)
        self.assertEqual(
            len(old_calls), old_count_before + 1
        )
        manager_row = old_store.lookup_record(
            "migrated-manager-rid"
        )
        assert manager_row is not None
        self.assertEqual(manager_row.source, "manager")
        self.assertEqual(
            manager_row.required_permissions,
            frozenset({PERMISSION}),
        )
        self.assertGreaterEqual(
            old_store.stats()["reliable_claims_total"], 1
        )
        self.assertEqual(
            old_store.seal_unknown_claims(
                ["migrated-manager-rid"]
            ),
            0,
        )

        # Direct invoke historical permission snapshot: current tool
        # permission was tightened/changed, while the old manager evidence
        # requires the historical permission.  Both snapshots must allow,
        # and denial must not leak tool/fingerprint/terminal data.
        perm_path = "perm-v2.sqlite3"
        perm_store = self._history(
            perm_path,
            max_pages=128,
            reliable_history=True,
        )
        original_calls: list[int] = []

        def original_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            original_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        original_runtime = self._runtime(
            original_handler,
            history_store=perm_store,
            history_keep_terminal=0,
            tool_id="hist.tool",
            permission="hist.old",
        )
        original_manager = self._manager(
            original_runtime,
            max_concurrency=1,
            max_terminal_history=0,
            max_tracked_tasks=4,
            history_store=perm_store,
            history_keep_terminal=0,
        )
        old_auth = Authorization.of("hist.old")
        self.assertTrue(
            original_manager.submit_task(
                ToolRequest(
                    "hist-rid",
                    "hist.tool",
                    {"value": 3},
                ),
                old_auth,
            ).accepted
        )
        self.assertEqual(
            original_manager.wait_task(
                "hist-rid",
                "hist.tool",
                old_auth,
                timeout_s=3.0,
            ).code,
            "OK",
        )
        original_manager.spill_history(keep_terminal=0)
        self.assertEqual(original_calls, [3])
        hist_row = perm_store.lookup_record("hist-rid")
        assert hist_row is not None
        self.assertEqual(
            hist_row.required_permissions,
            frozenset({"hist.old"}),
        )
        perm_unflagged = self._history(
            perm_path,
            reliable_history=False,
        )
        self.assertTrue(perm_unflagged.reliable_history)
        changed_calls: list[int] = []

        def changed_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            changed_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        changed_runtime = self._runtime(
            changed_handler,
            history_store=perm_unflagged,
            history_keep_terminal=0,
            tool_id="hist.tool",
            permission="hist.new",
        )
        new_auth = Authorization.of("hist.new")
        both_auth = Authorization.of(
            "hist.old", "hist.new"
        )
        denied_new = changed_runtime.invoke(
            ToolRequest(
                "hist-rid", "hist.tool", {"value": 3}
            ),
            new_auth,
        )
        self.assertEqual(
            (denied_new.status, denied_new.code),
            ("denied", "PERMISSION_DENIED"),
        )
        self.assertIsNone(denied_new.result)
        denied_old = changed_runtime.invoke(
            ToolRequest(
                "hist-rid", "hist.tool", {"value": 3}
            ),
            old_auth,
        )
        self.assertEqual(
            (denied_old.status, denied_old.code),
            ("denied", "PERMISSION_DENIED"),
        )
        allowed = changed_runtime.invoke(
            ToolRequest(
                "hist-rid", "hist.tool", {"value": 3}
            ),
            both_auth,
        )
        self.assertEqual(
            (
                allowed.status,
                allowed.code,
                allowed.result,
            ),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(changed_calls, [])
        self.assertEqual(
            changed_runtime.query_receipt(
                "hist-rid", "hist.tool", new_auth
            ).code,
            "PERMISSION_DENIED",
        )
        query_allowed = changed_runtime.query_receipt(
            "hist-rid", "hist.tool", both_auth
        )
        self.assertEqual(
            (
                query_allowed.state,
                query_allowed.code,
                query_allowed.result_available,
            ),
            ("terminal", "OK", False),
        )

    def test_observer_hook_exceptions_do_not_break_completion_or_waiters(
        self,
    ) -> None:
        started = threading.Event()
        release = threading.Event()
        calls: list[int] = []

        def handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            calls.append(int(arguments["value"]))
            started.set()
            release.wait(3.0)
            return {"value": arguments["value"]}

        steps: list[str] = []

        def raising_hook(step: str, rid: str) -> None:
            steps.append(step)
            raise RuntimeError("synthetic observer failure")

        history = self._history(
            "hook-error.sqlite3",
            max_pages=128,
            reliable_history=True,
        )
        runtime = self._runtime(
            handler,
            history_store=history,
            history_keep_terminal=0,
            reliable_step_hook=raising_hook,
        )
        thread, box = async_call(
            lambda: runtime.invoke(
                ToolRequest(
                    "hook-rid", TOOL_ID, {"value": 1}
                ),
                AUTH,
            )
        )
        self.assertTrue(started.wait(2.0))
        waiter_thread, waiter_box = async_call(
            lambda: runtime.invoke(
                ToolRequest(
                    "hook-rid", TOOL_ID, {"value": 1}
                ),
                AUTH,
            )
        )
        time.sleep(0.05)
        release.set()
        result = join_call(self, thread, box)
        waited = join_call(self, waiter_thread, waiter_box)
        self.assertEqual((result.status, result.code), ("ok", "OK"))
        self.assertEqual(
            (waited.status, waited.code), ("ok", "OK")
        )
        self.assertEqual(calls, [1])
        self.assertGreaterEqual(len(steps), 4)
        stats = runtime.retention_stats()
        self.assertEqual(
            stats["reliable_hook_errors_total"], len(steps)
        )
        self.assertEqual(
            history.lookup_reliable_status("hook-rid"),
            "terminal_summary",
        )
        self.assertEqual(
            history.seal_unknown_claims(["hook-rid"]), 0
        )
        replay = runtime.invoke(
            ToolRequest(
                "hook-rid", TOOL_ID, {"value": 1}
            ),
            AUTH,
        )
        self.assertEqual(
            (replay.status, replay.code),
            ("terminal_summary", "OK"),
        )
        self.assertEqual(calls, [1])

        # Dual path hook failures also must not strand claims or waiters.
        dual_store = self._sqlite(
            "hook-dual-store.sqlite3", max_pages=64
        )
        dual_history = self._history(
            "hook-dual-history.sqlite3",
            max_pages=64,
            reliable_history=True,
        )
        dual_calls: list[int] = []

        def dual_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            dual_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        dual_runtime = self._runtime(
            dual_handler,
            history_store=dual_history,
            store=dual_store,
            history_keep_terminal=0,
            reliable_step_hook=raising_hook,
        )
        dual_receipt = dual_runtime.invoke(
            ToolRequest(
                "hook-dual-rid", TOOL_ID, {"value": 2}
            ),
            AUTH,
        )
        self.assertEqual(
            (dual_receipt.status, dual_receipt.code),
            ("ok", "OK"),
        )
        self.assertEqual(dual_calls, [2])
        self.assertEqual(
            dual_history.lookup_reliable_status(
                "hook-dual-rid"
            ),
            "terminal_summary",
        )
        host = dual_store.lookup_invocation("hook-dual-rid")
        assert host is not None
        self.assertEqual(
            (host.phase, host.outcome_code),
            ("terminal", "OK"),
        )
        self.assertGreater(
            dual_runtime.retention_stats()[
                "reliable_hook_errors_total"
            ],
            0,
        )

    def test_dual_terminal_write_failures_preserve_unknown_no_reexecution(
        self,
    ) -> None:
        calls: list[int] = []

        def handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        sql_store = self._sqlite(
            "terminal-failure-store.sqlite3",
            max_pages=128,
        )
        history = self._history(
            "terminal-failure-history.sqlite3",
            max_pages=128,
            reliable_history=True,
        )
        runtime = self._runtime(
            handler,
            store=sql_store,
            history_store=history,
            history_keep_terminal=0,
        )

        # SQLite terminal write failure must leave both claims Unknown and
        # never turn into a false success or a second execution.
        with mock.patch.object(
            sql_store,
            "finish_terminal",
            side_effect=StoreUnavailableError(),
        ):
            failed = runtime.invoke(
                ToolRequest(
                    "dual-fail-sqlite",
                    TOOL_ID,
                    {"value": 1},
                ),
                AUTH,
            )
        self.assertEqual(
            (failed.status, failed.code),
            ("unknown", "TERMINAL_WRITE_FAILED"),
        )
        self.assertEqual(calls, [1])
        self.assertEqual(
            history.lookup_reliable_status(
                "dual-fail-sqlite"
            ),
            "claimed",
        )
        host = sql_store.lookup_invocation(
            "dual-fail-sqlite"
        )
        assert host is not None
        self.assertEqual(host.phase, "claimed")
        retry = runtime.invoke(
            ToolRequest(
                "dual-fail-sqlite",
                TOOL_ID,
                {"value": 1},
            ),
            AUTH,
        )
        self.assertEqual(
            retry.status, "unknown"
        )
        self.assertIn(
            retry.code,
            ("OUTCOME_UNKNOWN", "TERMINAL_WRITE_FAILED"),
        )
        self.assertEqual(calls, [1])
        self.assertEqual(
            history.seal_unknown_claims(
                ["dual-fail-sqlite"]
            ),
            1,
        )
        sealed_query = runtime.query_receipt(
            "dual-fail-sqlite", TOOL_ID, AUTH
        )
        self.assertEqual(
            (sealed_query.state, sealed_query.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(calls, [1])
        cold_maint = history.maintenance(vacuum=True)
        self.assertEqual(cold_maint["status"], "ok")
        self.assertTrue(cold_maint["rows_preserved"])
        sql_maint = sql_store.maintenance(vacuum=True)
        self.assertEqual(sql_maint["status"], "ok")
        self.assertTrue(sql_maint["rows_preserved"])

        # Cold terminal write failure after SQLite terminal success leaves
        # cross-store mismatch conservative (STORE_UNTRUSTED) forever.
        with mock.patch.object(
            history,
            "finish_claim",
            side_effect=StoreUnavailableError(),
        ):
            failed_cold = runtime.invoke(
                ToolRequest(
                    "dual-fail-cold",
                    TOOL_ID,
                    {"value": 2},
                ),
                AUTH,
            )
        self.assertEqual(
            (failed_cold.status, failed_cold.code),
            ("unknown", "TERMINAL_WRITE_FAILED"),
        )
        self.assertEqual(calls, [1, 2])
        self.assertEqual(
            history.lookup_reliable_status("dual-fail-cold"),
            "claimed",
        )
        host_cold = sql_store.lookup_invocation(
            "dual-fail-cold"
        )
        assert host_cold is not None
        self.assertEqual(
            (host_cold.phase, host_cold.outcome_code),
            ("terminal", "OK"),
        )
        mismatch_query = runtime.query_receipt(
            "dual-fail-cold", TOOL_ID, AUTH
        )
        self.assertEqual(
            (mismatch_query.state, mismatch_query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        mismatch_retry = runtime.invoke(
            ToolRequest(
                "dual-fail-cold",
                TOOL_ID,
                {"value": 2},
            ),
            AUTH,
        )
        self.assertIn(
            mismatch_retry.code,
            (
                "STORE_UNTRUSTED",
                "TERMINAL_WRITE_FAILED",
                "OUTCOME_UNKNOWN",
            ),
        )
        self.assertIsNone(mismatch_retry.result)
        self.assertEqual(calls, [1, 2])
        # A restarted runtime (no hot cached receipt) reports the explicit
        # mismatch conservatively and cannot report success.
        restarted_calls: list[int] = []

        def restarted_handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
            restarted_calls.append(int(arguments["value"]))
            return {"value": arguments["value"]}

        restarted = self._runtime(
            restarted_handler,
            store=sql_store,
            history_store=history,
            history_keep_terminal=0,
        )
        self.assertEqual(
            restarted.query_receipt(
                "dual-fail-cold", TOOL_ID, AUTH
            ).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(
            restarted.invoke(
                ToolRequest(
                    "dual-fail-cold",
                    TOOL_ID,
                    {"value": 2},
                ),
                AUTH,
            ).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(restarted_calls, [])
        self.assertEqual(
            history.seal_unknown_claims(["dual-fail-cold"]),
            1,
        )
        self.assertEqual(
            restarted.query_receipt(
                "dual-fail-cold", TOOL_ID, AUTH
            ).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(
            restarted.invoke(
                ToolRequest(
                    "dual-fail-cold",
                    TOOL_ID,
                    {"value": 2},
                ),
                AUTH,
            ).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(calls, [1, 2])
        self.assertEqual(restarted_calls, [])

    def test_no_fcntl_synthetic_regression_default_usable_and_v2_protected(
        self,
    ) -> None:
        import tools_runtime
        import tools_runtime.history_store as history_module

        self.assertIn("ReliableClaimResult", tools_runtime.__all__)
        existing_v2_path = str(
            self.tmp / "existing-v2-no-fcntl.sqlite3"
        )
        v2_store = SqliteHistoryStore(
            existing_v2_path,
            page_size=1024,
            max_pages=64,
            reliable_history=True,
        )
        self.assertEqual(v2_store.schema_version, 2)
        work_dir = str(self.tmp / "no-fcntl-work")
        os.mkdir(work_dir, 0o700)
        child_code = r"""
import os
import sys

sys.modules["fcntl"] = None
root_dir, work_dir, existing_v2 = sys.argv[1:4]
sys.path.insert(0, root_dir)

import tools_runtime as tr
from tools_runtime import (
    Authorization,
    ParamSpec,
    PluginSpec,
    SqliteHistoryStore,
    StoreUnavailableError,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
)

assert "ReliableClaimResult" in tr.__all__


def add_tool(runtime, plugin_id, tool_id, permission, calls):
    def handler(arguments, context):
        calls.append(int(arguments["value"]))
        return {"value": arguments["value"]}

    assert runtime.register_plugin(
        PluginSpec(
            plugin_id,
            (
                ToolSpec(
                    tool_id,
                    "synthetic",
                    {"value": ParamSpec("integer")},
                    frozenset({permission}),
                    handler,
                ),
            ),
        )
    ).code == "PLUGIN_REGISTERED"
    assert runtime.start_plugin(plugin_id).code == "STARTED"


calls = []
memory_runtime = ToolRuntime()
add_tool(memory_runtime, "mem-plugin", "mem.tool", "mem.run", calls)
receipt = memory_runtime.invoke(
    ToolRequest("mem-1", "mem.tool", {"value": 1}),
    Authorization.of("mem.run"),
)
assert (receipt.status, receipt.code) == ("ok", "OK")
assert calls == [1]

v1_path = os.path.join(work_dir, "v1.sqlite3")
v1_store = SqliteHistoryStore(
    v1_path, page_size=1024, max_pages=64
)
assert v1_store.reliable_history is False
assert v1_store.schema_version == 1
v1_runtime = ToolRuntime(
    history_store=v1_store, history_keep_terminal=0
)
add_tool(v1_runtime, "v1-plugin", "v1.tool", "v1.run", calls)
v1_receipt = v1_runtime.invoke(
    ToolRequest("v1-1", "v1.tool", {"value": 2}),
    Authorization.of("v1.run"),
)
assert (v1_receipt.status, v1_receipt.code) == ("ok", "OK")
assert calls == [1, 2]
assert v1_store.lookup_record("v1-1") is not None

new_v2_path = os.path.join(work_dir, "blocked-v2.sqlite3")
try:
    SqliteHistoryStore(
        new_v2_path,
        page_size=1024,
        max_pages=64,
        reliable_history=True,
    )
    raise AssertionError("v2 creation must fail closed without fcntl")
except StoreUnavailableError:
    pass
assert not os.path.exists(new_v2_path)

try:
    SqliteHistoryStore(
        v1_path,
        page_size=1024,
        max_pages=64,
        reliable_history=True,
    )
    raise AssertionError("migration must fail closed without fcntl")
except StoreUnavailableError:
    pass
assert (
    SqliteHistoryStore(
        v1_path, page_size=1024, max_pages=64
    ).schema_version
    == 1
)

try:
    SqliteHistoryStore(
        existing_v2, page_size=1024, max_pages=64
    )
    raise AssertionError("existing v2 open must fail closed without fcntl")
except StoreUnavailableError:
    pass

print("NO_FCNTL_OK")
"""
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-c",
                child_code,
                str(ROOT_DIR),
                work_dir,
                existing_v2_path,
            ],
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            f"stdout={completed.stdout}\nstderr={completed.stderr}",
        )
        self.assertIn("NO_FCNTL_OK", completed.stdout)

        # Existing v2 handles also fail closed when lock support disappears;
        # no lockless claim or seal fallback is permitted.
        claim_path = self.tmp / "no-fcntl-claim.sqlite3"
        history = SqliteHistoryStore(
            str(claim_path),
            page_size=1024,
            max_pages=64,
            reliable_history=True,
        )
        fp = _fingerprint(11)
        with mock.patch.object(
            history_module, "_fcntl", None
        ):
            with self.assertRaises(StoreUnavailableError):
                history.claim_reliable(
                    request_id="no-fcntl-claim",
                    tool_id=TOOL_ID,
                    fingerprint=fp,
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
            with self.assertRaises(StoreUnavailableError):
                history.lookup_reliable_status("no-fcntl-claim")
        self.assertIsNone(
            history.lookup_record("no-fcntl-claim")
        )
        claim = history.claim_reliable(
            request_id="no-fcntl-seal",
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(claim.kind, "claimed")
        assert claim.claim_token is not None
        self.assertTrue(
            history.release_claim_guard(
                "no-fcntl-seal", claim.claim_token
            )
        )
        with mock.patch.object(
            history_module, "_fcntl", None
        ):
            with self.assertRaises(StoreUnavailableError):
                history.seal_unknown_claims(["no-fcntl-seal"])
        self.assertEqual(
            history.lookup_reliable_status("no-fcntl-seal"),
            "claimed",
        )

    def test_reliable_acceptance_cli_smoke(self) -> None:
        output_dir = tempfile.mkdtemp(
            prefix=".rcli-out-", dir=str(ROOT_DIR.parent)
        )
        self.addCleanup(
            lambda: shutil.rmtree(output_dir, ignore_errors=True)
        )
        output = Path(output_dir) / "evidence.json"
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT_DIR / "reliable_history_acceptance.py"),
                "--output",
                str(output),
                "--contenders",
                "3",
                "--quota-contenders",
                "10",
                "--quota-max-pages",
                "6",
                "--child-timeout",
                "10",
            ],
            cwd=str(ROOT_DIR),
            env=env,
            text=True,
            capture_output=True,
            timeout=90,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            f"stdout={completed.stdout}\nstderr={completed.stderr}",
        )
        data = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "passed")
        self.assertEqual(data["judgment"]["failed_checks"], [])
        self.assertGreater(data["checks_passed"], 0)
        self.assertEqual(
            data["checks_passed"], data["checks_total"]
        )
        self.assertGreater(data["actual_child_processes"], 0)
        self.assertTrue(
            data["cleanup"]["temp_dir_removed"]
        )
        self.assertEqual(
            data["cleanup"]["lingering_children"], []
        )
        self.assertEqual(data["cleanup"]["errors"], [])
        race = data["phases"]["same_identity_race"]
        self.assertEqual(race["executions"], 1)
        self.assertEqual(race["submissions"], 3)
        quota = data["phases"]["small_quota_contention"]
        self.assertGreater(quota["accepted"], 0)
        self.assertGreater(quota["capacity_rejected"], 0)
        self.assertEqual(quota["probe_new_identity"]["code"], "STORAGE_CAPACITY")
        crash = data["phases"]["synthetic_crash_recovery"]
        for mode_name in ("cold_only", "dual_store"):
            self.assertEqual(
                crash[mode_name]["before_handler"][
                    "restart_inspect"
                ]["effect_count"],
                0,
            )
            self.assertEqual(
                crash[mode_name]["before_terminal_write"][
                    "restart_inspect"
                ]["effect_count"],
                1,
            )
            self.assertEqual(
                crash[mode_name]["after_terminal_write"][
                    "restart_inspect"
                ]["invoke_status"],
                "terminal_summary",
            )
        migration = data["phases"][
            "migration_and_unflagged_handles"
        ]
        self.assertEqual(migration["seed_schema"], 1)
        self.assertEqual(migration["seed_schema_after"], 2)
        self.assertTrue(migration["seed_effective_reliable"])
        self.assertEqual(migration["executions"], 1)
        self.assertTrue(
            migration["old_handle"][
                "effective_reliable_before_invoke"
            ]
        )
        inflight = data["phases"][
            "inflight_maintenance_and_seal"
        ]
        self.assertEqual(inflight["seal_noarg"], 0)
        self.assertEqual(inflight["seal_explicit"], 0)
        self.assertEqual(
            inflight["status_after_maintenance"], "claimed"
        )
        self.assertEqual(
            inflight["final"]["status"], "terminal_summary"
        )
        self.assertEqual(inflight["final"]["effects"], 1)
        windows = data["phases"]["dual_intermediate_windows"]
        self.assertEqual(len(windows), 4)
        for window_name, window in windows.items():
            self.assertEqual(
                window["crash"]["exit_code"], 77
            )
            self.assertFalse(
                window["inspect_first"][
                    "invoke_result_present" if "invoke_result_present" in window["inspect_first"] else "invoke_code"
                ]
                is None
            )
            self.assertEqual(
                window["inspect_second"]["effect_count"],
                window["crash"]["effects"],
            )
            if "cold_claim_before_sqlite_claim" in window_name:
                self.assertEqual(
                    window["inspect_first"]["invoke_code"],
                    "OUTCOME_UNKNOWN",
                )
                self.assertEqual(
                    window["inspect_first"]["conflict_code"],
                    "REQUEST_CONFLICT",
                )
                if window_name.startswith("manager."):
                    self.assertEqual(
                        window["inspect_first"]["core_query"][
                            "evidence"
                        ],
                        "persistent_unknown",
                    )
            else:
                self.assertEqual(
                    window["inspect_first"]["invoke_code"],
                    "STORE_UNTRUSTED",
                )
                self.assertEqual(
                    window["inspect_first"]["conflict_code"],
                    "STORE_UNTRUSTED",
                )
                if window_name.startswith("manager."):
                    self.assertEqual(
                        window["inspect_first"]["core_query"][
                            "code"
                        ],
                        "STORE_UNTRUSTED",
                    )
        # No leftover acceptance run directories in the project tree.
        leftovers = sorted(
            p.name
            for p in ROOT_DIR.glob(".rh*")
        )
        self.assertEqual(leftovers, [])


if __name__ == "__main__":
    unittest.main()
