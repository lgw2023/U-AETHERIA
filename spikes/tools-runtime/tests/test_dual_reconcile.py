from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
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
    StoreCapacityError,
    StoreError,
    StoreUnavailableError,
    StoreUntrustedError,
    SyntheticCore,
    ToolRequest,
    ToolRuntime,
    ToolSpec,
    derive_core_request_id,
    pair_runtime_domains,
    reconcile_dual_stores,
)
from tools_runtime.history_store import (  # noqa: E402
    _CLAIM_MESSAGE,
    _CONFLICT_MESSAGE,
    _LEGACY_CLAIM_MESSAGE,
    _RECLAIMED_SUMMARY_MESSAGE,
    _STORAGE_MESSAGES,
    _SUMMARY_MESSAGE,
    _UNKNOWN_MESSAGE,
    _sqlite_record_payload_size,
)
from tools_runtime.store import _TABLE_DDL_V1  # noqa: E402
from durable_test_support import (  # noqa: E402
    make_spec,
    start_plugin,
)

TOOL_ID = "recon.tool"
PERMISSION = "recon.run"
TOOL_ID_OTHER = "recon.other"
AUTH = Authorization.of(PERMISSION)


def _fingerprint(value: int = 1) -> str:
    canonical = json.dumps(
        {"value": value},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _file_digest(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _raw_rows(path: str, table: str) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(path)
    try:
        return [
            tuple(row)
            for row in conn.execute(
                f"SELECT * FROM {table} ORDER BY request_id"
            ).fetchall()
        ]
    finally:
        conn.close()


def _cold_record(
    request_id: str,
    *,
    tool_id: str = TOOL_ID,
    fingerprint: str | None = None,
    ownership: str = "unmanaged",
    source: str = "runtime",
    receipt_status: str = "terminal_summary",
    receipt_code: str = "OK",
    receipt_message: str = _RECLAIMED_SUMMARY_MESSAGE,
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
        tool_id=tool_id,
        fingerprint=fingerprint or _fingerprint(),
        ownership=ownership,
        manager_binding=manager_binding,
        grant_binding=grant_binding,
        required_permissions=permissions,
        receipt_status=receipt_status,
        receipt_code=receipt_code,
        receipt_message=receipt_message,
        reclaimed=True,
        cancel_requested=False,
        completed_seq=None,
        source=source,
    )


class _ReconcileBase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.mkdtemp(prefix=".dr", dir=str(ROOT_DIR))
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
        self._counter = 0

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
        name: str = "pair",
        *,
        host_timeout: float = 5.0,
        cold_timeout: float = 5.0,
        cold_pages: int = 128,
        page_size: int = 1024,
        reliable_history: bool = True,
    ) -> tuple[SqliteStore, SqliteHistoryStore]:
        host = SqliteStore(
            str(self.tmp / f"{name}-host.sqlite3"),
            page_size=page_size,
            max_pages=128,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
            busy_timeout_s=host_timeout,
        )
        cold = SqliteHistoryStore(
            str(self.tmp / f"{name}-cold.sqlite3"),
            page_size=page_size,
            max_pages=cold_pages,
            insert_headroom_pages=2,
            journal_reserve_pages=2,
            reliable_history=reliable_history,
            busy_timeout_s=cold_timeout,
        )
        self.stores.extend((host, cold))
        binding = pair_runtime_domains(
            host, cold, allow_legacy=True
        )
        assert binding["status"] == "ok", binding
        return host, cold

    def _runtime(
        self,
        host: SqliteStore | None,
        cold: SqliteHistoryStore | None,
        *,
        calls: list[Any] | None = None,
    ) -> ToolRuntime:
        calls = calls if calls is not None else []

        def handler(
            arguments: dict[str, Any], context: Any
        ) -> Any:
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
                plugin_id=f"reconcile-plugin-{len(self.runtimes)}",
                tool_id=TOOL_ID,
                permission=PERMISSION,
                handler=handler,
            ),
        )
        return runtime

    @staticmethod
    def _claim_host(
        host: SqliteStore,
        request_id: str,
        *,
        tool_id: str = TOOL_ID,
        fingerprint: str | None = None,
        ownership: str = "unmanaged",
        terminal: bool = True,
        outcome: str = "OK",
    ) -> None:
        fp = fingerprint or _fingerprint()
        claimed = host.claim(
            request_id,
            tool_id,
            fp,
            ownership=ownership,
        )
        assert claimed.kind == "claimed", claimed
        if terminal:
            host.finish_terminal(
                request_id,
                tool_id,
                fp,
                outcome,
                ownership=ownership,
            )

    @staticmethod
    def _claim_cold(
        cold: SqliteHistoryStore,
        request_id: str,
        *,
        tool_id: str = TOOL_ID,
        fingerprint: str | None = None,
        ownership: str = "unmanaged",
        source: str = "runtime",
        permissions: frozenset[str] | None = None,
        manager_binding: bytes | None = None,
        grant_binding: bytes | None = None,
        release: bool = True,
    ) -> bytes:
        fp = fingerprint or _fingerprint()
        if source == "runtime":
            permissions = None
        elif permissions is None:
            permissions = frozenset({PERMISSION})
        result = cold.claim_reliable(
            request_id=request_id,
            tool_id=tool_id,
            fingerprint=fp,
            ownership=ownership,
            manager_binding=manager_binding,
            grant_binding=grant_binding,
            required_permissions=permissions,
            source=source,
        )
        assert result.kind == "claimed", result
        assert result.claim_token is not None
        if release:
            assert cold.release_claim_guard(
                request_id, result.claim_token
            )
        return result.claim_token

    def _repairable_pair(
        self,
        name: str,
        request_id: str,
        *,
        outcome: str = "OK",
        fingerprint: str | None = None,
    ) -> tuple[SqliteStore, SqliteHistoryStore]:
        host, cold = self._pair(name)
        fp = fingerprint or _fingerprint()
        self._claim_host(
            host,
            request_id,
            fingerprint=fp,
            outcome=outcome,
        )
        self._claim_cold(
            cold, request_id, fingerprint=fp, release=True
        )
        return host, cold

    def _blocked_cold_snapshot(
        self, cold: SqliteHistoryStore, request_id: str
    ) -> dict[str, Any]:
        status, raw = cold._reconcile_inspect_row(request_id)
        if raw is None:
            return {"schema": status, "raw": None}
        return {
            "schema": status,
            "status": raw.receipt_status,
            "code": raw.receipt_code,
            "message": raw.receipt_message,
            "padding": (
                raw.terminal_padding.hex()
                if raw.terminal_padding is not None
                else None
            ),
            "hash": raw.claim_token_hash.hex()
            if raw.claim_token_hash is not None
            else None,
        }

    def test_preview_apply_restart_runtime_manager_core(self) -> None:
        host, cold = self._pair()
        rid = derive_core_request_id(
            "reconcile-scope", "reconcile-op", "call-1"
        )
        fp = _fingerprint(1)
        self._claim_host(host, rid, fingerprint=fp)
        self._claim_cold(
            cold, rid, fingerprint=fp, release=True
        )
        # A released claim leaves an existing lock file; preview must not
        # modify either database or the lock file.
        host_path = host.path
        cold_path = cold.path
        lock_path = cold_path + ".reliable.lock"
        if os.path.exists(lock_path):
            os.unlink(lock_path)
        host_digest = _file_digest(host_path)
        cold_digest = _file_digest(cold_path)
        preview = reconcile_dual_stores(host, cold)
        self.assertEqual(preview["status"], "ok")
        self.assertTrue(preview["read_only"])
        self.assertFalse(preview["applied"])
        self.assertEqual(preview["mode"], "preview")
        self.assertEqual(preview["counts"]["repairable"], 1)
        self.assertEqual(preview["counts"]["repaired"], 0)
        self.assertEqual(
            preview["entries"][0]["action"], "would_repair"
        )
        self.assertEqual(_file_digest(host_path), host_digest)
        self.assertEqual(_file_digest(cold_path), cold_digest)
        self.assertFalse(os.path.exists(lock_path))
        self.assertEqual(
            cold.lookup_reliable_status(rid), "claimed"
        )
        self.assertEqual(
            host.lookup_invocation(rid).phase, "terminal"
        )

        applied = reconcile_dual_stores(
            host, cold, apply=True
        )
        self.assertEqual(applied["status"], "ok")
        self.assertFalse(applied["read_only"])
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["counts"]["repaired"], 1)
        self.assertEqual(
            applied["entries"][0]["action"], "repaired"
        )
        self.assertEqual(
            cold.lookup_reliable_status(rid),
            "terminal_summary",
        )
        row = cold.lookup_record(rid)
        assert row is not None
        self.assertEqual(
            (row.receipt_status, row.receipt_code),
            ("terminal_summary", "OK"),
        )
        self.assertEqual(cold.stats()["reliable_reconciled_total"], 1)
        # Host file was only read; row unchanged.
        host_row = host.lookup_invocation(rid)
        assert host_row is not None
        self.assertEqual(
            (host_row.tool_id, host_row.fingerprint, host_row.phase, host_row.outcome_code),
            (TOOL_ID, fp, "terminal", "OK"),
        )
        second = reconcile_dual_stores(
            host, cold, apply=True
        )
        self.assertEqual(second["counts"]["consistent"], 1)
        self.assertEqual(second["counts"]["repaired"], 0)
        self.assertEqual(second["counts"]["repairable"], 0)
        self.assertEqual(cold.stats()["reliable_reconciled_total"], 1)

        calls: list[int] = []
        runtime = self._runtime(host, cold, calls=calls)
        queried = runtime.query_receipt(rid, TOOL_ID, AUTH)
        self.assertEqual(
            (queried.state, queried.status, queried.code),
            ("terminal", "ok", "OK"),
        )
        replay = runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 1}), AUTH
        )
        self.assertEqual(
            (replay.status, replay.code, replay.result),
            ("terminal_summary", "OK", None),
        )
        conflict = runtime.invoke(
            ToolRequest(rid, TOOL_ID, {"value": 2}), AUTH
        )
        self.assertEqual(
            (conflict.status, conflict.code),
            ("conflict", "REQUEST_CONFLICT"),
        )
        self.assertEqual(calls, [])
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            max_tracked_tasks=8,
            history_store=cold,
            history_keep_terminal=0,
        )
        self.managers.append(manager)
        view = manager.query_task(rid, TOOL_ID, AUTH)
        self.assertEqual(
            (view.state, view.status, view.code, view.cold_history, view.result_available),
            ("terminal", "ok", "OK", True, False),
        )
        service = LocalCoreService(
            str(self.tmp / "s1"),
            runtime,
            manager,
            CoreHostBinding("reconcile-scope", AUTH),
            route_cache_limit=16,
        )
        self.services.append(service)
        service.start()
        core = SyntheticCore(service.socket_path)
        self.cores.append(core)
        core_view = core.query_task("reconcile-op", "call-1")
        self.assertTrue(core_view.get("ok"))
        result = core_view["result"]
        self.assertEqual(
            (
                result["state"],
                result["status"],
                result["code"],
                result["evidence"],
                result["receipt"],
                result["result_available"],
            ),
            (
                "terminal",
                "ok",
                "OK",
                "persistent",
                None,
                False,
            ),
        )
        self.assertEqual(calls, [])

    def test_conservative_classification_and_preservation(self) -> None:
        host, cold = self._pair()
        fp = _fingerprint()
        ids = [
            "s00-missing-both",
            "s01-host-missing",
            "s02-history-missing",
            "s03-ownership-mismatch",
            "s04-tool-mismatch",
            "s05-fp-mismatch",
            "s06-both-unresolved",
            "s07-host-claimed-history-determined",
            "s08-explicit-unknown",
            "s09-history-conflict",
            "s10-history-storage-error",
            "s11-outcome-conflict",
            "s12-legacy-host",
        ]
        # host missing / cold terminal
        cold.insert(
            _cold_record("s01-host-missing", fingerprint=fp)
        )
        # history missing / host terminal
        self._claim_host(host, "s02-history-missing", fingerprint=fp)
        # ownership mismatch (managed host, unmanaged cold claimed)
        self._claim_host(
            host,
            "s03-ownership-mismatch",
            fingerprint=fp,
            ownership="managed",
        )
        self._claim_cold(
            cold, "s03-ownership-mismatch", fingerprint=fp
        )
        # tool mismatch both terminal/claimed identity
        self._claim_host(
            host,
            "s04-tool-mismatch",
            tool_id=TOOL_ID,
            fingerprint=fp,
        )
        self._claim_cold(
            cold,
            "s04-tool-mismatch",
            tool_id=TOOL_ID_OTHER,
            fingerprint=fp,
        )
        # fingerprint mismatch
        self._claim_host(
            host, "s05-fp-mismatch", fingerprint=fp
        )
        self._claim_cold(
            cold,
            "s05-fp-mismatch",
            fingerprint=_fingerprint(99),
        )
        # both unresolved
        self._claim_host(
            host,
            "s06-both-unresolved",
            fingerprint=fp,
            terminal=False,
        )
        self._claim_cold(
            cold, "s06-both-unresolved", fingerprint=fp
        )
        # host claimed, history terminal
        self._claim_host(
            host,
            "s07-host-claimed-history-determined",
            fingerprint=fp,
            terminal=False,
        )
        cold.insert(
            _cold_record(
                "s07-host-claimed-history-determined",
                fingerprint=fp,
            )
        )
        # explicit unknown preserved
        self._claim_host(host, "s08-explicit-unknown", fingerprint=fp)
        cold.insert(
            _cold_record(
                "s08-explicit-unknown",
                fingerprint=fp,
                receipt_status="unknown",
                receipt_code="OUTCOME_UNKNOWN",
                receipt_message=_UNKNOWN_MESSAGE,
            )
        )
        # conflict/storage_error preserved
        self._claim_host(host, "s09-history-conflict", fingerprint=fp)
        cold.insert(
            _cold_record(
                "s09-history-conflict",
                fingerprint=fp,
                receipt_status="conflict",
                receipt_code="REQUEST_CONFLICT",
                receipt_message=_CONFLICT_MESSAGE,
            )
        )
        self._claim_host(
            host, "s10-history-storage-error", fingerprint=fp
        )
        cold.insert(
            _cold_record(
                "s10-history-storage-error",
                fingerprint=fp,
                receipt_status="storage_error",
                receipt_code="STORAGE_UNAVAILABLE",
                receipt_message=_STORAGE_MESSAGES[
                    "STORAGE_UNAVAILABLE"
                ],
            )
        )
        # terminal outcome conflict
        self._claim_host(host, "s11-outcome-conflict", fingerprint=fp)
        cold.insert(
            _cold_record(
                "s11-outcome-conflict",
                fingerprint=fp,
                receipt_status="terminal_summary",
                receipt_code="TOOL_FAILED",
            )
        )
        # legacy host ownership NULL
        self._claim_host(host, "s12-legacy-host", fingerprint=fp)
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE tool_requests SET ownership = NULL "
                "WHERE request_id = 's12-legacy-host'"
            )
            raw.commit()
        finally:
            raw.close()
        self._claim_cold(cold, "s12-legacy-host", fingerprint=fp)

        # Mixed results: only no row is repairable; preview and apply must
        # preserve every existing row and redact managed ids/tool/fp.
        host_before = _raw_rows(host.path, "tool_requests")
        cold_before = _raw_rows(cold.path, "cold_history")
        preview = reconcile_dual_stores(
            host, cold, request_ids=ids
        )
        self.assertEqual(preview["status"], "ok")
        self.assertEqual(preview["scan"]["scanned"], len(ids))
        self.assertEqual(preview["counts"]["repairable"], 0)
        self.assertEqual(preview["counts"]["repaired"], 0)
        skipped = preview["counts"]["skipped"]
        for reason in (
            "missing_both",
            "host_missing:unmanaged",
            "history_missing:unmanaged",
            "ownership_mismatch",
            "tool_mismatch",
            "fingerprint_mismatch",
            "both_unresolved",
            "host_claimed_history_determined",
            "explicit_unknown_preserved",
            "history_conflict_preserved",
            "history_storage_error_preserved",
            "terminal_outcome_conflict",
            "legacy_host_entry",
        ):
            self.assertGreaterEqual(
                skipped.get(reason, 0),
                1,
                msg=f"missing reason {reason}: {skipped}",
            )
        rendered = json.dumps(preview, sort_keys=True)
        for forbidden in (
            TOOL_ID,
            fp,
            "s03-ownership-mismatch",
            "s12-legacy-host",
        ):
            self.assertNotIn(forbidden, rendered)
        apply_result = reconcile_dual_stores(
            host, cold, apply=True, request_ids=ids
        )
        self.assertEqual(apply_result["status"], "ok")
        self.assertEqual(apply_result["counts"]["repaired"], 0)
        self.assertEqual(
            _raw_rows(host.path, "tool_requests"), host_before
        )
        self.assertEqual(
            _raw_rows(cold.path, "cold_history"), cold_before
        )
        self.assertEqual(cold.lookup_reliable_status("s03-ownership-mismatch"), "claimed")
        self.assertEqual(cold.lookup_reliable_status("s12-legacy-host"), "claimed")
        self.assertEqual(cold.lookup_record("s08-explicit-unknown").receipt_status, "unknown")
        self.assertEqual(cold.lookup_record("s09-history-conflict").receipt_status, "conflict")

    def test_managed_privacy_preservation_and_legacy_schema(self) -> None:
        host, cold = self._pair()
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls=calls)
        manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            max_tracked_tasks=8,
            history_store=cold,
            history_keep_terminal=0,
        )
        self.managers.append(manager)
        grant = manager.issue_task_authorization(
            AUTH, name="reconcile-managed-grant"
        )
        rid = "managed-secret-request-id-9f31"
        fp = _fingerprint()
        manager_binding = manager._manager_binding
        grant_binding = manager._manager_grant_binding(grant.grant_id)
        self._claim_host(
            host,
            rid,
            fingerprint=fp,
            ownership="managed",
        )
        self._claim_cold(
            cold,
            rid,
            fingerprint=fp,
            ownership="managed",
            source="manager",
            permissions=frozenset({PERMISSION}),
            manager_binding=manager_binding,
            grant_binding=grant_binding,
            release=True,
        )
        before = cold.lookup_record(rid)
        assert before is not None
        preview = reconcile_dual_stores(
            host, cold, request_ids=[rid]
        )
        self.assertEqual(preview["counts"]["repairable"], 1)
        rendered = json.dumps(preview, sort_keys=True)
        for secret in (
            rid,
            TOOL_ID,
            fp,
            manager_binding.hex(),
            grant_binding.hex(),
            PERMISSION,
            grant.grant_id,
        ):
            self.assertNotIn(secret, rendered)
        self.assertIsNone(preview["entries"][0]["request_id"])
        applied = reconcile_dual_stores(
            host, cold, apply=True, request_ids=[rid]
        )
        self.assertEqual(applied["counts"]["repaired"], 1)
        rendered_after = json.dumps(applied, sort_keys=True)
        for secret in (
            rid,
            TOOL_ID,
            fp,
            manager_binding.hex(),
            grant_binding.hex(),
            PERMISSION,
            grant.grant_id,
        ):
            self.assertNotIn(secret, rendered_after)
        after = cold.lookup_record(rid)
        assert after is not None
        self.assertEqual(
            (
                after.receipt_status,
                after.receipt_code,
                after.ownership,
                after.source,
                after.tool_id,
                after.fingerprint,
                after.required_permissions,
                after.manager_binding,
                after.grant_binding,
            ),
            (
                "terminal_summary",
                "OK",
                "managed",
                "manager",
                TOOL_ID,
                fp,
                before.required_permissions,
                before.manager_binding,
                before.grant_binding,
            ),
        )
        other_manager = AsyncTaskManager(
            runtime,
            max_concurrency=1,
            max_queue_size=2,
            shutdown_timeout_s=0.5,
            max_terminal_history=4,
            max_tracked_tasks=8,
            history_store=cold,
            history_keep_terminal=0,
        )
        self.managers.append(other_manager)
        self.assertIsNone(other_manager.task_tool_id(rid))
        denied = manager.query_task(rid, TOOL_ID, AUTH)
        self.assertEqual(denied.code, "PERMISSION_DENIED")
        own = manager.query_task(rid, TOOL_ID, grant)
        self.assertEqual(
            (own.state, own.code, own.cold_history, own.result_available),
            ("terminal", "OK", True, False),
        )
        self.assertEqual(calls, [])
        runtime_query = runtime.query_receipt(rid, TOOL_ID, AUTH)
        self.assertNotEqual(runtime_query.state, "terminal")

        # Tampered managed permission snapshot is untrusted and never
        # repaired.
        raw = sqlite3.connect(cold.path)
        try:
            raw.execute(
                "UPDATE cold_history SET required_permissions = ? "
                "WHERE request_id = ?",
                ("not-a-json-list", rid),
            )
            raw.commit()
        finally:
            raw.close()
        blocked = reconcile_dual_stores(
            host, cold, apply=True, request_ids=[rid]
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(blocked["counts"]["repaired"], 0)

        # Old v1 host/history semantics are reported, never migrated or
        # overwritten by reconciliation.
        legacy_path = self.tmp / "legacy-v1-host.sqlite3"
        raw = sqlite3.connect(str(legacy_path))
        try:
            raw.execute(_TABLE_DDL_V1)
            raw.execute("PRAGMA user_version = 1")
            raw.execute(
                "INSERT INTO tool_requests "
                "(request_id, tool_id, fingerprint, phase, outcome_code) "
                "VALUES ('v1-host-row', ?, ?, 'terminal', 'OK')",
                (TOOL_ID, _fingerprint()),
            )
            raw.commit()
        finally:
            raw.close()
        legacy_host = SqliteStore(str(legacy_path))
        self.stores.append(legacy_host)
        legacy_cold_path = self.tmp / "legacy-v1-history.sqlite3"
        legacy_cold = SqliteHistoryStore(
            str(legacy_cold_path),
            page_size=1024,
            max_pages=64,
            reliable_history=False,
        )
        self.stores.append(legacy_cold)
        legacy_cold.insert(
            _cold_record(
                "v1-cold-row",
                fingerprint=_fingerprint(),
            )
        )
        binding_legacy = pair_runtime_domains(
            legacy_host, legacy_cold, allow_legacy=True
        )
        assert binding_legacy["status"] == "ok", binding_legacy
        v2_host = SqliteStore(
            str(self.tmp / "v2-host-for-v1-cold.sqlite3"),
            page_size=1024,
            max_pages=64,
        )
        self.stores.append(v2_host)
        self._claim_host(v2_host, "v1-cold-row", fingerprint=_fingerprint())
        legacy_cold2 = SqliteHistoryStore(
            str(self.tmp / "legacy-v1-history-2.sqlite3"),
            page_size=1024,
            max_pages=64,
            reliable_history=False,
        )
        self.stores.append(legacy_cold2)
        legacy_cold2.insert(
            _cold_record(
                "v1-cold-row",
                fingerprint=_fingerprint(),
            )
        )
        binding_legacy2 = pair_runtime_domains(
            v2_host, legacy_cold2, allow_legacy=True
        )
        assert binding_legacy2["status"] == "ok", binding_legacy2
        # mismatching fingerprints still classify as legacy history schema
        # before identity checks.
        preview_legacy = reconcile_dual_stores(
            legacy_host,
            legacy_cold,
            request_ids=["v1-host-row", "v1-cold-row"],
        )
        reasons = preview_legacy["counts"]["skipped"]
        self.assertGreaterEqual(
            reasons.get("legacy_host_entry", 0), 1
        )
        preview_cold_legacy = reconcile_dual_stores(
            v2_host,
            legacy_cold2,
            request_ids=["v1-cold-row"],
        )
        self.assertEqual(
            preview_cold_legacy["entries"][0]["category"],
            "legacy_history_schema",
        )
        self.assertEqual(
            legacy_cold.schema_version, 1
        )
        applied_legacy = reconcile_dual_stores(
            legacy_host,
            legacy_cold,
            apply=True,
            request_ids=["v1-host-row", "v1-cold-row"],
        )
        self.assertEqual(applied_legacy["counts"]["repaired"], 0)
        self.assertEqual(legacy_cold.lookup_record("v1-cold-row").receipt_status, "terminal_summary")

    def test_legacy_claim_message_and_full_quota_in_place_repair(self) -> None:
        host, cold = self._pair()
        rid = "legacy-claim-row"
        fp = _fingerprint()
        self._claim_host(host, rid, fingerprint=fp)
        self._claim_cold(cold, rid, fingerprint=fp, release=True)
        raw_conn = sqlite3.connect(cold.path)
        try:
            raw_conn.execute(
                "UPDATE cold_history SET receipt_message = ? "
                "WHERE request_id = ?",
                (_LEGACY_CLAIM_MESSAGE, rid),
            )
            raw_conn.commit()
            row_before = raw_conn.execute(
                "SELECT " + ", ".join(
                    [
                        "request_id", "tool_id", "fingerprint",
                        "ownership", "manager_binding", "grant_binding",
                        "required_permissions", "receipt_status",
                        "receipt_code", "receipt_message", "reclaimed",
                        "cancel_requested", "completed_seq", "source",
                        "claim_token_hash", "terminal_padding",
                    ]
                ) + " FROM cold_history WHERE request_id = ?",
                (rid,),
            ).fetchone()
        finally:
            raw_conn.close()
        payload_before = _sqlite_record_payload_size(tuple(row_before))
        applied = reconcile_dual_stores(
            host, cold, apply=True, request_ids=[rid]
        )
        self.assertEqual(applied["counts"]["repaired"], 1)
        raw_conn = sqlite3.connect(cold.path)
        try:
            row_after = raw_conn.execute(
                "SELECT " + ", ".join(
                    [
                        "request_id", "tool_id", "fingerprint",
                        "ownership", "manager_binding", "grant_binding",
                        "required_permissions", "receipt_status",
                        "receipt_code", "receipt_message", "reclaimed",
                        "cancel_requested", "completed_seq", "source",
                        "claim_token_hash", "terminal_padding",
                    ]
                ) + " FROM cold_history WHERE request_id = ?",
                (rid,),
            ).fetchone()
        finally:
            raw_conn.close()
        payload_after = _sqlite_record_payload_size(tuple(row_after))
        self.assertEqual(payload_after, payload_before)
        self.assertIsNotNone(row_after[15])
        self.assertEqual(
            cold.lookup_record(rid).receipt_status,
            "terminal_summary",
        )
        # Old v2 terminal rows with large zero padding remain readable and
        # valid.
        old_terminal = ColdHistoryRecord(
            request_id="old-v2-padding",
            tool_id=TOOL_ID,
            fingerprint=fp,
            ownership="unmanaged",
            manager_binding=None,
            grant_binding=None,
            required_permissions=None,
            receipt_status="terminal_summary",
            receipt_code="OK",
            receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
            reclaimed=True,
            cancel_requested=False,
            completed_seq=None,
            source="runtime",
        )
        cold.insert(old_terminal)
        raw_conn = sqlite3.connect(cold.path)
        try:
            raw_conn.execute(
                "UPDATE cold_history SET terminal_padding = ? "
                "WHERE request_id = 'old-v2-padding'",
                (b"\x00" * 240,),
            )
            raw_conn.commit()
        finally:
            raw_conn.close()
        self.assertEqual(
            cold.lookup_record("old-v2-padding").receipt_status,
            "terminal_summary",
        )
        self.assertEqual(
            cold.maintenance(vacuum=False)["status"], "ok"
        )

        # Tight quota: repair one claimed row in place at full capacity
        # without adding a page or touching the other claimed rows.
        q_host = SqliteStore(
            str(self.tmp / "quota-host.sqlite3"),
            page_size=1024,
            max_pages=128,
        )
        q_cold = SqliteHistoryStore(
            str(self.tmp / "quota-cold.sqlite3"),
            page_size=1024,
            max_pages=10,
            insert_headroom_pages=1,
            journal_reserve_pages=2,
            reliable_history=True,
        )
        self.stores.extend((q_host, q_cold))
        q_bind = pair_runtime_domains(q_host, q_cold)
        assert q_bind["status"] == "ok", q_bind
        tokens: dict[str, bytes] = {}
        target = "quota-target"
        tokens[target] = self._claim_cold(
            q_cold,
            target,
            fingerprint=_fingerprint(1),
            release=False,
        )
        for index in range(80):
            rid_q = f"quota-{index:03d}"
            try:
                token = self._claim_cold(
                    q_cold,
                    rid_q,
                    fingerprint=_fingerprint(index + 2),
                    release=False,
                )
            except StoreCapacityError:
                break
            tokens[rid_q] = token
        self.assertGreater(len(tokens), 1)
        for rid_q, token in tokens.items():
            q_cold.release_claim_guard(rid_q, token)
        self._claim_host(
            q_host,
            target,
            fingerprint=_fingerprint(1),
            outcome="CANCELLED",
        )
        before_stats = q_cold.stats()
        self.assertFalse(before_stats["can_accept_new"])
        quota_repair = reconcile_dual_stores(
            q_host, q_cold, apply=True, request_ids=[target]
        )
        self.assertEqual(quota_repair["status"], "ok")
        self.assertEqual(quota_repair["counts"]["repaired"], 1)
        after_stats = q_cold.stats()
        self.assertEqual(
            after_stats["page_count"],
            before_stats["page_count"],
        )
        self.assertLessEqual(after_stats["page_count"], 10)
        self.assertEqual(
            after_stats["claim_rows"],
            before_stats["claim_rows"] - 1,
        )
        restored = q_cold.lookup_record(target)
        assert restored is not None
        self.assertEqual(
            (
                restored.receipt_status,
                restored.receipt_code,
                restored.cancel_requested,
            ),
            ("terminal_summary", "CANCELLED", True),
        )
        other = q_cold.lookup_record("quota-000")
        assert other is not None
        self.assertEqual(other.receipt_status, "unknown")

    def test_busy_concurrency_bounded_scan_and_bad_pairing(self) -> None:
        # Host busy: no repair and explicit busy report; release then repair.
        host, cold = self._repairable_pair(
            "busy-host", "busy-host-row"
        )
        host_busy = SqliteStore(
            host.path,
            page_size=1024,
            max_pages=128,
            busy_timeout_s=0.05,
        )
        cold_busy = SqliteHistoryStore(
            cold.path,
            page_size=1024,
            max_pages=128,
            reliable_history=True,
            busy_timeout_s=0.05,
        )
        self.stores.extend((host_busy, cold_busy))
        external = sqlite3.connect(host.path)
        try:
            external.execute("BEGIN IMMEDIATE")
            result = reconcile_dual_stores(
                host_busy,
                cold_busy,
                apply=True,
                request_ids=["busy-host-row"],
            )
            self.assertEqual(result["status"], "busy")
            self.assertEqual(result["counts"]["repaired"], 0)
            self.assertTrue(result.get("busy"))
            self.assertEqual(
                cold_busy.lookup_reliable_status("busy-host-row"),
                "claimed",
            )
        finally:
            external.execute("ROLLBACK")
            external.close()
        repaired = reconcile_dual_stores(
            host_busy,
            cold_busy,
            apply=True,
            request_ids=["busy-host-row"],
        )
        self.assertEqual(repaired["counts"]["repaired"], 1)

        # History busy: same fail-closed/busy behavior; release then repair.
        host2, cold2 = self._repairable_pair(
            "busy-cold", "busy-cold-row"
        )
        host2_busy = SqliteStore(
            host2.path,
            page_size=1024,
            max_pages=128,
            busy_timeout_s=0.05,
        )
        cold2_busy = SqliteHistoryStore(
            cold2.path,
            page_size=1024,
            max_pages=128,
            reliable_history=True,
            busy_timeout_s=0.05,
        )
        self.stores.extend((host2_busy, cold2_busy))
        external = sqlite3.connect(cold2.path)
        try:
            external.execute("BEGIN IMMEDIATE")
            result = reconcile_dual_stores(
                host2_busy,
                cold2_busy,
                apply=True,
                request_ids=["busy-cold-row"],
            )
            self.assertEqual(result["status"], "busy")
            self.assertEqual(result["counts"]["repaired"], 0)
            self.assertEqual(
                cold2_busy.lookup_reliable_status("busy-cold-row"),
                "claimed",
            )
        finally:
            external.execute("ROLLBACK")
            external.close()
        repaired = reconcile_dual_stores(
            host2_busy,
            cold2_busy,
            apply=True,
            request_ids=["busy-cold-row"],
        )
        self.assertEqual(repaired["counts"]["repaired"], 1)

        # Concurrent appliers on the same evidence: exactly one repair.
        host3, cold3 = self._repairable_pair(
            "concurrent", "concurrent-row"
        )
        barrier = threading.Barrier(2)
        results: list[dict[str, Any]] = []
        errors: list[BaseException] = []

        def apply_worker(index: int) -> None:
            try:
                worker_host = SqliteStore(
                    host3.path,
                    page_size=1024,
                    max_pages=128,
                    busy_timeout_s=4.0,
                )
                worker_cold = SqliteHistoryStore(
                    cold3.path,
                    page_size=1024,
                    max_pages=128,
                    reliable_history=True,
                    busy_timeout_s=4.0,
                )
                self.stores.extend((worker_host, worker_cold))
                barrier.wait(timeout=3.0)
                results.append(
                    reconcile_dual_stores(
                        worker_host,
                        worker_cold,
                        apply=True,
                        request_ids=["concurrent-row"],
                    )
                )
            except BaseException as exc:
                errors.append(exc)

        threads = [
            threading.Thread(target=apply_worker, args=(i,))
            for i in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10.0)
        self.assertFalse(errors)
        self.assertEqual(len(results), 2)
        self.assertEqual(
            sum(r["counts"]["repaired"] for r in results), 1
        )
        self.assertEqual(
            cold3.lookup_reliable_status("concurrent-row"),
            "terminal_summary",
        )
        final = reconcile_dual_stores(
            host3, cold3, apply=True, request_ids=["concurrent-row"]
        )
        self.assertEqual(final["counts"]["consistent"], 1)
        self.assertEqual(final["counts"]["repaired"], 0)

        # Bounded scan/cursor/limit and distinct-pair validation; preview
        # does not create a missing lock file.
        scan_host, scan_cold = self._pair(
            "bounded-cold", cold_pages=192
        )
        fp = _fingerprint()
        scan_ids = [f"scan-row-{i:02d}" for i in range(5)]
        for rid in scan_ids:
            self._claim_host(
                scan_host, rid, fingerprint=fp
            )
            self._claim_cold(
                scan_cold, rid, fingerprint=fp
            )
        lock_path = scan_cold.path + ".reliable.lock"
        if os.path.exists(lock_path):
            os.unlink(lock_path)
        first = reconcile_dual_stores(
            scan_host, scan_cold, limit=2
        )
        self.assertEqual(first["scan"]["scanned"], 2)
        self.assertEqual(len(first["entries"]), 2)
        self.assertTrue(first["scan"]["truncated"])
        self.assertFalse(os.path.exists(lock_path))
        cursor = first["entries"][-1]["request_id"]
        second = reconcile_dual_stores(
            scan_host, scan_cold, limit=2, after=cursor
        )
        self.assertEqual(second["scan"]["scanned"], 2)
        self.assertTrue(second["scan"]["truncated"])
        cursor = second["entries"][-1]["request_id"]
        third = reconcile_dual_stores(
            scan_host, scan_cold, limit=2, after=cursor
        )
        self.assertEqual(third["scan"]["scanned"], 1)
        self.assertFalse(third["scan"]["truncated"])
        self.assertEqual(
            first["counts"]["repairable"]
            + second["counts"]["repairable"]
            + third["counts"]["repairable"],
            5,
        )
        with self.assertRaises(ValueError):
            reconcile_dual_stores(
                scan_host,
                scan_cold,
                request_ids=scan_ids,
                limit=2,
            )
        with self.assertRaises(ValueError):
            reconcile_dual_stores(
                scan_host, scan_cold, limit=0
            )
        with self.assertRaises(TypeError):
            reconcile_dual_stores(
                scan_host,
                scan_host,  # type: ignore[arg-type]
            )
        # Same file (and symlink alias) rejected as a pair.
        same_host = SqliteStore(scan_cold.path)
        self.stores.append(same_host)
        with self.assertRaises(ValueError):
            reconcile_dual_stores(same_host, scan_cold)
        alias_path = str(self.tmp / "cold-alias.sqlite3")
        os.symlink(scan_cold.path, alias_path)
        alias_host = SqliteStore(alias_path)
        self.stores.append(alias_host)
        with self.assertRaises(ValueError):
            reconcile_dual_stores(alias_host, scan_cold)

    def test_corrupt_store_blocked_and_active_guard_refused(self) -> None:
        host, cold = self._repairable_pair(
            "active", "active-row"
        )
        # Hold an active claim guard in another handle/process style using
        # a second claimed row whose token is not released.
        active_host, active_cold = self._pair("active2")
        fp = _fingerprint()
        active_rid = "active-row-2"
        self._claim_host(active_host, active_rid, fingerprint=fp)
        token = self._claim_cold(
            active_cold,
            active_rid,
            fingerprint=fp,
            release=False,
        )
        preview = reconcile_dual_stores(
            active_host,
            active_cold,
            request_ids=[active_rid],
        )
        self.assertEqual(
            preview["entries"][0]["category"],
            "active_execution",
        )
        self.assertEqual(preview["counts"]["repairable"], 0)
        applied = reconcile_dual_stores(
            active_host,
            active_cold,
            apply=True,
            request_ids=[active_rid],
        )
        self.assertEqual(applied["counts"]["repaired"], 0)
        self.assertEqual(
            active_cold.lookup_reliable_status(active_rid),
            "claimed",
        )
        active_cold.release_claim_guard(active_rid, token)
        repaired = reconcile_dual_stores(
            active_host,
            active_cold,
            apply=True,
            request_ids=[active_rid],
        )
        self.assertEqual(repaired["counts"]["repaired"], 1)

        # Corrupt cold row: preview/apply blocked, no changes, runtime
        # fails closed without executing handler.
        raw = sqlite3.connect(cold.path)
        try:
            raw.execute(
                "UPDATE cold_history SET receipt_code = 'WRONG' "
                "WHERE request_id = 'active-row'"
            )
            raw.commit()
        finally:
            raw.close()
        before = _raw_rows(cold.path, "cold_history")
        blocked = reconcile_dual_stores(
            host, cold, apply=True, request_ids=["active-row"]
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(blocked["counts"]["repaired"], 0)
        self.assertEqual(
            _raw_rows(cold.path, "cold_history"), before
        )
        calls: list[int] = []
        runtime = self._runtime(host, cold, calls=calls)
        receipt = runtime.invoke(
            ToolRequest(
                "active-row", TOOL_ID, {"value": 1}
            ),
            AUTH,
        )
        self.assertEqual(
            (receipt.status, receipt.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        query = runtime.query_receipt(
            "active-row", TOOL_ID, AUTH
        )
        self.assertEqual(
            (query.state, query.code),
            ("storage_error", "STORE_UNTRUSTED"),
        )
        self.assertEqual(calls, [])
        # Core/IPC exposes no repair surface.
        self.assertFalse(
            hasattr(runtime, "reconcile_dual_stores")
        )
        self.assertFalse(
            hasattr(runtime, "reconcile_host_terminal_claim")
        )
        self.assertFalse(
            hasattr(cold, "reconcile_dual_stores")
        )

    def test_reconcile_acceptance_perf_and_operational_clis(
        self,
    ) -> None:
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        acceptance_output = self.tmp / "reconcile-acceptance.json"
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT_DIR / "reconcile_acceptance.py"),
                "--output",
                str(acceptance_output),
                "--child-timeout",
                "10",
            ],
            cwd=str(ROOT_DIR),
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            f"stdout={completed.stdout}\nstderr={completed.stderr}",
        )
        acceptance = json.loads(
            acceptance_output.read_text(encoding="utf-8")
        )
        self.assertEqual(acceptance["status"], "passed")
        self.assertEqual(
            acceptance["judgment"]["failed_checks"], []
        )
        self.assertEqual(
            acceptance["checks_passed"],
            acceptance["checks_total"],
        )
        self.assertGreaterEqual(
            acceptance["checks_passed"], 30
        )
        self.assertGreaterEqual(
            acceptance["actual_child_processes"], 6
        )
        self.assertTrue(
            acceptance["cleanup"]["temp_dir_removed"]
        )
        self.assertEqual(
            acceptance["cleanup"]["lingering_children"], []
        )
        self.assertEqual(acceptance["cleanup"]["errors"], [])
        self.assertNotIn(
            str(self.tmp), acceptance_output.read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            set(acceptance["phases"]),
            {
                "crash_window_preview_apply_restart",
                "cold_only_no_guess",
                "active_busy_concurrent",
                "repair_crash_recovery",
                "legacy_v1_v2_and_quota",
                "conflicts_managed_and_bounded",
            },
        )
        crash_phase = acceptance["phases"][
            "crash_window_preview_apply_restart"
        ]
        crash_children = [
            child
            for child in acceptance["children"]
            if child.get("name") == "crash-window"
        ]
        inspect_children = [
            child
            for child in acceptance["children"]
            if child.get("name") == "inspect-after-repair"
        ]
        self.assertEqual(len(crash_children), 1)
        self.assertEqual(crash_children[0]["exit_code"], 77)
        self.assertEqual(crash_phase["crash_exit_code"], 77)
        self.assertEqual(
            crash_phase["crash_exit_code"],
            crash_children[0]["exit_code"],
        )
        self.assertEqual(len(inspect_children), 1)
        self.assertEqual(inspect_children[0]["exit_code"], 0)

        perf_output = self.tmp / "reliable-perf.json"
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT_DIR / "reliable_history_perf.py"),
                "--output",
                str(perf_output),
                "--claims",
                "80",
                "--lookups",
                "120",
                "--stats-calls",
                "3",
                "--invoke-count",
                "20",
                "--v1-rows",
                "50",
            ],
            cwd=str(ROOT_DIR),
            env=env,
            text=True,
            capture_output=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(
            completed.returncode,
            0,
            f"stdout={completed.stdout}\nstderr={completed.stderr}",
        )
        perf = json.loads(
            perf_output.read_text(encoding="utf-8")
        )
        self.assertEqual(perf["status"], "passed")
        self.assertTrue(perf["cleanup"]["temp_dir_removed"])
        self.assertEqual(perf["cleanup"]["errors"], [])
        store_result = perf["results"]["reliable_v2_store"]
        runtime_result = perf["results"]["reliable_v2_runtime"]
        self.assertEqual(store_result["row_count"], 80)
        self.assertEqual(store_result["claim_rows"], 0)
        self.assertGreater(store_result["claim_per_s"], 0)
        self.assertGreater(store_result["lookup_per_s"], 0)
        self.assertEqual(runtime_result["handler_calls"], 20)
        self.assertGreater(
            perf["results"]["legacy_v1_store"]["insert_per_s"],
            0,
        )
        self.assertNotIn(
            str(self.tmp), perf_output.read_text(
                encoding="utf-8"
            )
        )

        host, cold = self._repairable_pair(
            "cli-operational", "cli-operational-row"
        )
        script = str(ROOT_DIR / "reconcile_acceptance.py")
        preview_cmd = [
            sys.executable,
            "-B",
            script,
            "--store",
            host.path,
            "--history",
            cold.path,
        ]
        preview = subprocess.run(
            preview_cmd,
            cwd=str(ROOT_DIR),
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            preview.returncode,
            0,
            f"stdout={preview.stdout}\nstderr={preview.stderr}",
        )
        preview_data = json.loads(preview.stdout)
        self.assertEqual(
            preview_data["counts"]["repairable"], 1
        )
        self.assertNotIn(TOOL_ID, preview.stdout)
        self.assertNotIn(host.path, preview.stdout)
        applied = subprocess.run(
            [*preview_cmd, "--apply", "--request-id", "cli-operational-row"],
            cwd=str(ROOT_DIR),
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(
            applied.returncode,
            0,
            f"stdout={applied.stdout}\nstderr={applied.stderr}",
        )
        applied_data = json.loads(applied.stdout)
        self.assertEqual(
            applied_data["counts"]["repaired"], 1
        )
        self.assertNotIn(TOOL_ID, applied.stdout)
        self.assertNotIn(host.path, applied.stdout)
        self.assertEqual(
            cold.lookup_reliable_status(
                "cli-operational-row"
            ),
            "terminal_summary",
        )


    @staticmethod
    def _fd_count() -> int | None:
        for probe in ("/dev/fd", "/proc/self/fd"):
            try:
                return len(os.listdir(probe))
            except OSError:
                continue
        return None

    def _cli_maintenance(
        self,
        host: SqliteStore,
        cold: SqliteHistoryStore,
        *,
        extra: list[str] | None = None,
        timeout: int = 30,
    ) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        cmd = [
            sys.executable,
            "-B",
            "-W",
            "error::ResourceWarning",
            str(ROOT_DIR / "reconcile_acceptance.py"),
            "--store",
            host.path,
            "--history",
            cold.path,
            *(extra or []),
        ]
        return subprocess.run(
            cmd,
            cwd=str(ROOT_DIR),
            env=env,
            text=True,
            capture_output=True,
            timeout=timeout,
            check=False,
        )

    def test_read_only_open_close_fd_and_no_side_effect_preview(self) -> None:
        # Deterministic close must return FDs to baseline while leaving an
        # active claim guard open until finish/release.
        fd_probe = self._fd_count()
        if fd_probe is not None:
            import gc

            gc.collect()
            baseline = self._fd_count()
            store = SqliteHistoryStore(
                str(self.tmp / "fd-close-cold.sqlite3"),
                page_size=1024,
                max_pages=64,
                reliable_history=True,
            )
            try:
                result = store.claim_reliable(
                    request_id="fd-close-row",
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(1),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
                self.assertEqual(result.kind, "claimed")
                assert result.claim_token is not None
                store.close()
                after_close = self._fd_count()
                self.assertIsNotNone(after_close)
                self.assertGreater(after_close, baseline)
                self.assertEqual(
                    store.seal_unknown_claims(["fd-close-row"]), 0
                )
                self.assertEqual(
                    store.finish_claim(
                        "fd-close-row",
                        result.claim_token,
                        outcome_code="OK",
                    ),
                    "updated",
                )
                store.close()
                self.assertEqual(self._fd_count(), baseline)
            finally:
                store.close()

        # open_existing(read-only) is strictly mode=ro/query_only: reads work,
        # every mutation fails without creating lock/sidecar files or
        # switching journal_mode.
        ro_dir = self.tmp / "ro-src"
        ro_dir.mkdir(mode=0o700)
        ro_path = str(ro_dir / "cold.sqlite3")
        seed = SqliteHistoryStore(
            ro_path,
            page_size=1024,
            max_pages=32,
            reliable_history=True,
        )
        try:
            self.assertEqual(
                seed.insert(_cold_record("ro-seed")), "inserted"
            )
            seed.close()
        finally:
            seed.close()
        raw = sqlite3.connect(ro_path)
        try:
            mode = raw.execute(
                "PRAGMA journal_mode = WAL"
            ).fetchone()[0]
            raw.commit()
        finally:
            raw.close()
        self.assertEqual(mode.lower(), "wal")
        ro_digest = _file_digest(ro_path)
        ro_entries = sorted(os.listdir(ro_dir))
        ro = SqliteHistoryStore.open_existing(
            ro_path, writable=False
        )
        try:
            self.assertEqual(
                ro.lookup_reliable_status("ro-seed"), "terminal_summary"
            )
            self.assertEqual(ro.stats()["row_count"], 1)
            conn = ro._connect(read_only=True)
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute(
                    "UPDATE cold_history SET receipt_code = 'X'"
                )
            with self.assertRaises(StoreError):
                ro._connect()
            with self.assertRaises(StoreError):
                ro.insert(_cold_record("ro-write"))
            with self.assertRaises(StoreError):
                ro.claim_reliable(
                    request_id="ro-write",
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(1),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
            with self.assertRaises(StoreError):
                ro.set_limits(max_pages=64)
            with self.assertRaises(StoreError):
                ro.maintenance()
        finally:
            ro.close()
        self.assertEqual(_file_digest(ro_path), ro_digest)
        self.assertEqual(sorted(os.listdir(ro_dir)), ro_entries)
        raw = sqlite3.connect(ro_path)
        try:
            self.assertEqual(
                raw.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                "wal",
            )
        finally:
            raw.close()
        # Missing/zero/unsupported existing files are conservative errors and
        # are never created or modified by open_existing.
        missing = str(ro_dir / "missing.sqlite3")
        with self.assertRaises(StoreError):
            SqliteHistoryStore.open_existing(missing)
        self.assertFalse(os.path.exists(missing))
        zero = ro_dir / "zero.sqlite3"
        zero.write_bytes(b"")
        zero_digest = _file_digest(zero)
        with self.assertRaises(StoreError):
            SqliteHistoryStore.open_existing(str(zero))
        self.assertEqual(_file_digest(zero), zero_digest)
        unsupported = ro_dir / "unsupported.sqlite3"
        raw = sqlite3.connect(str(unsupported))
        try:
            raw.execute("CREATE TABLE unrelated (x INTEGER)")
            raw.commit()
        finally:
            raw.close()
        unsupported_digest = _file_digest(unsupported)
        with self.assertRaises(StoreError):
            SqliteHistoryStore.open_existing(str(unsupported))
        self.assertEqual(_file_digest(unsupported), unsupported_digest)

        # CLI preview of a valid pair with non-DELETE journal_mode performs no
        # initialization/migration/journal change and creates no output alias.
        host, cold = self._repairable_pair(
            "ro-preview", "ro-preview-row"
        )
        cold.close()
        raw = sqlite3.connect(cold.path)
        try:
            raw.execute("PRAGMA journal_mode = WAL")
            raw.commit()
        finally:
            raw.close()
        host_digest = _file_digest(host.path)
        cold_digest = _file_digest(cold.path)
        pv_dir = self.tmp / "ro-preview-input"
        pv_dir.mkdir(mode=0o700)
        for src in (host.path, cold.path, cold.path + ".reliable.lock"):
            if os.path.exists(src):
                shutil.copy2(src, pv_dir / os.path.basename(src))
        local_host = SqliteStore(str(pv_dir / os.path.basename(host.path)))
        raw = sqlite3.connect(local_host.path)
        try:
            mode_host = raw.execute(
                "PRAGMA journal_mode = WAL"
            ).fetchone()[0]
            raw.commit()
        finally:
            raw.close()
        self.assertEqual(mode_host.lower(), "wal")
        local_cold = SqliteHistoryStore.open_existing(
            str(pv_dir / os.path.basename(cold.path)),
            writable=False,
        )
        local_cold.close()
        input_entries = sorted(os.listdir(pv_dir))
        local_host_digest = _file_digest(local_host.path)
        local_cold_digest = _file_digest(local_cold.path)
        out_path = self.tmp / "ro-preview-output.json"
        proc = self._cli_maintenance(
            local_host,
            local_cold,
            extra=[
                "--request-id",
                "ro-preview-row",
                "--output",
                str(out_path),
            ],
        )
        self.assertEqual(
            proc.returncode,
            0,
            f"stdout={proc.stdout}\nstderr={proc.stderr}",
        )
        report = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "ok")
        self.assertFalse(report["apply_requested"])
        self.assertFalse(report["applied"])
        self.assertEqual(report["counts"]["repairable"], 1)
        self.assertEqual(report["entries"][0]["action"], "would_repair")
        self.assertEqual(_file_digest(local_host.path), local_host_digest)
        self.assertEqual(_file_digest(local_cold.path), local_cold_digest)
        self.assertEqual(sorted(os.listdir(pv_dir)), input_entries)
        raw = sqlite3.connect(local_cold.path)
        try:
            self.assertEqual(
                raw.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                "wal",
            )
        finally:
            raw.close()
        raw = sqlite3.connect(local_host.path)
        try:
            self.assertEqual(
                raw.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                "wal",
            )
        finally:
            raw.close()
        self.assertEqual(_file_digest(host.path), host_digest)
        self.assertEqual(_file_digest(cold.path), cold_digest)
        self.assertEqual(stat.S_IMODE(os.stat(out_path).st_mode), 0o600)

    def test_schema_cache_external_tamper_recovery_and_path_replacement(
        self,
    ) -> None:
        host, cold = self._repairable_pair(
            "schema-cache", "schema-cache-row"
        )
        self.assertEqual(
            cold.lookup_reliable_status("schema-cache-row"),
            "claimed",
        )
        self.assertEqual(cold.stats()["claim_rows"], 1)
        self.assertEqual(
            host.lookup_invocation("schema-cache-row").phase,
            "terminal",
        )
        cold_before = self._blocked_cold_snapshot(
            cold, "schema-cache-row"
        )
        cold_raw_before = _raw_rows(cold.path, "cold_history")
        host_before = _raw_rows(host.path, "tool_requests")
        raw = sqlite3.connect(cold.path)
        try:
            raw.execute("PRAGMA user_version = 7")
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(StoreUntrustedError):
            cold.claim_reliable(
                request_id="schema-new-claim",
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(2),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
            )
        self.assertFalse(
            any(
                row[0] == "schema-new-claim"
                for row in _raw_rows(cold.path, "cold_history")
            )
        )
        with self.assertRaises(StoreUntrustedError):
            cold.stats()
        with self.assertRaises(StoreUntrustedError):
            cold.set_limits(max_pages=64)
        blocked = reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=["schema-cache-row"],
        )
        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(blocked["error_code"], "STORE_UNTRUSTED")
        self.assertFalse(blocked["apply_requested"] is False)
        self.assertFalse(blocked["applied"])
        self.assertEqual(blocked["counts"]["repaired"], 0)
        self.assertEqual(
            _raw_rows(cold.path, "cold_history"), cold_raw_before
        )
        self.assertEqual(_raw_rows(host.path, "tool_requests"), host_before)
        # Restoring the canonical user_version recovers cleanly (cache is
        # not poisoned and data_version detects the external commit).
        raw = sqlite3.connect(cold.path)
        try:
            raw.execute("PRAGMA user_version = 2")
            raw.commit()
        finally:
            raw.close()
        self.assertEqual(
            cold.lookup_reliable_status("schema-cache-row"),
            "claimed",
        )
        preview = reconcile_dual_stores(
            host, cold, request_ids=["schema-cache-row"]
        )
        self.assertEqual(preview["status"], "ok")
        self.assertEqual(preview["entries"][0]["action"], "would_repair")
        applied = reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=["schema-cache-row"],
        )
        self.assertEqual(applied["status"], "ok")
        self.assertEqual(applied["counts"]["repaired"], 1)
        self.assertTrue(applied["applied"])

        # Host user_version tamper after preview blocks apply with zero cold
        # mutation and succeeds again once restored.
        host2, cold2 = self._repairable_pair(
            "schema-host", "schema-host-row"
        )
        cold2_raw_before = _raw_rows(cold2.path, "cold_history")
        self.assertEqual(
            reconcile_dual_stores(
                host2, cold2, request_ids=["schema-host-row"]
            )["counts"]["repairable"],
            1,
        )
        raw = sqlite3.connect(host2.path)
        try:
            raw.execute("PRAGMA user_version = 9")
            raw.commit()
        finally:
            raw.close()
        tampered_host_digest = _file_digest(host2.path)
        blocked2 = reconcile_dual_stores(
            host2,
            cold2,
            apply=True,
            request_ids=["schema-host-row"],
        )
        self.assertEqual(blocked2["status"], "blocked")
        self.assertEqual(blocked2["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(blocked2["counts"]["repaired"], 0)
        self.assertEqual(
            _raw_rows(cold2.path, "cold_history"), cold2_raw_before
        )
        self.assertEqual(_file_digest(host2.path), tampered_host_digest)
        raw = sqlite3.connect(host2.path)
        try:
            raw.execute("PRAGMA user_version = 2")
            raw.commit()
        finally:
            raw.close()
        applied2 = reconcile_dual_stores(
            host2,
            cold2,
            apply=True,
            request_ids=["schema-host-row"],
        )
        self.assertEqual(applied2["status"], "ok")
        self.assertEqual(applied2["counts"]["repaired"], 1)

        # External DDL change is detected despite a warm schema cache and
        # rejected without executing a new claim; restoring the exact schema
        # recovers.
        host3, cold3 = self._repairable_pair(
            "schema-ddl", "schema-ddl-row"
        )
        self.assertEqual(
            cold3.lookup_reliable_status("schema-ddl-row"),
            "claimed",
        )
        cold3.stats()
        cold3_raw_before = _raw_rows(cold3.path, "cold_history")
        raw = sqlite3.connect(cold3.path)
        try:
            raw.execute("CREATE TABLE unexpected_extra (x INTEGER)")
            raw.commit()
        finally:
            raw.close()
        with self.assertRaises(StoreUntrustedError):
            cold3.lookup_reliable_status("schema-ddl-row")
        with self.assertRaises(StoreUntrustedError):
            cold3.claim_reliable(
                request_id="schema-ddl-new-claim",
                tool_id=TOOL_ID,
                fingerprint=_fingerprint(222),
                ownership="unmanaged",
                manager_binding=None,
                grant_binding=None,
                required_permissions=None,
                source="runtime",
            )
        with self.assertRaises(StoreUntrustedError):
            cold3.stats()
        blocked3 = reconcile_dual_stores(
            host3,
            cold3,
            apply=True,
            request_ids=["schema-ddl-row"],
        )
        self.assertEqual(blocked3["status"], "blocked")
        self.assertEqual(blocked3["error_code"], "STORE_UNTRUSTED")
        self.assertEqual(
            _raw_rows(cold3.path, "cold_history"), cold3_raw_before
        )
        raw = sqlite3.connect(cold3.path)
        try:
            raw.execute("DROP TABLE unexpected_extra")
            raw.commit()
        finally:
            raw.close()
        self.assertEqual(
            cold3.lookup_reliable_status("schema-ddl-row"),
            "claimed",
        )

        # Path replacement (new dev/ino at the same path) discards stale
        # cached connections/schema state and reads the new database.
        old_path = str(self.tmp / "replace-old.sqlite3")
        new_path = str(self.tmp / "replace-new.sqlite3")
        old_store = SqliteHistoryStore(
            old_path,
            page_size=1024,
            max_pages=32,
            reliable_history=True,
        )
        self.stores.append(old_store)
        new_store = SqliteHistoryStore(
            new_path,
            page_size=1024,
            max_pages=32,
            reliable_history=True,
        )
        try:
            self.assertEqual(
                old_store.insert(_cold_record("replace-old-row")),
                "inserted",
            )
            self.assertEqual(
                new_store.insert(_cold_record("replace-new-row")),
                "inserted",
            )
            self.assertEqual(
                old_store.lookup_reliable_status("replace-old-row"),
                "terminal_summary",
            )
            old_store.stats()
            new_store.close()
            os.replace(new_path, old_path)
            self.assertEqual(
                old_store.lookup_reliable_status("replace-new-row"),
                "terminal_summary",
            )
            self.assertNotEqual(
                old_store.lookup_reliable_status("replace-old-row"),
                "terminal_summary",
            )
            self.assertEqual(old_store.stats()["row_count"], 1)
        finally:
            new_store.close()
            old_store.close()

    def test_padding_exact_all_outcomes_seq_and_full_quota(self) -> None:
        from tools_runtime.history_store import (
            TERMINAL_OUTCOME_STATUS,
            _HISTORY_COLUMNS_V2,
            _LEGACY_CLAIM_MESSAGE as LEGACY_CLAIM,
        )

        outcomes = sorted(TERMINAL_OUTCOME_STATUS)
        seqs = [
            None,
            0,
            1,
            127,
            128,
            32767,
            32768,
            (1 << 23) - 1,
            1 << 23,
            (1 << 31) - 1,
            1 << 31,
            (1 << 47) - 1,
            1 << 47,
            (1 << 63) - 1,
        ]
        messages = [_RECLAIMED_SUMMARY_MESSAGE, _SUMMARY_MESSAGE]

        def payload_of(path: str, rid: str) -> int:
            raw = sqlite3.connect(path)
            try:
                row = raw.execute(
                    "SELECT "
                    + ", ".join(_HISTORY_COLUMNS_V2)
                    + " FROM cold_history WHERE request_id = ?",
                    (rid,),
                ).fetchone()
                assert row is not None
                return _sqlite_record_payload_size(tuple(row))
            finally:
                raw.close()

        store = SqliteHistoryStore(
            str(self.tmp / "padding-matrix.sqlite3"),
            page_size=4096,
            max_pages=256,
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
        )
        self.stores.append(store)
        index = 0
        for outcome in outcomes:
            cancel = outcome in ("CANCELLED", "PLUGIN_STOPPED")
            for message in messages:
                for seq in seqs:
                    rid = f"pad-{index:04d}"
                    index += 1
                    claimed = store.claim_reliable(
                        request_id=rid,
                        tool_id=TOOL_ID,
                        fingerprint=_fingerprint(index),
                        ownership="unmanaged",
                        manager_binding=None,
                        grant_binding=None,
                        required_permissions=None,
                        source="runtime",
                    )
                    self.assertEqual(claimed.kind, "claimed")
                    assert claimed.claim_token is not None
                    before = payload_of(store.path, rid)
                    self.assertEqual(
                        store.finish_claim(
                            rid,
                            claimed.claim_token,
                            outcome_code=outcome,
                            cancel_requested=cancel,
                            completed_seq=seq,
                            receipt_message=message,
                        ),
                        "updated",
                    )
                    self.assertEqual(
                        payload_of(store.path, rid),
                        before,
                        (outcome, message, seq),
                    )
        # Legacy 256-byte claim rows must also preserve their larger exact
        # payload with the longest summary and extreme sequences.
        for outcome in outcomes:
            for seq in (None, 0, (1 << 63) - 1):
                rid = f"pad-legacy-{index:04d}"
                index += 1
                claimed = store.claim_reliable(
                    request_id=rid,
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(index),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
                self.assertEqual(claimed.kind, "claimed")
                assert claimed.claim_token is not None
                raw = sqlite3.connect(store.path)
                try:
                    raw.execute(
                        "UPDATE cold_history SET receipt_message = ? "
                        "WHERE request_id = ?",
                        (LEGACY_CLAIM, rid),
                    )
                    raw.commit()
                finally:
                    raw.close()
                before = payload_of(store.path, rid)
                self.assertEqual(
                    store.finish_claim(
                        rid,
                        claimed.claim_token,
                        outcome_code=outcome,
                        cancel_requested=outcome
                        in ("CANCELLED", "PLUGIN_STOPPED"),
                        completed_seq=seq,
                        receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                    ),
                    "updated",
                )
                self.assertEqual(payload_of(store.path, rid), before)

        # Full quota (legacy 18 pages) must finish every row in place without
        # a new page for both new 48-byte and legacy 256-byte claims.
        quota = SqliteHistoryStore(
            str(self.tmp / "padding-fullquota.sqlite3"),
            page_size=1024,
            max_pages=18,
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
        )
        self.stores.append(quota)
        tokens: dict[str, bytes] = {}
        before_sizes: dict[str, int] = {}
        qidx = 0
        while True:
            rid = f"q48-{qidx:04d}"
            try:
                claimed = quota.claim_reliable(
                    request_id=rid,
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(qidx),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
            except StoreCapacityError:
                break
            self.assertEqual(claimed.kind, "claimed")
            assert claimed.claim_token is not None
            tokens[rid] = claimed.claim_token
            before_sizes[rid] = payload_of(quota.path, rid)
            qidx += 1
        self.assertGreater(len(tokens), 0)
        page_count_at_fill = quota.stats()["page_count"]
        self.assertLessEqual(page_count_at_fill, 18)
        outcome_cycle = outcomes
        seq_cycle = [None, 0, 1, 128, 32767, 1 << 31, (1 << 63) - 1]
        for i, (rid, token) in enumerate(tokens.items()):
            outcome = outcome_cycle[i % len(outcome_cycle)]
            self.assertEqual(
                quota.finish_claim(
                    rid,
                    token,
                    outcome_code=outcome,
                    cancel_requested=outcome
                    in ("CANCELLED", "PLUGIN_STOPPED"),
                    completed_seq=seq_cycle[i % len(seq_cycle)],
                    receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                ),
                "updated",
            )
            self.assertEqual(payload_of(quota.path, rid), before_sizes[rid])
        quota_stats = quota.stats()
        self.assertEqual(quota_stats["claim_rows"], 0)
        self.assertEqual(quota_stats["terminal_rows"], len(tokens))
        self.assertLessEqual(quota_stats["page_count"], 18)

        # Full quota legacy rows created with raw SQLite at 18 pages.
        legacy_path = str(self.tmp / "padding-legacy18.sqlite3")
        seed = SqliteHistoryStore(
            legacy_path,
            page_size=1024,
            max_pages=18,
            journal_reserve_pages=2,
            insert_headroom_pages=1,
            reliable_history=True,
        )
        seed.close()
        raw = sqlite3.connect(legacy_path)
        raw.execute("PRAGMA max_page_count = 18")
        legacy_tokens: dict[str, bytes] = {}
        legacy_before: dict[str, int] = {}
        lindex = 0
        try:
            while True:
                rid = f"q256-{lindex:04d}"
                token = hashlib.sha256(
                    f"legacy-token-{lindex}".encode()
                ).digest()
                values = (
                    rid,
                    TOOL_ID,
                    bytes.fromhex(_fingerprint(lindex)),
                    "unmanaged",
                    None,
                    None,
                    None,
                    "claimed",
                    "TERMINAL_WRITE_FAILED",
                    LEGACY_CLAIM,
                    1,
                    0,
                    0,
                    "runtime",
                    SqliteHistoryStore._token_hash(token),
                    None,
                )
                try:
                    raw.execute(
                        "INSERT INTO cold_history ("
                        + ", ".join(_HISTORY_COLUMNS_V2)
                        + ") VALUES ("
                        + ", ".join("?" for _ in _HISTORY_COLUMNS_V2)
                        + ")",
                        values,
                    )
                    raw.commit()
                except sqlite3.OperationalError as exc:
                    raw.rollback()
                    if "full" not in str(exc).lower() and (
                        "disk" not in str(exc).lower()
                    ):
                        raise
                    break
                legacy_tokens[rid] = token
                lindex += 1
        finally:
            raw.close()
        self.assertGreater(len(legacy_tokens), 0)
        legacy = SqliteHistoryStore.open_existing(
            legacy_path, writable=True
        )
        self.stores.append(legacy)
        try:
            for rid in legacy_tokens:
                legacy_before[rid] = payload_of(legacy.path, rid)
            legacy_pages = legacy.stats()["page_count"]
            for i, (rid, token) in enumerate(
                legacy_tokens.items()
            ):
                outcome = outcomes[i % len(outcomes)]
                self.assertEqual(
                    legacy.finish_claim(
                        rid,
                        token,
                        outcome_code=outcome,
                        cancel_requested=outcome
                        in ("CANCELLED", "PLUGIN_STOPPED"),
                        completed_seq=(
                            (1 << 63) - 1 if i == 0 else i
                        ),
                        receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                    ),
                    "updated",
                )
                self.assertEqual(
                    payload_of(legacy.path, rid), legacy_before[rid]
                )
            legacy_stats = legacy.stats()
            self.assertEqual(legacy_stats["claim_rows"], 0)
            self.assertEqual(
                legacy_stats["terminal_rows"], len(legacy_tokens)
            )
            self.assertLessEqual(legacy_stats["page_count"], 18)
            self.assertEqual(legacy_stats["page_count"], legacy_pages)
        finally:
            legacy.close()

    def test_private_repair_and_apply_revalidates_locked_binding(
        self,
    ) -> None:
        self.assertFalse(
            hasattr(
                SqliteHistoryStore,
                "reconcile_host_terminal_claim",
            )
        )
        # Stale preview: host binding changes before apply; apply re-reads
        # inside the host write transaction and refuses to use stale values.
        host, cold = self._repairable_pair(
            "stale-binding", "stale-binding-row"
        )
        self.assertFalse(
            hasattr(cold, "reconcile_host_terminal_claim")
        )
        cold_before = self._blocked_cold_snapshot(
            cold, "stale-binding-row"
        )
        self.assertEqual(
            reconcile_dual_stores(
                host, cold, request_ids=["stale-binding-row"]
            )["counts"]["repairable"],
            1,
        )
        raw = sqlite3.connect(host.path)
        try:
            raw.execute(
                "UPDATE tool_requests SET tool_id = ? "
                "WHERE request_id = 'stale-binding-row'",
                (TOOL_ID_OTHER,),
            )
            raw.commit()
        finally:
            raw.close()
        applied = reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=["stale-binding-row"],
        )
        self.assertEqual(applied["counts"]["repaired"], 0)
        self.assertFalse(applied["applied"])
        self.assertEqual(
            self._blocked_cold_snapshot(cold, "stale-binding-row"),
            cold_before,
        )
        host_row = host.lookup_invocation("stale-binding-row")
        self.assertEqual(host_row.tool_id, TOOL_ID_OTHER)

        # Managed binding change between preview and apply: no repair and
        # cold bindings/permission snapshot remain intact.
        host_m, cold_m = self._pair("stale-managed")
        fp_m = _fingerprint(55)
        self._claim_host(
            host_m,
            "stale-managed-row",
            fingerprint=fp_m,
            ownership="managed",
            outcome="OK",
        )
        token_m = self._claim_cold(
            cold_m,
            "stale-managed-row",
            fingerprint=fp_m,
            ownership="managed",
            source="manager",
            manager_binding=b"m" * 32,
            grant_binding=b"g" * 32,
            permissions=frozenset({PERMISSION}),
            release=True,
        )
        managed_before = self._blocked_cold_snapshot(
            cold_m, "stale-managed-row"
        )
        preview_m = reconcile_dual_stores(
            host_m,
            cold_m,
            request_ids=["stale-managed-row"],
        )
        self.assertEqual(preview_m["counts"]["repairable"], 1)
        self.assertIsNone(preview_m["entries"][0]["request_id"])
        raw = sqlite3.connect(host_m.path)
        try:
            raw.execute(
                "UPDATE tool_requests SET ownership = 'unmanaged' "
                "WHERE request_id = 'stale-managed-row'"
            )
            raw.commit()
        finally:
            raw.close()
        applied_m = reconcile_dual_stores(
            host_m,
            cold_m,
            apply=True,
            request_ids=["stale-managed-row"],
        )
        self.assertEqual(applied_m["counts"]["repaired"], 0)
        self.assertEqual(
            self._blocked_cold_snapshot(cold_m, "stale-managed-row"),
            managed_before,
        )
        self.assertEqual(
            cold_m.lookup_reliable_status("stale-managed-row"),
            "claimed",
        )

    def test_pagination_redaction_apply_semantics_and_bounded_ids(
        self,
    ) -> None:
        host, cold = self._pair("pagination")
        # Two managed repairable rows sort first (all-managed page), then an
        # unmanaged consistent pair, then single-sided missing rows.
        for n in (1, 2):
            rid = f"a-managed-{n}"
            fp = _fingerprint(100 + n)
            self._claim_host(
                host,
                rid,
                fingerprint=fp,
                ownership="managed",
                outcome="OK",
            )
            self._claim_cold(
                cold,
                rid,
                fingerprint=fp,
                ownership="managed",
                source="manager",
                manager_binding=b"m" * 32,
                grant_binding=b"g" * 32,
                permissions=frozenset({PERMISSION}),
                release=True,
            )
        fp_u = _fingerprint(200)
        self._claim_host(
            host, "b-unmanaged-1", fingerprint=fp_u, outcome="OK"
        )
        token_b = self._claim_cold(
            cold, "b-unmanaged-1", fingerprint=fp_u, release=True
        )
        self.assertEqual(
            cold.finish_claim(
                "b-unmanaged-1",
                token_b,
                outcome_code="OK",
                receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
            ),
            "updated",
        )
        fp_sc = _fingerprint(201)
        self._claim_cold(
            cold, "c-single-cold", fingerprint=fp_sc, release=True
        )
        self._claim_host(
            host,
            "d-single-host",
            fingerprint=_fingerprint(202),
            outcome="OK",
        )
        # Limit-2 offset pagination across all pages, including an
        # all-managed first page; next_offset advances without leaking ids.
        pages: list[dict[str, Any]] = []
        offset = 0
        seen_offsets: set[int] = set()
        while True:
            self.assertNotIn(offset, seen_offsets)
            seen_offsets.add(offset)
            page = reconcile_dual_stores(
                host, cold, limit=2, offset=offset
            )
            pages.append(page)
            self.assertEqual(page["status"], "ok")
            self.assertEqual(page["scan"]["offset"], offset)
            self.assertEqual(
                page["scan"]["scanned"], len(page["entries"])
            )
            for entry in page["entries"]:
                if entry["ownership"] == "managed":
                    self.assertIsNone(entry["request_id"])
                if entry["category"] in (
                    "host_missing",
                    "history_missing",
                ) or entry["ownership"] == "unknown":
                    self.assertIsNone(entry["request_id"])
            rendered = json.dumps(page, sort_keys=True)
            self.assertNotIn("a-managed-1", rendered)
            self.assertNotIn("a-managed-2", rendered)
            self.assertNotIn("c-single-cold", rendered)
            self.assertNotIn("d-single-host", rendered)
            self.assertNotIn(TOOL_ID, rendered)
            if page["scan"]["next_offset"] is None:
                self.assertFalse(page["scan"]["truncated"])
                break
            self.assertTrue(page["scan"]["truncated"])
            self.assertEqual(
                page["scan"]["next_offset"], offset + 2
            )
            offset = page["scan"]["next_offset"]
        first = pages[0]
        self.assertEqual(len(first["entries"]), 2)
        self.assertTrue(
            all(
                entry["ownership"] == "managed"
                and entry["request_id"] is None
                for entry in first["entries"]
            )
        )
        self.assertRegex(
            first["scan"]["next_cursor"], r"^rc1:\d+:\d+:\d+$"
        )
        cursor_page = reconcile_dual_stores(
            host, cold, limit=2, after=first["scan"]["next_cursor"]
        )
        self.assertIsNone(cursor_page["scan"]["offset"])
        self.assertEqual(
            [e["category"] for e in cursor_page["entries"]],
            [e["category"] for e in pages[1]["entries"]],
        )
        self.assertEqual(first["counts"]["repairable"], 2)
        self.assertFalse(first["apply_requested"])
        self.assertFalse(first["applied"])
        collected: dict[tuple[str, str], int] = {}
        for page in pages:
            for entry in page["entries"]:
                key = (entry["ownership"], entry["category"])
                collected[key] = collected.get(key, 0) + 1
        self.assertEqual(
            sum(collected.values()), 5
        )
        self.assertGreaterEqual(
            collected.get(("unmanaged", "consistent"), 0), 1
        )
        self.assertGreaterEqual(
            collected.get(("unknown", "host_missing"), 0), 1
        )
        self.assertGreaterEqual(
            collected.get(("unknown", "history_missing"), 0), 1
        )
        # Apply on all-managed page: request vs actual mutation clearly
        # separated; second apply is idempotent with applied=False.
        managed_cold_before = _raw_rows(cold.path, "cold_history")
        apply1 = reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=["a-managed-1"],
        )
        self.assertTrue(apply1["apply_requested"])
        self.assertTrue(apply1["applied"])
        self.assertEqual(apply1["counts"]["repaired"], 1)
        self.assertIsNone(apply1["entries"][0]["request_id"])
        self.assertNotIn("a-managed-1", json.dumps(apply1))
        apply2 = reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=["a-managed-1"],
        )
        self.assertTrue(apply2["apply_requested"])
        self.assertFalse(apply2["applied"])
        self.assertEqual(apply2["counts"]["repaired"], 0)
        self.assertEqual(apply2["entries"][0]["category"], "consistent")
        # Apply requested with no repairable entries reports applied=False.
        mixed = reconcile_dual_stores(
            host,
            cold,
            apply=True,
            request_ids=["b-unmanaged-1", "c-single-cold"],
        )
        self.assertTrue(mixed["apply_requested"])
        self.assertFalse(mixed["applied"])
        self.assertEqual(mixed["counts"]["repaired"], 0)
        mixed_ids = {
            entry["request_id"] for entry in mixed["entries"]
        }
        self.assertIn("b-unmanaged-1", mixed_ids)
        self.assertNotIn("c-single-cold", mixed_ids)
        self.assertNotEqual(
            _raw_rows(cold.path, "cold_history"), managed_cold_before
        )

        # request_ids iterable consumption is bounded: at most limit+1 items
        # are read and an over-limit iterable raises without draining.
        class _CountingIds:
            def __init__(self) -> None:
                self.count = 0

            def __iter__(self):
                for i in range(1000):
                    self.count += 1
                    yield f"bounded-{i}"

        too_many = _CountingIds()
        with self.assertRaises(ValueError):
            reconcile_dual_stores(
                host,
                cold,
                request_ids=iter(too_many),
                limit=3,
            )
        self.assertEqual(too_many.count, 4)
        too_many2 = _CountingIds()
        with self.assertRaises(ValueError):
            reconcile_dual_stores(
                host, cold, request_ids=too_many2, limit=3
            )
        self.assertEqual(too_many2.count, 4)
        class _ExactIds:
            def __init__(self) -> None:
                self.count = 0

            def __iter__(self):
                for i in range(3):
                    self.count += 1
                    yield f"bounded-{i}"

        exactly = _ExactIds()
        result = reconcile_dual_stores(
            host, cold, request_ids=exactly, limit=3
        )
        self.assertEqual(result["status"], "ok")
        self.assertEqual(exactly.count, 3)
        for bad in (-1, 1 << 63, True, "1"):
            with self.assertRaises(ValueError):
                reconcile_dual_stores(host, cold, offset=bad)
        unbounded = reconcile_dual_stores(
            host, cold, offset=5000, limit=2
        )
        self.assertEqual(unbounded["status"], "ok")
        self.assertEqual(unbounded["scan"]["offset"], 5000)
        self.assertEqual(unbounded["scan"]["scanned"], 0)
        self.assertIsNone(unbounded["scan"]["next_cursor"])
        with self.assertRaises(ValueError):
            reconcile_dual_stores(
                host,
                cold,
                offset=1,
                request_ids=["b-unmanaged-1"],
            )
        with self.assertRaises(ValueError):
            reconcile_dual_stores(
                host, cold, offset=1, after="b-unmanaged-1"
            )

    def test_cli_output_alias_safety_and_blocked_previews_no_mutation(
        self,
    ) -> None:
        base = self.tmp / "cli-safety"
        base.mkdir(mode=0o700)
        host, cold = self._pair("cli-safety")
        rid = "cli-safety-row"
        fp = _fingerprint(301)
        self._claim_host(host, rid, fingerprint=fp, outcome="OK")
        self._claim_cold(cold, rid, fingerprint=fp, release=True)
        cold.close()
        input_dir = self.tmp / "cli-input"
        input_dir.mkdir(mode=0o700)
        store_path = str(input_dir / "host.sqlite3")
        history_path = str(input_dir / "history.sqlite3")
        shutil.copy2(host.path, store_path)
        shutil.copy2(cold.path, history_path)
        lock_path = history_path + ".reliable.lock"
        if os.path.exists(cold.path + ".reliable.lock"):
            shutil.copy2(
                cold.path + ".reliable.lock", lock_path
            )
        else:
            Path(lock_path).write_bytes(b"")
        out_dir = self.tmp / "cli-out"
        out_dir.mkdir(mode=0o700)
        sentinel = out_dir / "report.json.tmp"
        sentinel.write_bytes(b"KEEP-SENTINEL")
        shutil.copy2(cold.path, history_path)
        host = SqliteStore(store_path)
        cold = SqliteHistoryStore.open_existing(
            history_path, writable=True
        )
        self.stores.append(cold)

        def snapshot() -> tuple[dict[str, bytes], list[str]]:
            return (
                {
                    name: Path(input_dir, name).read_bytes()
                    for name in sorted(os.listdir(input_dir))
                },
                sorted(os.listdir(out_dir)),
            )

        initial_files, initial_out = snapshot()
        # Unsafe output targets are rejected before any apply/preview work:
        # direct store/history, every sidecar/lock path, symlink and hardlink
        # aliases.  Output is never written and inputs stay byte-identical.
        symlink_out = out_dir / "link-to-store.json"
        hardlink_out = out_dir / "hardlink-to-history.json"
        os.symlink(store_path, symlink_out)
        os.link(history_path, hardlink_out)
        alias_cases = [
            store_path,
            history_path,
            history_path + ".reliable.lock",
            store_path + "-wal",
            store_path + "-journal",
            store_path + "-shm",
            history_path + "-wal",
            history_path + "-journal",
            history_path + "-shm",
            str(symlink_out),
            str(hardlink_out),
        ]
        for target in alias_cases:
            before_files, before_out = snapshot()
            proc = self._cli_maintenance(
                host,
                cold,
                extra=[
                    "--apply",
                    "--request-id",
                    rid,
                    "--output",
                    target,
                ],
            )
            self.assertEqual(
                proc.returncode,
                2,
                f"target={target} stdout={proc.stdout} stderr={proc.stderr}",
            )
            self.assertIn("unsafe_output_target", proc.stdout)
            after_files, after_out = snapshot()
            self.assertEqual(after_files, before_files, target)
            self.assertEqual(after_out, before_out, target)
            self.assertEqual(
                cold.lookup_reliable_status(rid), "claimed"
            )
            self.assertEqual(
                [row for row in _raw_rows(store_path, "tool_requests")
                 if row[0] == rid][0][3],
                "terminal",
            )
            # No fixed .tmp debris or sidecars were created.
            self.assertFalse(
                os.path.exists(store_path + "-journal")
                or os.path.exists(store_path + "-wal")
                or os.path.exists(history_path + "-journal")
                or os.path.exists(history_path + "-shm")
            )
        self.assertEqual(sentinel.read_bytes(), b"KEEP-SENTINEL")
        os.unlink(symlink_out)
        os.unlink(hardlink_out)

        # Safe output uses an exclusive random temp and does not overwrite a
        # pre-existing fixed ".tmp" file; preview keeps all input bytes/names.
        report_path = out_dir / "report.json"
        preview = self._cli_maintenance(
            host,
            cold,
            extra=[
                "--request-id",
                rid,
                "--output",
                str(report_path),
            ],
        )
        self.assertEqual(
            preview.returncode,
            0,
            f"stdout={preview.stdout}\nstderr={preview.stderr}",
        )
        self.assertEqual(sentinel.read_bytes(), b"KEEP-SENTINEL")
        preview_report = json.loads(
            report_path.read_text(encoding="utf-8")
        )
        self.assertFalse(preview_report["apply_requested"])
        self.assertFalse(preview_report["applied"])
        self.assertEqual(snapshot()[0], initial_files)
        self.assertEqual(
            stat.S_IMODE(os.stat(report_path).st_mode), 0o600
        )
        self.assertFalse(
            any(
                name.endswith(".tmp") and name != sentinel.name
                for name in os.listdir(out_dir)
            )
        )

        # Duplicate / missing / zero-byte / unsupported inputs are blocked
        # conservatively with byte-identical originals and no new files.
        blocked_dir = self.tmp / "cli-blocked"
        blocked_dir.mkdir(mode=0o700)
        blocked_out = self.tmp / "cli-blocked-out"
        blocked_out.mkdir(mode=0o700)
        missing_hist = str(blocked_dir / "missing-history.sqlite3")
        shutil.copy2(store_path, blocked_dir / "host.sqlite3")
        zero_file = blocked_dir / "zero.sqlite3"
        zero_file.write_bytes(b"")
        unsupported = blocked_dir / "unsupported.sqlite3"
        raw = sqlite3.connect(str(unsupported))
        try:
            raw.execute("CREATE TABLE unrelated (x INTEGER)")
            raw.execute("PRAGMA user_version = 9")
            raw.commit()
        finally:
            raw.close()
        blocked_files = {
            name: Path(blocked_dir, name).read_bytes()
            for name in sorted(os.listdir(blocked_dir))
        }
        blocked_cases = [
            (
                str(blocked_dir / "host.sqlite3"),
                missing_hist,
                "STORAGE_UNAVAILABLE",
            ),
            (
                str(blocked_dir / "host.sqlite3"),
                str(zero_file),
                "STORE_UNTRUSTED",
            ),
            (
                str(blocked_dir / "host.sqlite3"),
                str(unsupported),
                "STORE_UNTRUSTED",
            ),
            (
                str(blocked_dir / "host.sqlite3"),
                str(blocked_dir / "host.sqlite3"),
                "INVALID_ARGUMENT",
            ),
        ]
        for idx, (sp, hp, expected_code) in enumerate(blocked_cases):
            before_dir = sorted(os.listdir(blocked_dir))
            out_file = blocked_out / f"blocked-{idx}.json"
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-W",
                    "error::ResourceWarning",
                    str(ROOT_DIR / "reconcile_acceptance.py"),
                    "--store",
                    sp,
                    "--history",
                    hp,
                    "--output",
                    str(out_file),
                ],
                cwd=str(ROOT_DIR),
                env=env,
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(
                proc.returncode,
                1,
                f"case={idx} stdout={proc.stdout} stderr={proc.stderr}",
            )
            data = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "blocked")
            self.assertEqual(data["error_code"], expected_code)
            self.assertFalse(data["applied"])
            self.assertEqual(
                sorted(os.listdir(blocked_dir)), before_dir, idx
            )
            for name, content in blocked_files.items():
                self.assertEqual(
                    Path(blocked_dir, name).read_bytes(),
                    content,
                    (idx, name),
                )
            self.assertFalse(
                os.path.exists(missing_hist)
            )

    def test_cursor_pagination_beyond_8192_mixed_no_loss_no_dup(self) -> None:
        from tools_runtime.history_store import _HISTORY_COLUMNS_V2

        host_path = str(self.tmp / "big-host.sqlite3")
        cold_path = str(self.tmp / "big-cold.sqlite3")
        host_seed = SqliteStore(
            host_path,
            page_size=4096,
            max_pages=2048,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
        )
        host_seed.claim(
            "seed-row", TOOL_ID, _fingerprint(1), ownership="unmanaged"
        )
        host_seed.finish_terminal(
            "seed-row", TOOL_ID, _fingerprint(1), "OK", ownership="unmanaged"
        )
        cold = SqliteHistoryStore(
            cold_path,
            page_size=4096,
            max_pages=2048,
            journal_reserve_pages=2,
            insert_headroom_pages=2,
            reliable_history=True,
        )
        self.stores.append(cold)
        cold.close()
        total = 10000
        managed_indices = set(range(0, 5))
        host_missing_indices = set(range(4090, 4100))
        history_missing_indices = set(range(8180, 8190))
        fp = _fingerprint(777)
        host_rows: list[tuple[Any, ...]] = []
        cold_rows: list[tuple[Any, ...]] = []
        for i in range(total):
            rid = f"c-{i:05d}"
            is_managed = i in managed_indices
            if i not in host_missing_indices:
                host_rows.append(
                    (
                        rid,
                        TOOL_ID,
                        fp,
                        "terminal",
                        "OK",
                        "managed" if is_managed else "unmanaged",
                    )
                )
            if i not in history_missing_indices:
                if is_managed:
                    cold_rows.append(
                        (
                            rid,
                            TOOL_ID,
                            bytes.fromhex(fp),
                            "managed",
                            b"m" * 32,
                            b"g" * 32,
                            json.dumps(
                                [PERMISSION],
                                sort_keys=True,
                                separators=(",", ":"),
                            ),
                            "terminal_summary",
                            "OK",
                            _RECLAIMED_SUMMARY_MESSAGE,
                            1,
                            0,
                            None,
                            "manager",
                            None,
                            None,
                        )
                    )
                else:
                    cold_rows.append(
                        (
                            rid,
                            TOOL_ID,
                            bytes.fromhex(fp),
                            "unmanaged",
                            None,
                            None,
                            None,
                            "terminal_summary",
                            "OK",
                            _RECLAIMED_SUMMARY_MESSAGE,
                            1,
                            0,
                            None,
                            "runtime",
                            None,
                            None,
                        )
                    )
        raw = sqlite3.connect(host_path)
        try:
            raw.execute("DELETE FROM tool_requests")
            raw.executemany(
                "INSERT INTO tool_requests "
                "(request_id, tool_id, fingerprint, phase, "
                "outcome_code, ownership) VALUES (?, ?, ?, ?, ?, ?)",
                host_rows,
            )
            raw.commit()
        finally:
            raw.close()
        raw = sqlite3.connect(cold_path)
        try:
            raw.executemany(
                "INSERT INTO cold_history ("
                + ", ".join(_HISTORY_COLUMNS_V2)
                + ") VALUES ("
                + ", ".join("?" for _ in _HISTORY_COLUMNS_V2)
                + ")",
                cold_rows,
            )
            raw.commit()
        finally:
            raw.close()
        host = SqliteStore(host_path)
        big_bind = pair_runtime_domains(
            host, cold, allow_legacy=True
        )
        assert big_bind["status"] == "ok", big_bind
        seen_visible: list[str] = []
        redacted = 0
        total_entries = 0
        consistent = 0
        host_missing = 0
        history_missing = 0
        pages = 0
        cursor: str | None = None
        max_cursor_side = 0
        forbidden_ids = [
            f"c-{i:05d}"
            for i in sorted(
                managed_indices
                | host_missing_indices
                | history_missing_indices
            )
        ]
        while True:
            assert pages < 100, "pagination did not terminate"
            page = (
                reconcile_dual_stores(
                    host, cold, limit=257, after=cursor
                )
                if cursor is not None
                else reconcile_dual_stores(
                    host, cold, limit=257
                )
            )
            pages += 1
            self.assertEqual(page["status"], "ok")
            self.assertLessEqual(len(page["entries"]), 257)
            self.assertEqual(
                page["scan"]["scanned"], len(page["entries"])
            )
            for entry in page["entries"]:
                total_entries += 1
                if entry["category"] == "consistent":
                    consistent += 1
                elif entry["category"] == "host_missing":
                    host_missing += 1
                elif entry["category"] == "history_missing":
                    history_missing += 1
                else:
                    self.fail(f"unexpected category {entry}")
                if entry["request_id"] is not None:
                    self.assertEqual(
                        entry["ownership"], "unmanaged"
                    )
                    seen_visible.append(entry["request_id"])
                else:
                    redacted += 1
            rendered = json.dumps(page, sort_keys=True)
            for forbidden in forbidden_ids:
                self.assertNotIn(forbidden, rendered)
            self.assertNotIn(TOOL_ID, rendered)
            next_cursor = page["scan"]["next_cursor"]
            if next_cursor is None:
                self.assertFalse(page["scan"]["truncated"])
                self.assertIsNone(page["scan"]["next_offset"])
                break
            self.assertTrue(page["scan"]["truncated"])
            self.assertRegex(
                next_cursor, r"^rc1:\d+:\d+:\d+$"
            )
            parts = next_cursor.split(":")
            side_offsets = [int(parts[1]), int(parts[2])]
            max_cursor_side = max(
                max_cursor_side, *side_offsets
            )
            self.assertEqual(
                int(parts[3]),
                page["scan"]["next_offset"],
            )
            cursor = next_cursor
        self.assertGreaterEqual(pages, 20)
        self.assertGreaterEqual(max_cursor_side, 8192)
        self.assertEqual(total_entries, total)
        self.assertEqual(len(seen_visible), total - 5 - 10 - 10)
        self.assertEqual(
            len(seen_visible), len(set(seen_visible))
        )
        expected_visible = [
            f"c-{i:05d}"
            for i in range(total)
            if i not in managed_indices
            and i not in host_missing_indices
            and i not in history_missing_indices
        ]
        self.assertEqual(seen_visible, expected_visible)
        self.assertEqual(redacted, 25)
        self.assertEqual(consistent, 9980)
        self.assertEqual(host_missing, 10)
        self.assertEqual(history_missing, 10)
        # Large initial offset (well beyond 4096/8192) is also supported
        # with bounded memory and exact merged ordering.
        tail_page = reconcile_dual_stores(
            host, cold, offset=9000, limit=100
        )
        self.assertEqual(tail_page["scan"]["offset"], 9000)
        self.assertEqual(tail_page["scan"]["scanned"], 100)
        self.assertEqual(
            [e["request_id"] for e in tail_page["entries"]],
            [f"c-{i:05d}" for i in range(9000, 9100)],
        )
        self.assertTrue(tail_page["scan"]["truncated"])
        self.assertEqual(tail_page["scan"]["next_offset"], 9100)
        tail_next = reconcile_dual_stores(
            host,
            cold,
            limit=10,
            after=tail_page["scan"]["next_cursor"],
        )
        self.assertEqual(
            [e["request_id"] for e in tail_next["entries"]],
            [f"c-{i:05d}" for i in range(9100, 9110)],
        )

    def test_apply_full_snapshot_recheck_and_independent_runs(self) -> None:
        mutations = [
            (
                "claim-token",
                "UPDATE cold_history SET claim_token_hash = ? "
                "WHERE request_id = ?",
                lambda rid: (
                    hashlib.sha256(b"rotated-token").digest(),
                    rid,
                ),
            ),
            (
                "manager-binding",
                "UPDATE cold_history SET manager_binding = ? "
                "WHERE request_id = ?",
                lambda rid: (b"n" * 32, rid),
            ),
            (
                "grant-binding",
                "UPDATE cold_history SET grant_binding = ? "
                "WHERE request_id = ?",
                lambda rid: (b"h" * 32, rid),
            ),
            (
                "source-permissions",
                "UPDATE cold_history SET source = 'runtime', "
                "required_permissions = NULL WHERE request_id = ?",
                lambda rid: (rid,),
            ),
            (
                "permission-snapshot",
                "UPDATE cold_history SET required_permissions = ? "
                "WHERE request_id = ?",
                lambda rid: (
                    json.dumps(
                        ["recon.other"],
                        sort_keys=True,
                        separators=(",", ":"),
                    ),
                    rid,
                ),
            ),
        ]
        for idx, (name, sql, params_for) in enumerate(mutations):
            rid = f"snap-race-{name}"
            host, cold = self._pair(f"snap-race-{idx}")
            fp = _fingerprint(500 + idx)
            self._claim_host(
                host,
                rid,
                fingerprint=fp,
                ownership="managed",
                outcome="OK",
            )
            self._claim_cold(
                cold,
                rid,
                fingerprint=fp,
                ownership="managed",
                source="manager",
                manager_binding=b"m" * 32,
                grant_binding=b"g" * 32,
                permissions=frozenset({PERMISSION}),
                release=True,
            )
            host_before = _raw_rows(host.path, "tool_requests")
            host_digest = _file_digest(host.path)
            cold_digest = _file_digest(cold.path)
            preview = reconcile_dual_stores(
                host, cold, request_ids=[rid]
            )
            self.assertEqual(preview["status"], "ok")
            self.assertEqual(preview["counts"]["repairable"], 1)
            self.assertEqual(_file_digest(host.path), host_digest)
            self.assertEqual(_file_digest(cold.path), cold_digest)
            self.assertEqual(
                _raw_rows(host.path, "tool_requests"), host_before
            )
            self.assertIsNone(preview["entries"][0]["request_id"])
            original_inspect = cold._reconcile_inspect_row
            calls = {"n": 0}
            expected_after_mutation: dict[str, Any] = {}

            def racing_inspect(
                request_id: str,
                _orig: Any = original_inspect,
                _cold: Any = cold,
                _rid: str = rid,
                _sql: str = sql,
                _params: Any = params_for(rid),
                _calls: dict[str, int] = calls,
                _expected: dict[str, Any] = expected_after_mutation,
            ) -> Any:
                result = _orig(request_id)
                _calls["n"] += 1
                if _calls["n"] == 2 and request_id == _rid:
                    raw = sqlite3.connect(_cold.path)
                    try:
                        raw.execute(_sql, _params)
                        raw.commit()
                    finally:
                        raw.close()
                    _expected["rows"] = _raw_rows(
                        _cold.path, "cold_history"
                    )
                return result

            cold._reconcile_inspect_row = racing_inspect  # type: ignore[method-assign]
            try:
                raced = reconcile_dual_stores(
                    host,
                    cold,
                    apply=True,
                    request_ids=[rid],
                )
            finally:
                del cold._reconcile_inspect_row
            self.assertGreaterEqual(calls["n"], 2)
            self.assertEqual(raced["status"], "ok")
            self.assertTrue(raced["apply_requested"])
            self.assertFalse(raced["applied"])
            self.assertEqual(raced["counts"]["repaired"], 0)
            self.assertEqual(raced["entries"][0]["action"], "skipped")
            self.assertEqual(
                raced["entries"][0]["category"],
                "changed_during_repair",
            )
            self.assertNotIn(rid, json.dumps(raced))
            self.assertEqual(
                _raw_rows(cold.path, "cold_history"),
                expected_after_mutation["rows"],
            )
            self.assertEqual(
                _raw_rows(host.path, "tool_requests"), host_before
            )

        # Two independent maintenance runs: a binding/permission change
        # completed before a fresh apply is re-read and preserved; a second
        # independent apply is idempotent consistent.
        rid = "snap-independent-row"
        host, cold = self._pair("snap-independent")
        fp = _fingerprint(650)
        self._claim_host(
            host, rid, fingerprint=fp, ownership="managed", outcome="OK"
        )
        self._claim_cold(
            cold,
            rid,
            fingerprint=fp,
            ownership="managed",
            source="manager",
            manager_binding=b"m" * 32,
            grant_binding=b"g" * 32,
            permissions=frozenset({PERMISSION}),
            release=True,
        )
        self.assertEqual(
            reconcile_dual_stores(
                host, cold, request_ids=[rid]
            )["counts"]["repairable"],
            1,
        )
        new_permissions = json.dumps(
            ["recon.run", "recon.extra"],
            sort_keys=True,
            separators=(",", ":"),
        )
        raw = sqlite3.connect(cold.path)
        try:
            raw.execute(
                "UPDATE cold_history SET manager_binding = ?, "
                "grant_binding = ?, required_permissions = ? "
                "WHERE request_id = ?",
                (b"z" * 32, b"y" * 32, new_permissions, rid),
            )
            raw.commit()
        finally:
            raw.close()
        host_before = _raw_rows(host.path, "tool_requests")
        applied = reconcile_dual_stores(
            host, cold, apply=True, request_ids=[rid]
        )
        self.assertEqual(applied["counts"]["repaired"], 1)
        self.assertTrue(applied["applied"])
        self.assertEqual(
            _raw_rows(host.path, "tool_requests"), host_before
        )
        row = _raw_rows(cold.path, "cold_history")[0]
        self.assertEqual(row[7], "terminal_summary")
        self.assertEqual(row[4], b"z" * 32)
        self.assertEqual(row[5], b"y" * 32)
        self.assertEqual(row[6], new_permissions)
        self.assertEqual(row[13], "manager")
        second = reconcile_dual_stores(
            host, cold, apply=True, request_ids=[rid]
        )
        self.assertTrue(second["apply_requested"])
        self.assertFalse(second["applied"])
        self.assertEqual(second["counts"]["repaired"], 0)
        self.assertEqual(second["entries"][0]["category"], "consistent")

    def test_stats_incremental_alternating_writes_and_external_recheck(
        self,
    ) -> None:
        store = SqliteHistoryStore(
            str(self.tmp / "stats-alternating.sqlite3"),
            page_size=1024,
            max_pages=128,
            reliable_history=True,
        )
        self.stores.append(store)
        original_descriptor = SqliteHistoryStore.__dict__[
            "_decode_raw_row"
        ]
        original_func = original_descriptor.__func__
        decode_calls: list[int] = []

        def counting_decode(row: Any, *, expect_v2: bool) -> Any:
            decode_calls.append(1)
            return original_func(row, expect_v2=expect_v2)

        SqliteHistoryStore._decode_raw_row = staticmethod(
            counting_decode
        )  # type: ignore[assignment]
        try:
            for i in range(40):
                self.assertEqual(
                    store.insert(_cold_record(f"seed-{i}")),
                    "inserted",
                )
            decode_calls.clear()
            first = store.stats()
            self.assertEqual(first["row_count"], 40)
            self.assertGreaterEqual(len(decode_calls), 40)
            self.assertTrue(
                store._conn_cache[False]["conn"] is not None
            )
            for i in range(25):
                self.assertEqual(
                    store.insert(_cold_record(f"alt-insert-{i}")),
                    "inserted",
                )
                before_stats = len(decode_calls)
                stats = store.stats()
                self.assertEqual(
                    len(decode_calls),
                    before_stats,
                    f"own insert followed by stats rescanned at {i}",
                )
                self.assertEqual(
                    stats["row_count"], 41 + 2 * i
                )
                rid = f"alt-claim-{i}"
                claim = store.claim_reliable(
                    request_id=rid,
                    tool_id=TOOL_ID,
                    fingerprint=_fingerprint(900 + i),
                    ownership="unmanaged",
                    manager_binding=None,
                    grant_binding=None,
                    required_permissions=None,
                    source="runtime",
                )
                self.assertEqual(claim.kind, "claimed")
                assert claim.claim_token is not None
                before_stats = len(decode_calls)
                claimed_stats = store.stats()
                self.assertEqual(
                    len(decode_calls),
                    before_stats,
                    f"own claim followed by stats rescanned at {i}",
                )
                self.assertEqual(
                    claimed_stats["claim_rows"], 1
                )
                self.assertEqual(
                    claimed_stats["row_count"], 42 + 2 * i
                )
                self.assertEqual(
                    store.finish_claim(
                        rid,
                        claim.claim_token,
                        outcome_code="OK",
                        receipt_message=_RECLAIMED_SUMMARY_MESSAGE,
                    ),
                    "updated",
                )
                before_stats = len(decode_calls)
                terminal_stats = store.stats()
                self.assertEqual(
                    len(decode_calls),
                    before_stats,
                    f"own finish followed by stats rescanned at {i}",
                )
                self.assertEqual(
                    terminal_stats["claim_rows"], 0
                )
                self.assertEqual(
                    terminal_stats["row_count"], 42 + 2 * i
                )
            # External commit from another handle changes data_version and
            # triggers one full decode/revalidation, refreshing counts.
            second = SqliteHistoryStore.open_existing(
                store.path, writable=True
            )
            self.stores.append(second)
            try:
                self.assertEqual(
                    second.insert(_cold_record("external-row")),
                    "inserted",
                )
            finally:
                second.close()
            expected_rows = store.stats()["row_count"]
            # The stats above already performed the external refresh scan;
            # verify explicitly with a fresh external change.
            second = SqliteHistoryStore.open_existing(
                store.path, writable=True
            )
            self.stores.append(second)
            try:
                self.assertEqual(
                    second.insert(_cold_record("external-row-2")),
                    "inserted",
                )
            finally:
                second.close()
            before_stats = len(decode_calls)
            refreshed = store.stats()
            self.assertEqual(
                refreshed["row_count"], expected_rows + 1
            )
            self.assertGreaterEqual(
                len(decode_calls) - before_stats,
                refreshed["row_count"],
            )
            # External tamper is decoded and rejected even with a warm
            # cache; restoring canonical text forces another full check.
            raw = sqlite3.connect(store.path)
            try:
                raw.execute(
                    "UPDATE cold_history SET receipt_code = 'BAD' "
                    "WHERE request_id = 'external-row-2'"
                )
                raw.commit()
            finally:
                raw.close()
            before_stats = len(decode_calls)
            with self.assertRaises(StoreUntrustedError):
                store.stats()
            self.assertGreater(
                len(decode_calls) - before_stats, 0
            )
            raw = sqlite3.connect(store.path)
            try:
                raw.execute(
                    "UPDATE cold_history SET receipt_code = 'OK' "
                    "WHERE request_id = 'external-row-2'"
                )
                raw.commit()
            finally:
                raw.close()
            before_stats = len(decode_calls)
            recovered = store.stats()
            self.assertEqual(
                recovered["row_count"], refreshed["row_count"]
            )
            self.assertGreaterEqual(
                len(decode_calls) - before_stats,
                recovered["row_count"],
            )
            # Read-only existing handle still uses strict RO connection and
            # cannot open/mutate RW.
            ro = SqliteHistoryStore.open_existing(
                store.path, writable=False
            )
            self.stores.append(ro)
            ro_stats = ro.stats()
            self.assertEqual(
                ro_stats["row_count"], recovered["row_count"]
            )
            self.assertIsNone(ro._conn_cache[False]["conn"])
            self.assertIsNotNone(ro._conn_cache[True]["conn"])
            with self.assertRaises(StoreError):
                ro._connect()
            ro.close()
        finally:
            SqliteHistoryStore._decode_raw_row = original_descriptor

if __name__ == "__main__":
    unittest.main()
