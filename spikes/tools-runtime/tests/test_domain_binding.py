from __future__ import annotations

import hashlib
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
    ColdHistoryRecord,
    CoreHostBinding,
    LocalCoreService,
    ParamSpec,
    PluginSpec,
    SqliteHistoryStore,
    SqliteStore,
    StoreError,
    StoreUntrustedError,
    SyntheticCore,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    inspect_runtime_domain,
    pair_runtime_domains,
    reconcile_dual_stores,
)
from tools_runtime.domain_binding import (  # noqa: E402
    DOMAIN_BINDING_DDL,
    DOMAIN_BINDING_TABLE,
    _record_matches,
    _raw_inspect_domain,
)
from tools_runtime.store import _TABLE_DDL_V1  # noqa: E402
from durable_test_support import make_spec, start_plugin  # noqa: E402

TOOL_ID = "domain.tool"
PERMISSION = "domain.run"
CORE_SCOPE = "domain-scope"
CORE_OP = "domain-op"
AUTH = Authorization.of(PERMISSION)
FP = hashlib.sha256(b'{"value":1}').hexdigest()


def _sha(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rows(path: str | os.PathLike[str], table: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(str(path))
    try:
        return [
            tuple(row)
            for row in conn.execute(
                f"SELECT * FROM {table} ORDER BY request_id"
            ).fetchall()
        ]
    finally:
        conn.close()


def _domain_raw(path: str | os.PathLike[str]) -> tuple[Any, ...]:
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute(
            "SELECT singleton, role, domain_id, state, binding_version, "
            "instance_id, peer_instance_digest "
            "FROM runtime_domain_binding"
        ).fetchone()
        assert row is not None
        return tuple(row)
    finally:
        conn.close()


def _has_domain_table(path: str | os.PathLike[str]) -> bool:
    if not os.path.exists(path):
        return False
    conn = sqlite3.connect(str(path))
    try:
        return (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name = ?",
                (DOMAIN_BINDING_TABLE,),
            ).fetchone()
            is not None
        )
    finally:
        conn.close()


class DomainBindingTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.mkdtemp(prefix=".dbu", dir=str(ROOT_DIR))
        os.chmod(temp, 0o700)
        self.addCleanup(
            lambda: shutil.rmtree(temp, ignore_errors=True)
        )
        self.tmp = Path(temp)
        self.stores: list[Any] = []
        self.runtimes: list[ToolRuntime] = []
        self.managers: list[AsyncTaskManager] = []
        self.services: list[LocalCoreService] = []
        self.cores: list[SyntheticCore] = []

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
        for store in self.stores:
            close = getattr(store, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    pass
        super().tearDown()

    def _pair(
        self,
        name: str,
        *,
        bind: bool = True,
        reliable: bool = True,
        cold_pages: int = 128,
    ) -> tuple[SqliteStore, SqliteHistoryStore]:
        host = SqliteStore(
            str(self.tmp / f"{name}-host.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        cold = SqliteHistoryStore(
            str(self.tmp / f"{name}-cold.sqlite3"),
            page_size=1024,
            max_pages=cold_pages,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=reliable,
        )
        self.stores.extend((host, cold))
        if bind:
            report = pair_runtime_domains(host, cold)
            self.assertEqual(report["status"], "ok", report)
        return host, cold

    def _runtime(
        self, host: SqliteStore, cold: SqliteHistoryStore, calls: list[int]
    ) -> ToolRuntime:
        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            calls.append(value)
            return {"value": value}

        runtime = ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        self.runtimes.append(runtime)
        start_plugin(
            runtime,
            make_spec(
                plugin_id=f"domain-plugin-{len(self.runtimes)}",
                tool_id=TOOL_ID,
                permission=PERMISSION,
                handler=handler,
            ),
        )
        return runtime

    def _terminal_host(self, host: SqliteStore, rid: str) -> None:
        claimed = host.claim(rid, TOOL_ID, FP)
        self.assertEqual(claimed.kind, "claimed")
        host.finish_terminal(rid, TOOL_ID, FP, "OK")

    def _claimed_cold(self, cold: SqliteHistoryStore, rid: str) -> None:
        claim = cold.claim_reliable(
            request_id=rid,
            tool_id=TOOL_ID,
            fingerprint=FP,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(claim.kind, "claimed")
        assert claim.claim_token is not None
        cold.release_claim_guard(rid, claim.claim_token)

    def test_new_empty_pair_explicit_and_runtime_auto_bind(self) -> None:
        host, cold = self._pair("new", bind=False)
        initial = inspect_runtime_domain(host, cold)
        self.assertEqual(initial["status"], "unbound")
        self.assertFalse(initial["active"])
        self.assertTrue(initial["host_empty"])
        self.assertTrue(initial["history_empty"])
        self.assertFalse(initial["host_exists"])
        report = pair_runtime_domains(host, cold)
        self.assertEqual(
            (report["status"], report["action"], report["applied"]),
            ("ok", "created", True),
        )
        self.assertTrue(report["domain_binding"]["active"])
        self.assertNotIn("domain_id", json.dumps(report))
        self.assertNotIn("instance_id", json.dumps(report))
        host_raw = _domain_raw(host.path)
        cold_raw = _domain_raw(cold.path)
        for value in (
            host_raw[2],
            host_raw[5],
            host_raw[6],
            cold_raw[2],
            cold_raw[5],
            cold_raw[6],
        ):
            self.assertIsInstance(value, bytes)
            self.assertNotIn(value.hex(), json.dumps(report))
        host_digest = _sha(host.path)
        cold_digest = _sha(cold.path)
        again = pair_runtime_domains(host, cold)
        self.assertEqual(
            (again["status"], again["action"], again["applied"]),
            ("ok", "already_bound", False),
        )
        self.assertEqual(_sha(host.path), host_digest)
        self.assertEqual(_sha(cold.path), cold_digest)
        self.assertTrue(cold.stats()["domain_binding"]["bound"])
        # Runtime auto-binds a brand-new empty pair exactly once.
        h2, c2 = self._pair("auto", bind=False)
        calls: list[int] = []
        runtime = self._runtime(h2, c2, calls)
        first = runtime.invoke(
            ToolRequest("auto-1", TOOL_ID, {"value": 1}), AUTH
        )
        duplicate = runtime.invoke(
            ToolRequest("auto-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual((first.status, first.code), ("ok", "OK"))
        self.assertEqual(duplicate.code, "OK")
        self.assertEqual(calls, [1])
        self.assertTrue(inspect_runtime_domain(h2, c2)["active"])

    def test_same_content_cross_domain_rejected_zero_side_effect(self) -> None:
        ha, ca = self._pair("dom-a")
        hb, cb = self._pair("dom-b")
        for host, cold in ((ha, ca), (hb, cb)):
            self._terminal_host(host, "same-row")
            self._claimed_cold(cold, "same-row")
        self.assertNotEqual(_domain_raw(ha.path)[2], _domain_raw(hb.path)[2])
        lock = Path(ca.path + ".reliable.lock")
        if lock.exists():
            lock.unlink()
        ha_before = _sha(ha.path)
        ca_before = _sha(ca.path)
        cb_before = _sha(cb.path)
        cb_rows = _rows(cb.path, "cold_history")
        preview = reconcile_dual_stores(
            ha, cb, request_ids=["same-row"]
        )
        apply = reconcile_dual_stores(
            ha, cb, apply=True, request_ids=["same-row"]
        )
        self.assertEqual(preview["status"], "blocked")
        self.assertEqual(preview["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(preview["domain_binding"]["status"], "mismatch")
        self.assertEqual(apply["counts"]["repaired"], 0)
        self.assertFalse(apply["applied"])
        self.assertFalse(lock.exists())
        self.assertEqual(_sha(ha.path), ha_before)
        self.assertEqual(_sha(ca.path), ca_before)
        self.assertEqual(_sha(cb.path), cb_before)
        self.assertEqual(_rows(cb.path, "cold_history"), cb_rows)
        # Same-domain preview remains read-only; apply is exact/idempotent.
        same_preview = reconcile_dual_stores(
            ha, ca, request_ids=["same-row"]
        )
        self.assertEqual(same_preview["counts"]["repairable"], 1)
        self.assertFalse(lock.exists())
        self.assertEqual(_sha(ha.path), ha_before)
        self.assertEqual(_sha(ca.path), ca_before)
        repaired = reconcile_dual_stores(
            ha, ca, apply=True, request_ids=["same-row"]
        )
        second = reconcile_dual_stores(
            ha, ca, apply=True, request_ids=["same-row"]
        )
        self.assertEqual(repaired["counts"]["repaired"], 1)
        self.assertEqual(second["counts"]["repaired"], 0)
        self.assertEqual(second["counts"]["consistent"], 1)
        # Runtime and manager reject cross-domain before handler side effects.
        calls: list[int] = []
        runtime = self._runtime(ha, cb, calls)
        invoke = runtime.invoke(
            ToolRequest("cross-new", TOOL_ID, {"value": 7}), AUTH
        )
        self.assertEqual(
            (invoke.status, invoke.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            history_store=cb,
            history_keep_terminal=0,
        )
        self.managers.append(manager)
        submitted = manager.submit_task(
            ToolRequest("cross-managed", TOOL_ID, {"value": 8}), AUTH
        )
        self.assertEqual(submitted.state, "storage_error")
        self.assertEqual(submitted.code, "STORE_UNTRUSTED")
        self.assertFalse(submitted.accepted)
        self.assertEqual(
            manager.query_task("cross-managed", TOOL_ID, AUTH).code,
            "STORE_UNTRUSTED",
        )
        self.assertEqual(calls, [])
        self.assertEqual(_rows(ha.path, "tool_requests")[-1][0], "same-row")

    def test_legacy_v1_v2_explicit_migration_and_schema_upgrade(self) -> None:
        # Populated old v2 stores require explicit allow_legacy and preserve rows.
        h_v2, c_v2 = self._pair("v2", bind=False)
        self._terminal_host(h_v2, "v2-row")
        self._claimed_cold(c_v2, "v2-row")
        h_before = _sha(h_v2.path)
        c_before = _sha(c_v2.path)
        blocked = pair_runtime_domains(h_v2, c_v2)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(
            [e.get("reason") for e in blocked["errors"]],
            ["legacy_migration_required"],
        )
        self.assertFalse(blocked["applied"])
        self.assertEqual(_sha(h_v2.path), h_before)
        self.assertEqual(_sha(c_v2.path), c_before)
        self.assertFalse(_has_domain_table(h_v2.path))
        self.assertFalse(_has_domain_table(c_v2.path))
        bound = pair_runtime_domains(h_v2, c_v2, allow_legacy=True)
        self.assertEqual(bound["status"], "ok")
        self.assertEqual(c_v2.lookup_reliable_status("v2-row"), "claimed")
        self.assertEqual(c_v2.schema_version, 2)
        # Old v1 host/cold pair can be explicitly bound without schema rewrite.
        host_path = self.tmp / "v1-host.sqlite3"
        raw = sqlite3.connect(str(host_path))
        try:
            raw.execute(_TABLE_DDL_V1)
            raw.execute("PRAGMA user_version = 1")
            raw.execute(
                "INSERT INTO tool_requests "
                "(request_id, tool_id, fingerprint, phase, outcome_code) "
                "VALUES ('v1-host-row', ?, ?, 'terminal', 'OK')",
                (TOOL_ID, FP),
            )
            raw.commit()
        finally:
            raw.close()
        h_v1 = SqliteStore(str(host_path))
        c_v1 = SqliteHistoryStore(
            str(self.tmp / "v1-cold.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=False,
        )
        self.stores.extend((h_v1, c_v1))
        c_v1.insert(
            ColdHistoryRecord(
                request_id="v1-cold-row",
                tool_id=TOOL_ID,
                fingerprint=FP,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                receipt_status="terminal_summary",
                receipt_code="OK",
                receipt_message=(
                    "Terminal summary after result reclamation; "
                    "result body is not stored."
                ),
                reclaimed=True,
                cancel_requested=False,
                completed_seq=None,
                source="runtime",
            )
        )
        v1_bound = pair_runtime_domains(
            h_v1, c_v1, allow_legacy=True
        )
        self.assertEqual(v1_bound["status"], "ok")
        self.assertEqual(c_v1.schema_version, 1)
        conn = sqlite3.connect(str(host_path))
        try:
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0], 1
            )
        finally:
            conn.close()
        preview = reconcile_dual_stores(
            h_v1, c_v1, request_ids=["v1-host-row", "v1-cold-row"]
        )
        self.assertEqual(preview["status"], "ok")
        self.assertGreaterEqual(
            preview["counts"]["skipped"].get("legacy_host_entry", 0), 1
        )
        cold_domain_before = _domain_raw(c_v1.path)
        c_v1.close()
        c_v2_migrated = SqliteHistoryStore(
            c_v1.path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.append(c_v2_migrated)
        new_host = h_v1.claim("v1-migrated", TOOL_ID, FP)
        self.assertEqual(new_host.kind, "claimed")
        conn = sqlite3.connect(str(host_path))
        try:
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0], 2
            )
        finally:
            conn.close()
        self.assertEqual(c_v2_migrated.schema_version, 2)
        self.assertEqual(
            _domain_raw(c_v1.path), cold_domain_before
        )
        self.assertTrue(
            inspect_runtime_domain(h_v1, c_v2_migrated)["active"]
        )

    def test_interrupted_pairing_states_resume_and_no_silent_rebind(self) -> None:
        class _Crash(Exception):
            pass

        import tools_runtime.domain_binding as db

        cases = (
            ("_write_host_prepared", "prepared", "unbound"),
            ("_write_history_prepared", "prepared", "prepared"),
            ("_write_host_active", "active", "prepared"),
        )
        for stage, host_state, history_state in cases:
            host, cold = self._pair(
                f"crash-{stage}", bind=False
            )
            original = getattr(db, stage)

            def crash(*args: Any, _orig: Any = original, **kwargs: Any) -> Any:
                result = _orig(*args, **kwargs)
                raise _Crash()

            setattr(db, stage, crash)
            try:
                failed = pair_runtime_domains(host, cold)
            finally:
                setattr(db, stage, original)
            self.assertEqual(failed["status"], "blocked")
            self.assertTrue(failed["applied"])
            state = inspect_runtime_domain(host, cold)
            self.assertEqual(state["host_state"], host_state)
            self.assertEqual(state["history_state"], history_state)
            self.assertFalse(state["active"])
            h_before = _sha(host.path)
            c_before = _sha(cold.path)
            calls: list[int] = []
            runtime = self._runtime(host, cold, calls)
            rejected = runtime.invoke(
                ToolRequest(
                    f"crash-reject-{stage}",
                    TOOL_ID,
                    {"value": 1},
                ),
                AUTH,
            )
            self.assertEqual(rejected.code, "STORE_UNTRUSTED")
            self.assertEqual(calls, [])
            self.assertEqual(_sha(host.path), h_before)
            self.assertEqual(_sha(cold.path), c_before)
            resumed = pair_runtime_domains(host, cold)
            self.assertEqual(
                (resumed["status"], resumed["action"], resumed["applied"]),
                ("ok", "resumed", True),
            )
            self.assertTrue(inspect_runtime_domain(host, cold)["active"])
        # Single-side active is never silently rebound to a fresh empty peer.
        h_active, c_active = self._pair("single-side")
        h_new, c_new = self._pair("single-side-new", bind=False)
        os.replace(c_active.path, str(self.tmp / "moved-cold.sqlite3"))
        # Recreate cold_new PATH content? instead drop cold_active metadata by
        # replacing with a fresh unbound cold at the same path.
        fresh_cold = SqliteHistoryStore(
            str(self.tmp / "fresh-replacement-cold.sqlite3"),
            page_size=1024,
            max_pages=128,
            reliable_history=True,
        )
        self.stores.append(fresh_cold)
        _atomic = Path(str(c_active.path) + ".stage")
        shutil.copy2(fresh_cold.path, _atomic)
        os.replace(_atomic, c_active.path)
        (self.tmp / "moved-cold.sqlite3").unlink()
        blocked = pair_runtime_domains(h_active, c_active)
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["error_code"], "STORE_UNTRUSTED")

    def test_runtime_expected_pair_replacement_tamper_and_locked_recheck(
        self,
    ) -> None:
        host, cold = self._pair("live")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        first = runtime.invoke(
            ToolRequest("live-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual((first.status, first.code), ("ok", "OK"))
        # Swap both files with a different valid active pair.
        h_other, c_other = self._pair("other")
        saved_h = self.tmp / "saved-host"
        saved_c = self.tmp / "saved-cold"
        shutil.copy2(host.path, saved_h)
        shutil.copy2(cold.path, saved_c)
        for source, target in (
            (h_other.path, host.path),
            (c_other.path, cold.path),
        ):
            stage = Path(str(target) + ".stage")
            shutil.copy2(source, stage)
            os.replace(stage, target)
        swapped = runtime.invoke(
            ToolRequest("live-2", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(
            (swapped.status, swapped.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        query = runtime.query_receipt("live-1", TOOL_ID, AUTH)
        self.assertEqual(
            (query.state, query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertEqual(calls, [1])
        for source, target in (
            (saved_h, host.path),
            (saved_c, cold.path),
        ):
            stage = Path(str(target) + ".stage")
            shutil.copy2(source, stage)
            os.replace(stage, target)
        restored = runtime.invoke(
            ToolRequest("live-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual((restored.status, restored.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 3])
        # Missing host file fails closed without recreating it.
        host_backup = self.tmp / "host-backup"
        os.replace(host.path, host_backup)
        cold_before = _sha(cold.path)
        missing = runtime.invoke(
            ToolRequest("live-missing", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertEqual(missing.code, "STORAGE_UNAVAILABLE")
        self.assertFalse(os.path.exists(host.path))
        missing_report = reconcile_dual_stores(
            host, cold, apply=True, request_ids=["live-1"]
        )
        self.assertEqual(missing_report["status"], "blocked")
        self.assertEqual(missing_report["counts"]["repaired"], 0)
        self.assertEqual(_sha(cold.path), cold_before)
        os.replace(host_backup, host.path)
        # Metadata tamper fails closed and can be restored.
        meta = _domain_raw(host.path)
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            raw.commit()
        finally:
            raw.close()
        tampered = runtime.invoke(
            ToolRequest("live-tamper", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(tampered.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1, 3])
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (meta[2],),
            )
            raw.commit()
        finally:
            raw.close()
        recovered = runtime.invoke(
            ToolRequest("live-4", TOOL_ID, {"value": 6}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        # Lock-time cold binding recheck during apply.
        h_lr, c_lr = self._pair("locked")
        self._terminal_host(h_lr, "lr-row")
        self._claimed_cold(c_lr, "lr-row")
        cold_rows_before = _rows(c_lr.path, "cold_history")
        original_inspect = c_lr._reconcile_inspect_row  # type: ignore[attr-defined]
        calls_n = {"n": 0}

        def racing_inspect(request_id: str) -> Any:
            result = original_inspect(request_id)
            calls_n["n"] += 1
            if calls_n["n"] == 2 and request_id == "lr-row":
                raw_conn = sqlite3.connect(c_lr.path)
                try:
                    raw_conn.execute(
                        "UPDATE runtime_domain_binding "
                        "SET domain_id = ? WHERE singleton = 1",
                        (b"Z" * 32,),
                    )
                    raw_conn.commit()
                finally:
                    raw_conn.close()
            return result

        c_lr._reconcile_inspect_row = racing_inspect  # type: ignore[attr-defined]
        try:
            report = reconcile_dual_stores(
                h_lr, c_lr, apply=True, request_ids=["lr-row"]
            )
        finally:
            c_lr._reconcile_inspect_row = original_inspect  # type: ignore[attr-defined]
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(report["counts"]["repaired"], 0)
        self.assertFalse(report["applied"])
        self.assertEqual(_rows(c_lr.path, "cold_history"), cold_rows_before)

    def test_guard_busy_tamper_and_core_cross_domain_rejection(self) -> None:
        # Active claim guard blocks writes to an unbound store.
        host, cold = self._pair("guard", bind=False)
        claim = cold.claim_reliable(
            request_id="held",
            tool_id=TOOL_ID,
            fingerprint=FP,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(claim.kind, "claimed")
        c_before = _sha(cold.path)
        busy = pair_runtime_domains(
            host, cold, allow_legacy=True
        )
        self.assertEqual(busy["status"], "busy")
        self.assertTrue(busy["busy"])
        self.assertFalse(busy["applied"])
        self.assertEqual(_sha(cold.path), c_before)
        self.assertFalse(_has_domain_table(cold.path))
        assert claim.claim_token is not None
        cold.release_claim_guard("held", claim.claim_token)
        bound = pair_runtime_domains(
            host, cold, allow_legacy=True
        )
        self.assertEqual(bound["status"], "ok")
        self.assertEqual(
            cold.lookup_reliable_status("held"), "claimed"
        )
        # Tampered metadata DDL/row fails closed.
        raw = sqlite3.connect(cold.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET role = 'host' "
                "WHERE singleton = 1"
            )
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(StoreUntrustedError):
            cold.stats()
        blocked = reconcile_dual_stores(
            host, cold, apply=True, request_ids=["held"]
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(blocked["counts"]["repaired"], 0)
        # Core/IPC cross-domain submit/query reject before any handler.
        ha, ca = self._pair("core-a")
        hb, cb = self._pair("core-b")
        calls: list[int] = []
        runtime = self._runtime(ha, cb, calls)
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            history_store=cb,
            history_keep_terminal=0,
        )
        self.managers.append(manager)
        service = LocalCoreService(
            str(self.tmp / "domain-core.sock"),
            runtime,
            manager,
            CoreHostBinding(CORE_SCOPE, AUTH),
        )
        self.services.append(service)
        service.start()
        core = SyntheticCore(service.socket_path)
        self.cores.append(core)
        submitted = core.submit_task(
            "core-op", "call-1", TOOL_ID, {"value": 1}
        )
        self.assertEqual(submitted["result"]["state"], "storage_error")
        self.assertEqual(submitted["result"]["code"], "STORE_UNTRUSTED")
        self.assertFalse(submitted["result"]["accepted"])
        queried = core.query_task("core-op", "call-1")
        self.assertEqual(queried["result"]["state"], "storage_error")
        self.assertEqual(queried["result"]["code"], "STORE_UNTRUSTED")
        self.assertEqual(calls, [])

    def test_old_handles_and_same_path_reopen_observe_binding(self) -> None:
        host, cold = self._pair("old-handles", bind=False)
        calls: list[int] = []
        old_runtime = self._runtime(host, cold, calls)
        # Explicit pairing from independent handles while old handles exist.
        other_host = SqliteStore(
            host.path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        other_cold = SqliteHistoryStore(
            cold.path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.extend((other_host, other_cold))
        bound = pair_runtime_domains(other_host, other_cold)
        self.assertEqual(bound["status"], "ok")
        first = old_runtime.invoke(
            ToolRequest("old-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual((first.status, first.code), ("ok", "OK"))
        self.assertTrue(inspect_runtime_domain(host, cold)["active"])
        # Same-path reopen with fresh handles sees the same active domain and
        # existing terminal evidence without re-execution.
        host.close() if hasattr(host, "close") else None
        cold.close()
        fresh_host = SqliteStore(
            host.path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        fresh_cold = SqliteHistoryStore(
            cold.path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.extend((fresh_host, fresh_cold))
        self.assertTrue(
            inspect_runtime_domain(fresh_host, fresh_cold)["active"]
        )
        fresh_calls: list[int] = []
        fresh_runtime = self._runtime(
            fresh_host, fresh_cold, fresh_calls
        )
        duplicate = fresh_runtime.invoke(
            ToolRequest("old-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual(duplicate.code, "OK")
        self.assertEqual(fresh_calls, [])
        self.assertEqual(calls, [1])

    def _atomic_replace(self, source: str | os.PathLike[str], target: str | os.PathLike[str]) -> None:
        stage = Path(str(target) + ".stage")
        shutil.copy2(source, stage)
        os.replace(stage, target)

    def _hook_runtime(
        self,
        host: SqliteStore,
        cold: SqliteHistoryStore,
        calls: list[int],
        hook: Any,
    ) -> ToolRuntime:
        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            calls.append(value)
            return {"value": value}

        runtime = ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
            reliable_step_hook=hook,
        )
        self.runtimes.append(runtime)
        start_plugin(
            runtime,
            make_spec(
                plugin_id=f"domain-hook-{len(self.runtimes)}",
                tool_id=TOOL_ID,
                permission=PERMISSION,
                handler=handler,
            ),
        )
        return runtime

    def test_pinned_runtime_rejects_empty_rebind_zero_rows_and_dropped_tables(
        self,
    ) -> None:
        host, cold = self._pair("pin-empty")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        first = runtime.invoke(
            ToolRequest("pin-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual((first.status, first.code), ("ok", "OK"))
        self.assertEqual(calls, [1])
        backup_h = self.tmp / "pin-restore-host"
        backup_c = self.tmp / "pin-restore-cold"
        shutil.copy2(host.path, backup_h)
        shutil.copy2(cold.path, backup_c)
        # Swap both sides to a brand-new empty unbound pair: pinned runtime
        # must never auto-initialize/rebind it.
        fresh_h, fresh_c = self._pair("pin-fresh", bind=False)
        os.replace(host.path, self.tmp / "pin-host-moved")
        self._atomic_replace(fresh_c.path, cold.path)
        fresh_c_sha = _sha(cold.path)
        swapped = runtime.invoke(
            ToolRequest("pin-2", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(
            (swapped.status, swapped.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertEqual(calls, [1])
        self.assertFalse(os.path.exists(host.path))
        self.assertFalse(_has_domain_table(cold.path))
        self.assertEqual(_sha(cold.path), fresh_c_sha)
        query = runtime.query_receipt("pin-1", TOOL_ID, AUTH)
        self.assertEqual(
            (query.state, query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        spilled = runtime.spill_terminal_history(0)
        self.assertEqual(spilled.get("domain_error"), "STORE_UNTRUSTED")
        self.assertEqual(spilled.get("spilled"), 0)
        self._atomic_replace(backup_h, host.path)
        self._atomic_replace(backup_c, cold.path)
        restored = runtime.invoke(
            ToolRequest("pin-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual((restored.status, restored.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 3])
        # Metadata rows deleted (table present with zero rows) is invalid,
        # not unbound, and cannot be rebound explicitly or automatically.
        shutil.copy2(host.path, backup_h)
        shutil.copy2(cold.path, backup_c)
        for path in (host.path, cold.path):
            raw = sqlite3.connect(path)
            try:
                raw.execute("DELETE FROM runtime_domain_binding")
                raw.commit()
            finally:
                raw.close()
        self.assertEqual(
            inspect_runtime_domain(host, cold)["status"], "invalid"
        )
        zero_rows = runtime.invoke(
            ToolRequest("pin-zero", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertEqual(zero_rows.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1, 3])
        blocked = pair_runtime_domains(
            host, cold, allow_legacy=True
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["error_code"], "STORE_UNTRUSTED")
        self.assertFalse(blocked["applied"])
        self._atomic_replace(backup_h, host.path)
        self._atomic_replace(backup_c, cold.path)
        # Dropping both metadata tables leaves unbound stores; pinned old
        # identity still rejects and no metadata table is recreated.
        shutil.copy2(host.path, backup_h)
        shutil.copy2(cold.path, backup_c)
        for path in (host.path, cold.path):
            raw = sqlite3.connect(path)
            try:
                raw.execute("DROP TABLE runtime_domain_binding")
                raw.commit()
            finally:
                raw.close()
        self.assertEqual(
            inspect_runtime_domain(host, cold)["status"], "unbound"
        )
        dropped = runtime.invoke(
            ToolRequest("pin-drop", TOOL_ID, {"value": 5}), AUTH
        )
        self.assertEqual(dropped.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1, 3])
        self.assertFalse(_has_domain_table(host.path))
        self.assertFalse(_has_domain_table(cold.path))
        self._atomic_replace(backup_h, host.path)
        self._atomic_replace(backup_c, cold.path)
        recovered = runtime.invoke(
            ToolRequest("pin-4", TOOL_ID, {"value": 6}), AUTH
        )
        self.assertEqual((recovered.status, recovered.code), ("ok", "OK"))
        self.assertEqual(calls, [1, 3, 6])

    def test_v1_binding_evidence_checked_despite_reliable_flag_or_property_raise(
        self,
    ) -> None:
        host = SqliteStore(
            str(self.tmp / "v1-evidence-host.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        cold = SqliteHistoryStore(
            str(self.tmp / "v1-evidence-cold.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=False,
            busy_timeout_s=5.0,
        )
        self.stores.extend((host, cold))
        bound = pair_runtime_domains(host, cold, allow_legacy=True)
        self.assertEqual(bound["status"], "ok", bound)
        self.assertEqual(cold.schema_version, 1)
        self.assertTrue(inspect_runtime_domain(host, cold)["active"])
        host_meta = _domain_raw(host.path)
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            raw.commit()
        finally:
            raw.close()
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)

        def raising_property(self: Any) -> bool:
            raise RuntimeError("synthetic property failure")

        with mock.patch.object(
            SqliteHistoryStore,
            "reliable_history",
            new=property(raising_property),
        ):
            rejected = runtime.invoke(
                ToolRequest("v1-evidence", TOOL_ID, {"value": 1}),
                AUTH,
            )
            self.assertEqual(rejected.code, "STORE_UNTRUSTED")
            query = runtime.query_receipt(
                "v1-evidence", TOOL_ID, AUTH
            )
            self.assertEqual(query.code, "STORE_UNTRUSTED")
            spill = runtime.spill_terminal_history(0)
            self.assertEqual(
                spill.get("domain_error"), "STORE_UNTRUSTED"
            )
            self.assertEqual(calls, [])
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (host_meta[2],),
            )
            raw.commit()
        finally:
            raw.close()
        self.assertFalse(cold.reliable_history)
        allowed = runtime.invoke(
            ToolRequest("v1-ok", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual((allowed.status, allowed.code), ("ok", "OK"))
        self.assertEqual(calls, [2])
        self.assertEqual(cold.schema_version, 1)
        # Binding evidence on the v1 cold store alone still requires both
        # sides to validate; dropping only host metadata must reject.
        host_backup = self.tmp / "v1-evidence-host-backup"
        shutil.copy2(host.path, host_backup)
        raw = sqlite3.connect(host.path)
        try:
            raw.execute("DROP TABLE runtime_domain_binding")
            raw.commit()
        finally:
            raw.close()
        calls2: list[int] = []
        runtime2 = self._runtime(host, cold, calls2)
        missing_side = runtime2.invoke(
            ToolRequest("v1-missing-host-meta", TOOL_ID, {"value": 3}),
            AUTH,
        )
        self.assertEqual(missing_side.code, "STORE_UNTRUSTED")
        self.assertEqual(calls2, [])
        self.assertFalse(_has_domain_table(host.path))
        self._atomic_replace(host_backup, host.path)

    def test_target_commitment_recovery_wrong_peer_and_same_host_racing_colds(
        self,
    ) -> None:
        import tools_runtime.domain_binding as db

        host, cold = self._pair("commit", bind=False)
        original_prepare = db._write_host_prepared

        def crash_after_prepare(*args: Any, **kwargs: Any) -> Any:
            result = original_prepare(*args, **kwargs)
            raise RuntimeError("synthetic crash after host prepare")

        with mock.patch.object(
            db, "_write_host_prepared", side_effect=crash_after_prepare
        ):
            crashed = pair_runtime_domains(host, cold)
        self.assertEqual(crashed["status"], "blocked")
        self.assertTrue(crashed["applied"])
        state = inspect_runtime_domain(host, cold)
        self.assertEqual(
            (state["status"], state["host_state"], state["history_state"]),
            ("prepared", "prepared", "unbound"),
        )
        self.assertTrue(state["can_resume"])
        self.assertFalse(state["active"])
        prepared_domain = _domain_raw(host.path)[2]
        host_sha = _sha(host.path)
        cold_sha = _sha(cold.path)
        # Another empty cold at a different path, even with allow_legacy,
        # cannot resume.
        wrong = SqliteHistoryStore(
            str(self.tmp / "commit-wrong.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.append(wrong)
        wrong_sha = _sha(wrong.path)
        rejected_wrong = pair_runtime_domains(
            host, wrong, allow_legacy=True
        )
        self.assertEqual(rejected_wrong["status"], "blocked")
        self.assertEqual(rejected_wrong["error_code"], "STORE_UNTRUSTED")
        self.assertFalse(rejected_wrong["applied"])
        self.assertEqual(_sha(wrong.path), wrong_sha)
        self.assertFalse(_has_domain_table(wrong.path))
        self.assertEqual(_sha(host.path), host_sha)
        # A different cold that has an unbound identity row still mismatches
        # the host's committed target digest.
        h2, c2 = self._pair("commit-other", bind=False)
        with mock.patch.object(
            db, "_write_host_prepared", side_effect=crash_after_prepare
        ):
            pair_runtime_domains(h2, c2)
        other_path = str(self.tmp / "commit-other-cold-copy.sqlite3")
        shutil.copy2(c2.path, other_path)
        other = SqliteHistoryStore(
            other_path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.append(other)
        other_sha = _sha(other.path)
        rejected_identity = pair_runtime_domains(
            host, other, allow_legacy=True
        )
        self.assertEqual(rejected_identity["status"], "blocked")
        self.assertEqual(
            rejected_identity["error_code"], "STORE_UNTRUSTED"
        )
        self.assertEqual(_sha(other.path), other_sha)
        self.assertEqual(_sha(host.path), host_sha)
        # Same-path replacement with a different empty cold file is
        # rejected; restoring the original cold allows only that peer.
        cold_backup = self.tmp / "commit-original-cold"
        shutil.copy2(cold.path, cold_backup)
        replacement = SqliteHistoryStore(
            str(self.tmp / "commit-replacement.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.append(replacement)
        self._atomic_replace(replacement.path, cold.path)
        replacement_sha = _sha(cold.path)
        replaced = pair_runtime_domains(
            host, cold, allow_legacy=True
        )
        self.assertEqual(replaced["status"], "blocked")
        self.assertEqual(replaced["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(_sha(host.path), host_sha)
        self.assertEqual(_sha(cold.path), replacement_sha)
        self._atomic_replace(cold_backup, cold.path)
        self.assertEqual(_sha(cold.path), cold_sha)
        # Restarted/reopened handles recover only the original target.
        host_restart = SqliteStore(
            host.path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        cold_restart = SqliteHistoryStore(
            cold.path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.extend((host_restart, cold_restart))
        resumed = pair_runtime_domains(host_restart, cold_restart)
        self.assertEqual(
            (resumed["status"], resumed["action"], resumed["applied"]),
            ("ok", "resumed", True),
        )
        self.assertTrue(inspect_runtime_domain(host_restart, cold_restart)["active"])
        self.assertEqual(_domain_raw(cold.path)[2], prepared_domain)
        # Automatic initialization must never resume an interrupted state.
        auto_code, _ = __import__(
            "tools_runtime.domain_binding", fromlist=["validate_runtime_domain"]
        ).validate_runtime_domain(h2, c2, auto_new=True)
        self.assertEqual(auto_code, "STORE_UNTRUSTED")
        self.assertEqual(
            inspect_runtime_domain(h2, c2)["status"], "prepared"
        )
        explicit = pair_runtime_domains(h2, c2)
        self.assertEqual(explicit["status"], "ok")
        # Same host, two different cold stores concurrently: at most one
        # target binds; the losing cold must remain untouched/unbound.
        shared_host = SqliteStore(
            str(self.tmp / "shared-host.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        cold_a = SqliteHistoryStore(
            str(self.tmp / "shared-cold-a.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        cold_b = SqliteHistoryStore(
            str(self.tmp / "shared-cold-b.sqlite3"),
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.extend((shared_host, cold_a, cold_b))
        cold_a_sha = _sha(cold_a.path)
        cold_b_sha = _sha(cold_b.path)
        barrier = threading.Barrier(2)
        results: list[dict[str, Any]] = []
        errors: list[BaseException] = []

        def racer(cold_store: SqliteHistoryStore) -> None:
            try:
                barrier.wait(timeout=3.0)
                results.append(
                    pair_runtime_domains(shared_host, cold_store)
                )
            except BaseException as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=racer, args=(cold_a,)),
            threading.Thread(target=racer, args=(cold_b,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10.0)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 2)
        active_a = inspect_runtime_domain(shared_host, cold_a)["active"]
        active_b = inspect_runtime_domain(shared_host, cold_b)["active"]
        self.assertNotEqual(active_a, active_b)
        loser = cold_b if active_a else cold_a
        self.assertFalse(_has_domain_table(loser.path))
        self.assertEqual(_rows(loser.path, "cold_history"), [])
        self.assertEqual(
            _sha(loser.path),
            cold_b_sha if active_a else cold_a_sha,
        )
        self.assertTrue(
            all(
                r["status"] in ("ok", "blocked", "busy")
                for r in results
            )
        )

    def test_auto_init_lock_revalidation_rejects_readiness_and_identity_changes(
        self,
    ) -> None:
        import tools_runtime.domain_binding as db

        # If a concurrent writer adds a host row after lock inspection but
        # before the identity write transaction, auto-binding refuses.
        host, cold = self._pair("auto-race", bind=False)
        original_identity = db._write_host_identity_tx

        def inject_row(
            host_store: Any, expected_snapshot: dict[str, Any], **kwargs: Any
        ) -> Any:
            result = host_store.claim("race-row", TOOL_ID, FP)
            self.assertEqual(result.kind, "claimed")
            return original_identity(
                host_store, expected_snapshot, **kwargs
            )

        with mock.patch.object(
            db, "_write_host_identity_tx", side_effect=inject_row
        ):
            code, _ = db.validate_runtime_domain(
                host, cold, auto_new=True
            )
        self.assertEqual(code, "STORE_UNTRUSTED")
        self.assertFalse(_has_domain_table(host.path))
        self.assertFalse(_has_domain_table(cold.path))
        self.assertFalse(inspect_runtime_domain(host, cold)["active"])
        # Under-lock rejudgment cannot upgrade auto-init into resume even
        # when the locked state is a resumable host-prepared state.
        h_prep, c_prep = self._pair("auto-prep", bind=False)
        original_prepare = db._write_host_prepared

        def crash_after_prepare(*args: Any, **kwargs: Any) -> Any:
            result = original_prepare(*args, **kwargs)
            raise RuntimeError("synthetic crash after host prepare")

        with mock.patch.object(
            db, "_write_host_prepared", side_effect=crash_after_prepare
        ):
            pair_runtime_domains(h_prep, c_prep)
        h_fresh, c_fresh = self._pair("auto-fresh", bind=False)
        real_inspect = db._inspect_internal
        counter = {"n": 0}

        def racing_inspect(
            host_store: Any, history_store: Any
        ) -> Any:
            counter["n"] += 1
            if counter["n"] <= 2:
                return real_inspect(h_fresh, c_fresh)
            return real_inspect(host_store, history_store)

        prep_sha_h = _sha(h_prep.path)
        prep_sha_c = _sha(c_prep.path)
        with mock.patch.object(
            db, "_inspect_internal", side_effect=racing_inspect
        ):
            code2, _ = db.validate_runtime_domain(
                h_prep, c_prep, auto_new=True
            )
        self.assertEqual(code2, "STORE_UNTRUSTED")
        state2 = inspect_runtime_domain(h_prep, c_prep)
        self.assertEqual(
            (state2["status"], state2["host_state"], state2["history_state"]),
            ("prepared", "prepared", "unbound"),
        )
        self.assertEqual(_sha(h_prep.path), prep_sha_h)
        self.assertEqual(_sha(c_prep.path), prep_sha_c)

    def test_expected_domain_write_primitives_and_readonly_no_mutation(
        self,
    ) -> None:
        from tools_runtime.store import StoreUnavailableError
        from tools_runtime.reconcile import (
            _HOST_LOCKED_AUTHORITY,
            _apply_host_terminal_claim_locked,
        )

        ha, ca = self._pair("prim-a")
        hb, cb = self._pair("prim-b")
        _, host_rec, cold_rec = _raw_inspect_domain(ha, ca)
        assert host_rec is not None and cold_rec is not None
        # Missing host is never recreated by expected-domain claim/finish.
        missing_path = str(self.tmp / "prim-missing-host.sqlite3")
        missing_host = SqliteStore(
            missing_path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        with self.assertRaises(StoreUnavailableError):
            missing_host.claim(
                "prim-missing", TOOL_ID, FP, expected_domain=host_rec
            )
        self.assertFalse(os.path.exists(missing_path))
        with self.assertRaises(StoreUnavailableError):
            missing_host.finish_terminal(
                "prim-missing", TOOL_ID, FP, "OK",
                expected_domain=host_rec,
            )
        self.assertFalse(os.path.exists(missing_path))
        # Foreign/missing-metadata host writes are rejected with zero writes.
        hb_sha = _sha(hb.path)
        with self.assertRaises(StoreError):
            hb.claim("prim-foreign", TOOL_ID, FP, expected_domain=host_rec)
        self.assertEqual(_sha(hb.path), hb_sha)
        self.assertEqual(_rows(hb.path, "tool_requests"), [])
        claimed = hb.claim("prim-row", TOOL_ID, FP)
        self.assertEqual(claimed.kind, "claimed")
        with self.assertRaises(StoreError):
            hb.finish_terminal(
                "prim-row", TOOL_ID, FP, "OK", expected_domain=host_rec
            )
        row_after = hb.lookup_invocation("prim-row")
        assert row_after is not None
        self.assertEqual(row_after.phase, "claimed")
        # Cold claim/finish expected-domain checks inside their write
        # transactions; foreign/missing stores get zero writes and release
        # any local guard.
        cb_sha = _sha(cb.path)
        with self.assertRaises(StoreError):
            cb.claim_reliable(
                request_id="prim-cold-foreign",
                tool_id=TOOL_ID,
                fingerprint=FP,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
                expected_domain=cold_rec,
            )
        self.assertEqual(_sha(cb.path), cb_sha)
        self.assertEqual(_rows(cb.path, "cold_history"), [])
        self.assertEqual(getattr(cb, "_claim_guards", {}), {})
        cold_missing_path = str(self.tmp / "prim-missing-cold.sqlite3")
        cold_missing = SqliteHistoryStore(
            cold_missing_path,
            page_size=1024,
            max_pages=128,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.append(cold_missing)
        cold_missing.close()
        for suffix in ("", ".reliable.lock"):
            try:
                os.unlink(cold_missing_path + suffix)
            except OSError:
                pass
        with self.assertRaises(StoreUnavailableError):
            cold_missing.claim_reliable(
                request_id="prim-cold-missing",
                tool_id=TOOL_ID,
                fingerprint=FP,
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
                expected_domain=cold_rec,
            )
        self.assertFalse(os.path.exists(cold_missing_path))
        cb_claim = cb.claim_reliable(
            request_id="prim-cold-row",
            tool_id=TOOL_ID,
            fingerprint=FP,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            source="runtime",
        )
        self.assertEqual(cb_claim.kind, "claimed")
        assert cb_claim.claim_token is not None
        cb_sha2 = _sha(cb.path)
        with self.assertRaises(StoreError):
            cb.finish_claim(
                "prim-cold-row",
                cb_claim.claim_token,
                outcome_code="OK",
                expected_domain=cold_rec,
            )
        self.assertEqual(_sha(cb.path), cb_sha2)
        self.assertEqual(
            cb.lookup_reliable_status("prim-cold-row"), "claimed"
        )
        self.assertEqual(getattr(cb, "_claim_guards", {}), {})
        # Reconcile repair primitive requires expected domain parameters and
        # rejects explicit None/untrusted values.
        base_kwargs = {
            "authority": _HOST_LOCKED_AUTHORITY,
            "request_id": "prim-row",
            "expected_tool_id": TOOL_ID,
            "expected_fingerprint": FP,
            "expected_ownership": "unmanaged",
            "expected_outcome_code": "OK",
            "expected_raw_snapshot": (0,) * 17,
        }
        with self.assertRaises(TypeError):
            _apply_host_terminal_claim_locked(ca, **base_kwargs)  # type: ignore[call-arg]
        with self.assertRaises(StoreUntrustedError):
            _apply_host_terminal_claim_locked(
                ca,
                **base_kwargs,
                expected_domain_host=None,
                expected_domain_history=None,
            )  # type: ignore[arg-type]
        # Read-only inspection/validation/preview never create locks or
        # mutate active or unbound stores.
        ro_host, ro_cold = self._pair("prim-ro")
        for lock in (
            Path(ro_host.path + ".reliable.lock"),
            Path(ro_cold.path + ".reliable.lock"),
        ):
            if lock.exists():
                lock.unlink()
        ro_before = {p.name: _sha(p) for p in self.tmp.iterdir() if p.is_file() and p.parent == self.tmp}
        ro_ro_host = SqliteStore.open_existing_readonly(ro_host.path)
        ro_ro_cold = SqliteHistoryStore.open_existing(
            ro_cold.path, writable=False
        )
        self.stores.extend((ro_ro_host, ro_ro_cold))
        self.assertTrue(
            inspect_runtime_domain(ro_ro_host, ro_ro_cold)["active"]
        )
        validate_code, _ = __import__(
            "tools_runtime.domain_binding", fromlist=["validate_runtime_domain"]
        ).validate_runtime_domain(
            ro_ro_host, ro_ro_cold, auto_new=False
        )
        self.assertIsNone(validate_code)
        preview = reconcile_dual_stores(
            ro_ro_host, ro_ro_cold, request_ids=["never-row"]
        )
        self.assertTrue(preview["read_only"])
        self.assertFalse(preview["applied"])
        ro_after = {p.name: _sha(p) for p in self.tmp.iterdir() if p.is_file() and p.parent == self.tmp}
        self.assertEqual(ro_after, ro_before)
        self.assertFalse(os.path.exists(ro_host.path + ".reliable.lock"))
        self.assertFalse(os.path.exists(ro_cold.path + ".reliable.lock"))
        un_host, un_cold = self._pair("prim-ro-unbound", bind=False)
        lock_path = Path(un_cold.path + ".reliable.lock")
        if lock_path.exists():
            lock_path.unlink()
        un_before = (
            os.path.exists(un_host.path),
            _sha(un_cold.path),
            _has_domain_table(un_cold.path),
        )
        self.assertFalse(inspect_runtime_domain(un_host, un_cold)["active"])
        un_code, _ = __import__(
            "tools_runtime.domain_binding", fromlist=["validate_runtime_domain"]
        ).validate_runtime_domain(
            un_host, un_cold, auto_new=False
        )
        self.assertEqual(un_code, "STORE_UNTRUSTED")
        self.assertEqual(
            (
                os.path.exists(un_host.path),
                _sha(un_cold.path),
                _has_domain_table(un_cold.path),
            ),
            un_before,
        )
        self.assertFalse(lock_path.exists())
        self.assertFalse(
            os.path.exists(un_host.path + ".reliable.lock")
        )

    def test_hook_domain_switch_zero_foreign_write_unknown_and_waiters(
        self,
    ) -> None:
        def run_case(
            name: str,
            step: str,
            target: str,
            action: str,
            *,
            expected_code: str,
            expected_calls: int,
        ) -> None:
            ha, ca = self._pair(f"hook-{name}-a")
            hb, cb = self._pair(f"hook-{name}-b")
            calls: list[int] = []
            backup = self.tmp / f"hook-{name}-backup"
            path = ha.path if target == "host" else ca.path
            foreign = hb.path if target == "host" else cb.path
            foreign_sha = _sha(foreign)

            def hook(step_name: str, rid: str) -> None:
                if step_name != step:
                    return
                if action == "swap":
                    shutil.copy2(path, backup)
                    stage = Path(str(path) + ".stage")
                    shutil.copy2(foreign, stage)
                    os.replace(stage, path)
                elif action == "delete":
                    os.replace(path, backup)

            runtime = self._hook_runtime(ha, ca, calls, hook)
            receipt = runtime.invoke(
                ToolRequest(f"hook-{name}", TOOL_ID, {"value": 1}),
                AUTH,
            )
            self.assertEqual(
                (receipt.status, receipt.code),
                ("unknown", expected_code),
                name,
            )
            self.assertEqual(len(calls), expected_calls, name)
            self.assertEqual(_sha(foreign), foreign_sha, name)
            self.assertEqual(getattr(ca, "_claim_guards", {}), {}, name)
            if action == "delete":
                self.assertFalse(os.path.exists(path), name)
            os.replace(backup, path)
            restarted_calls: list[int] = []
            restarted = self._runtime(ha, ca, restarted_calls)
            retry = restarted.invoke(
                ToolRequest(f"hook-{name}", TOOL_ID, {"value": 1}),
                AUTH,
            )
            self.assertEqual(restarted_calls, [], name)
            self.assertIn(
                retry.code,
                (
                    "OUTCOME_UNKNOWN",
                    "TERMINAL_WRITE_FAILED",
                    "STORE_UNTRUSTED",
                ),
                name,
            )
            self.assertIn(
                retry.status, ("unknown", "storage_error"), name
            )

        run_case(
            "claim-host-swap",
            "claim_committed",
            "host",
            "swap",
            expected_code="OUTCOME_UNKNOWN",
            expected_calls=0,
        )
        run_case(
            "claim-host-delete",
            "claim_committed",
            "host",
            "delete",
            expected_code="OUTCOME_UNKNOWN",
            expected_calls=0,
        )
        run_case(
            "before-handler-host-delete",
            "before_handler",
            "host",
            "delete",
            expected_code="OUTCOME_UNKNOWN",
            expected_calls=0,
        )
        run_case(
            "before-handler-cold-swap",
            "before_handler",
            "cold",
            "swap",
            expected_code="OUTCOME_UNKNOWN",
            expected_calls=0,
        )
        run_case(
            "before-terminal-host-swap",
            "before_terminal_write",
            "host",
            "swap",
            expected_code="TERMINAL_WRITE_FAILED",
            expected_calls=1,
        )
        run_case(
            "before-terminal-cold-swap",
            "before_terminal_write",
            "cold",
            "swap",
            expected_code="TERMINAL_WRITE_FAILED",
            expected_calls=1,
        )
        run_case(
            "after-host-terminal-cold-swap",
            "after_sqlite_terminal_before_cold_finish",
            "cold",
            "swap",
            expected_code="TERMINAL_WRITE_FAILED",
            expected_calls=1,
        )
        # A waiting duplicate invocation is released with Unknown when the
        # first invocation detects a host swap just before the handler.
        ha, ca = self._pair("hook-waiter-a")
        hb, _ = self._pair("hook-waiter-b")
        rid = "hook-waiter"
        calls: list[int] = []
        backup = self.tmp / "hook-waiter-backup"
        hook_ready = threading.Event()
        waiter_result: list[Any] = []
        waiter_errors: list[BaseException] = []

        def waiter() -> None:
            try:
                hook_ready.wait(3.0)
                waiter_result.append(
                    restarted.invoke(
                        ToolRequest(rid, TOOL_ID, {"value": 1}),
                        AUTH,
                    )
                )
            except BaseException as exc:
                waiter_errors.append(exc)

        def waiter_hook(step_name: str, step_rid: str) -> None:
            if step_name != "before_handler" or step_rid != rid:
                return
            hook_ready.set()
            deadline = time.monotonic() + 3.0
            with restarted._cond:
                while time.monotonic() < deadline:
                    record = restarted._requests.get(rid)
                    if record is not None and record.waiters >= 1:
                        break
                    restarted._cond.wait(0.02)
            shutil.copy2(ha.path, backup)
            stage = Path(str(ha.path) + ".stage")
            shutil.copy2(hb.path, stage)
            os.replace(stage, ha.path)

        restarted = self._hook_runtime(ha, ca, calls, waiter_hook)
        waiter_thread = threading.Thread(target=waiter)
        waiter_thread.start()
        try:
            primary = restarted.invoke(
                ToolRequest(rid, TOOL_ID, {"value": 1}), AUTH
            )
        finally:
            waiter_thread.join(timeout=5.0)
        self.assertFalse(waiter_thread.is_alive())
        self.assertEqual(waiter_errors, [])
        self.assertEqual(calls, [])
        self.assertEqual(
            (primary.status, primary.code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(len(waiter_result), 1)
        self.assertEqual(
            (waiter_result[0].status, waiter_result[0].code),
            ("unknown", "OUTCOME_UNKNOWN"),
        )
        self.assertEqual(getattr(ca, "_claim_guards", {}), {})
        os.replace(backup, ha.path)

    def test_query_queue_and_spill_reject_domain_tamper(self) -> None:
        host, cold = self._pair("mgrt")
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls)
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            history_store=cold,
            history_keep_terminal=0,
        )
        self.managers.append(manager)
        first = manager.submit_task(
            ToolRequest("mgr-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertTrue(first.accepted)
        done = manager.wait_task(
            "mgr-1", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual((done.state, done.code), ("terminal", "OK"))
        self.assertEqual(calls, [1])
        meta = _domain_raw(host.path)
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            raw.commit()
        finally:
            raw.close()
        queued = manager.submit_task(
            ToolRequest("mgr-2", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(
            (queued.state, queued.code, queued.accepted),
            ("storage_error", "STORE_UNTRUSTED", False),
        )
        manager_query = manager.query_task(
            "mgr-1", TOOL_ID, AUTH
        )
        self.assertEqual(
            (manager_query.state, manager_query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        waited = manager.wait_task(
            "mgr-1", TOOL_ID, AUTH, timeout_s=0.5
        )
        self.assertEqual(
            (waited.state, waited.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        spill = manager.spill_history(0)
        self.assertEqual(spill.get("domain_error"), "STORE_UNTRUSTED")
        self.assertEqual(spill.get("spilled"), 0)
        runtime_query = runtime.query_receipt(
            "mgr-1", TOOL_ID, AUTH
        )
        self.assertEqual(
            (runtime_query.state, runtime_query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        rejected = runtime.invoke(
            ToolRequest("mgr-3", TOOL_ID, {"value": 3}), AUTH
        )
        self.assertEqual(rejected.code, "STORE_UNTRUSTED")
        self.assertEqual(calls, [1])
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (meta[2],),
            )
            raw.commit()
        finally:
            raw.close()
        restored = manager.query_task("mgr-1", TOOL_ID, AUTH)
        self.assertEqual((restored.state, restored.code), ("terminal", "OK"))
        second = manager.submit_task(
            ToolRequest("mgr-4", TOOL_ID, {"value": 4}), AUTH
        )
        self.assertTrue(second.accepted)
        done2 = manager.wait_task(
            "mgr-4", TOOL_ID, AUTH, timeout_s=3.0
        )
        self.assertEqual((done2.state, done2.code), ("terminal", "OK"))
        self.assertEqual(calls, [1, 4])

    def test_queued_task_domain_switch_before_handler_rejected(self) -> None:
        host, cold = self._pair("queue-switch")
        calls: list[int] = []
        started = threading.Event()
        release = threading.Event()
        self.addCleanup(release.set)

        def handler(arguments: dict[str, Any], context: Any) -> Any:
            value = int(arguments["value"])
            calls.append(value)
            if value == 1:
                started.set()
                self.assertTrue(release.wait(3.0))
            return {"value": value}

        runtime = ToolRuntime(
            store=host,
            history_store=cold,
            history_keep_terminal=0,
            cleanup_grace_s=0.05,
        )
        self.runtimes.append(runtime)
        start_plugin(
            runtime,
            make_spec(
                plugin_id="domain-queue-plugin",
                tool_id=TOOL_ID,
                permission=PERMISSION,
                handler=handler,
            ),
        )
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            history_store=cold,
            history_keep_terminal=0,
        )
        self.managers.append(manager)
        first = manager.submit_task(
            ToolRequest("queue-1", TOOL_ID, {"value": 1}), AUTH
        )
        self.assertTrue(first.accepted)
        self.assertTrue(started.wait(2.0))
        second = manager.submit_task(
            ToolRequest("queue-2", TOOL_ID, {"value": 2}), AUTH
        )
        self.assertTrue(second.accepted)
        self.assertEqual(second.state, "queued")
        meta = _domain_raw(host.path)
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (b"Z" * 32,),
            )
            raw.commit()
        finally:
            raw.close()
        release.set()
        first_done = manager.wait_task(
            "queue-1", TOOL_ID, AUTH, timeout_s=4.0
        )
        self.assertEqual(calls, [1])
        self.assertIn(
            (first_done.state, first_done.code),
            (
                ("unknown", "TERMINAL_WRITE_FAILED"),
                ("storage_error", "STORE_UNTRUSTED"),
            ),
        )
        second_done = manager.wait_task(
            "queue-2", TOOL_ID, AUTH, timeout_s=4.0
        )
        self.assertEqual(calls, [1])
        self.assertIn(
            (second_done.state, second_done.code),
            (
                ("storage_error", "STORE_UNTRUSTED"),
                ("unknown", "OUTCOME_UNKNOWN"),
            ),
        )
        # wait_task may return the domain storage error before the in-flight
        # handler worker finishes its cleanup; wait for manager idle so the
        # guard-release invariant is checked deterministically.
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            stats = manager.stats()
            if (
                stats.queued_tasks == 0
                and stats.running_tasks == 0
                and stats.active_dispatches == 0
                and stats.cleaning_tasks == 0
                and not getattr(cold, "_claim_guards", {})
            ):
                break
            time.sleep(0.01)
        self.assertEqual(getattr(cold, "_claim_guards", {}), {})
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE runtime_domain_binding SET domain_id = ? "
                "WHERE singleton = 1",
                (meta[2],),
            )
            raw.commit()
        finally:
            raw.close()

    def test_acceptance_cli_smoke_and_output_is_sanitized(self) -> None:
        out_dir = self.tmp / "accept-out"
        out_dir.mkdir(mode=0o700)
        output = out_dir / "report.json"
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error::ResourceWarning",
                str(ROOT_DIR / "domain_binding_acceptance.py"),
                "--output",
                str(output),
            ],
            cwd=str(ROOT_DIR),
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"stdout={proc.stdout}\nstderr={proc.stderr}",
        )
        data = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "passed")
        self.assertEqual(data["failed_checks"], [])
        self.assertEqual(
            data["checks_passed"], data["checks_total"]
        )
        self.assertGreaterEqual(data["checks_total"], 40)
        self.assertTrue(data["cleanup"]["temp_dir_removed"])
        self.assertEqual(data["cleanup"]["errors"], [])
        self.assertGreaterEqual(len(data["children"]), 10)
        rendered = output.read_text(encoding="utf-8")
        self.assertNotIn(str(ROOT_DIR), rendered)
        self.assertNotIn(TOOL_ID, rendered)
        self.assertNotIn(PERMISSION, rendered)
        self.assertNotIn(FP, rendered)
        self.assertNotIn("phase1-1", rendered)


if __name__ == "__main__":
    unittest.main()
