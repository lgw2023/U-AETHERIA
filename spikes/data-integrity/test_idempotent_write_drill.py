#!/usr/bin/env python3
"""D22 SQLite 幂等写入受理合成契约测试。"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import idempotent_write_drill as d22  # noqa: E402


def _payload(resource_id: str, title: str = "Synthetic", *, tags: list[str] | None = None) -> dict:
    return {
        "resource_id": resource_id,
        "expected_version": 0,
        "kind": "note",
        "title": title,
        "tags": ["a"] if tags is None else tags,
    }


class IdempotentWriteDrillTests(unittest.TestCase):
    def make_env(self) -> tuple[lc.Workspace, dict]:
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        ws = d22.create_contract_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        anchors = d22.create_workspace_anchors(ws)
        return ws, anchors

    def make_store(self, ws: lc.Workspace, name: str, role: str = "sender") -> dict:
        handle = d22.create_store(ws, name, role=role)
        self.addCleanup(lambda: d22.cleanup_store(handle))
        return handle

    def open_conn(self, handle: dict) -> sqlite3.Connection:
        conn = d22.open_connection(handle)
        self.addCleanup(d22.close_connection, conn)
        return conn

    def context(self) -> dict:
        return d22.make_context("owner-alpha", "principal-alpha", "character-alpha")

    def assert_redacted_result(self, result: dict) -> None:
        text = json.dumps(result, ensure_ascii=False, sort_keys=True)
        for token in (
            "key-",
            "secret",
            "Synthetic",
            "owner-alpha",
            "character-alpha",
            "principal-alpha",
            "/",
            "\\",
        ):
            self.assertNotIn(token, text)

    def test_context_permission_schema_and_canonical_validation(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "validate")
        conn = self.open_conn(handle)
        ctx = self.context()
        base = _payload("note-val")
        # Invalid context shapes/authorization are separated from schema errors.
        cases = [
            ({}, "unauthenticated"),
            ({**ctx, "owner_id": "unknown"}, "unauthenticated"),
            ({**ctx, "principal_id": "principal-beta"}, "unauthenticated"),
            ({**ctx, "character_id": "character-beta"}, "permission_denied"),
            ({**ctx, "permission_active": 1}, "unauthenticated"),
            ({**ctx, "permission_version": True}, "unauthenticated"),
            ({**ctx, "permission_active": False}, "permission_denied"),
            ({**ctx, "allowed_operation_scopes": ["character:character-alpha-2:resource_write"]}, "permission_denied"),
            ({**ctx, "allowed_operation_scopes": []}, "unauthenticated"),
        ]
        for bad_ctx, code in cases:
            res = d22.accept_write(
                handle, conn, bad_ctx,
                idempotency_key="demo-001",
                request_id="req-val-1",
                operation="create_resource",
                payload=base,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["code"], code)
            self.assert_redacted_result(res)
        invalid_payloads = [
            {**base, "owner_id": "owner-beta"},
            {**base, "idempotency_key": "key-spoofed"},
            {**base, "request_id": "req-spoofed"},
            {**base, "character_id": "character-beta"},
            {**base, "extra": 1},
            {**base, "title": None},
            {**base, "title": ""},
            {**base, "title": "bad\ncontrol"},
            {**base, "tags": ["a"] * 9},
            {**base, "tags": "a"},
            {**base, "expected_version": True},
            {**base, "expected_version": "0"},
            {**base, "expected_version": 1},
            {**base, "resource_id": "../escape"},
            {**base, "kind": "other"},
            {k: v for k, v in base.items() if k != "tags"},
        ]
        for bad in invalid_payloads:
            res = d22.accept_write(
                handle, conn, ctx,
                idempotency_key="demo-001",
                request_id="req-val-1",
                operation="create_resource",
                payload=bad,
            )
            self.assertFalse(res["ok"])
            self.assertEqual(res["code"], "schema_validation_failed")
            self.assert_redacted_result(res)
        bad_update = [
            {"resource_id": "note-val", "expected_version": 1},
            {"resource_id": "note-val", "expected_version": 0, "title": "x"},
            {"resource_id": "note-val", "expected_version": 1, "title": None},
            {"resource_id": "note-val", "expected_version": True, "title": "x"},
        ]
        for bad in bad_update:
            res = d22.accept_write(
                handle, conn, ctx,
                idempotency_key="demo-001",
                request_id="req-val-1",
                operation="update_resource",
                payload=bad,
            )
            self.assertEqual(res["code"], "schema_validation_failed")
        self.assertEqual(
            d22.accept_write(
                handle, conn, ctx,
                idempotency_key="short",
                request_id="req-val-1",
                operation="create_resource",
                payload=base,
            )["code"],
            "invalid_request",
        )
        self.assertEqual(
            d22.accept_write(
                handle, conn, ctx,
                idempotency_key="demo-001",
                request_id="bad request",
                operation="create_resource",
                payload=base,
            )["code"],
            "invalid_request",
        )
        self.assertEqual(
            d22.accept_write(
                handle, conn, ctx,
                idempotency_key="demo-001",
                request_id="req-val-1",
                operation="unknown_operation",
                payload=base,
            )["code"],
            "invalid_request",
        )
        # Canonical normalization: JSON key order, tags order/dedupe, Unicode NFC.
        raw_json = json.dumps(
            {
                "tags": ["b", "a", "a"],
                "title": "Cafe\u0301",
                "kind": "note",
                "expected_version": 0,
                "resource_id": "note-val",
            }
        )
        created = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="demo-001",
            request_id="req-val-2",
            operation="create_resource",
            payload=raw_json,
        )
        self.assertTrue(created["ok"])
        replay_json = json.dumps(
            {
                "resource_id": "note-val",
                "expected_version": 0,
                "kind": "note",
                "title": "Caf\u00e9",
                "tags": ["a", "b"],
            }
        )
        replay = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="demo-001",
            request_id="req-val-3",
            operation="create_resource",
            payload=replay_json,
        )
        self.assertTrue(replay["ok"] and replay["replayed"])
        self.assertEqual(replay["operation_id"], created["operation_id"])
        row = conn.execute(
            "SELECT title,tags_json FROM synthetic_resources WHERE resource_id=?",
            ("note-val",),
        ).fetchone()
        self.assertEqual(row, ("Caf\u00e9", '["a","b"]'))
        # Update only changes explicit fields and preserves omitted fields.
        updated = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="demo-002",
            request_id="req-val-4",
            operation="update_resource",
            payload={"resource_id": "note-val", "expected_version": 1, "title": "New"},
        )
        self.assertTrue(updated["ok"])
        row = conn.execute(
            "SELECT title,tags_json,version FROM synthetic_resources WHERE resource_id=?",
            ("note-val",),
        ).fetchone()
        self.assertEqual(row, ("New", '["a","b"]', 2))
        # Non-canonical/duplicate JSON keys and NaN rejected.
        for bad_json in (
            '{"resource_id":"note-val","resource_id":"note-val"}',
            '{"resource_id":"note-val","title":NaN}',
            "not json",
        ):
            res = d22.accept_write(
                handle, conn, ctx,
                idempotency_key="demo-003",
                request_id="req-val-5",
                operation="create_resource",
                payload=bad_json,
            )
            self.assertEqual(res["code"], "schema_validation_failed")
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_idempotency_replay_conflicts_version_and_permission_recheck(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "replay")
        conn = self.open_conn(handle)
        ctx = self.context()
        p1 = _payload("note-rep", "Original")
        created = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-replay-0001",
            request_id="req-1",
            operation="create_resource",
            payload=p1,
        )
        self.assertTrue(created["ok"] and created["created"])
        self.assertEqual(created["operation_status"], "accepted")
        replay = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-replay-0001",
            request_id="req-2",
            operation="create_resource",
            payload=p1,
        )
        self.assertTrue(replay["ok"] and replay["replayed"])
        self.assertEqual(replay["operation_id"], created["operation_id"])
        self.assertEqual(replay["resource_version"], 1)
        update_payload = {
            "resource_id": "note-rep",
            "expected_version": 1,
            "title": "Updated",
            "tags": ["x", "y"],
        }
        updated = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-update-0001",
            request_id="req-3",
            operation="update_resource",
            payload=update_payload,
        )
        self.assertTrue(updated["ok"])
        self.assertEqual(updated["resource_version"], 2)
        # Replay original create key after version advanced: original op + current state.
        replay_advanced = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-replay-0001",
            request_id="req-4",
            operation="create_resource",
            payload=p1,
        )
        self.assertTrue(
            replay_advanced["ok"]
            and replay_advanced["replayed"]
            and replay_advanced["operation_id"] == created["operation_id"]
            and replay_advanced["resource_version"] == 2
        )
        replay_update = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-update-0001",
            request_id="req-5",
            operation="update_resource",
            payload={**update_payload, "tags": ["y", "x"]},
        )
        self.assertTrue(replay_update["ok"] and replay_update["replayed"])
        self.assertEqual(replay_update["operation_id"], updated["operation_id"])
        self.assertEqual(replay_update["resource_version"], 2)
        # Same key different payload is always idempotency_conflict (not version_conflict).
        idem1 = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-replay-0001",
            request_id="req-6",
            operation="create_resource",
            payload=_payload("note-rep", "Changed"),
        )
        self.assertEqual((idem1["code"], idem1["http_status"]), ("idempotency_conflict", 409))
        idem2 = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-update-0001",
            request_id="req-7",
            operation="update_resource",
            payload={**update_payload, "title": "Other"},
        )
        self.assertEqual(idem2["code"], "idempotency_conflict")
        # New key with stale expected_version or missing resource -> version_conflict.
        stale = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-stale-00001",
            request_id="req-8",
            operation="update_resource",
            payload={"resource_id": "note-rep", "expected_version": 1, "title": "Stale"},
        )
        self.assertEqual((stale["code"], stale["http_status"]), ("version_conflict", 409))
        missing = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-missing-0001",
            request_id="req-9",
            operation="update_resource",
            payload={"resource_id": "note-none", "expected_version": 1, "title": "X"},
        )
        self.assertEqual(missing["code"], "version_conflict")
        counts = d22.table_counts(handle, conn)
        self.assertEqual(counts, {
            "synthetic_resources": 1,
            "operations": 2,
            "idempotency_ledger": 2,
            "outbox_events": 2,
        })
        # Authorization rechecked on replay: revoked context denied, state unchanged.
        revoked = {**ctx, "permission_active": False}
        denied = d22.accept_write(
            handle, conn, revoked,
            idempotency_key="key-replay-0001",
            request_id="req-10",
            operation="create_resource",
            payload=p1,
        )
        self.assertEqual(denied["code"], "permission_denied")
        wrong_scope = {**ctx, "allowed_operation_scopes": [d22.operation_scope_for("character-alpha-2")]}
        denied2 = d22.accept_write(
            handle, conn, wrong_scope,
            idempotency_key="key-replay-0001",
            request_id="req-11",
            operation="create_resource",
            payload=p1,
        )
        self.assertEqual(denied2["code"], "permission_denied")
        self.assertEqual(d22.table_counts(handle, conn), counts)
        # Operation query validates owner/principal/character scope and auth.
        queried = d22.get_operation(handle, conn, ctx, created["operation_id"])
        self.assertTrue(queried["ok"])
        self.assertEqual(queried["operation_status"], "accepted")
        self.assertEqual(queried["resource_version"], 2)
        wrong_ctx = d22.make_context("owner-beta", "principal-beta", "character-beta")
        self.assertEqual(
            d22.get_operation(handle, conn, wrong_ctx, created["operation_id"])["code"],
            "not_found",
        )
        self.assertEqual(
            d22.get_operation(handle, conn, revoked, created["operation_id"])["code"],
            "permission_denied",
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_scope_isolation_key_digest_only_and_request_id_not_key(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "scope")
        conn = self.open_conn(handle)
        ctxs = [
            self.context(),
            d22.make_context("owner-alpha", "principal-alpha-2", "character-alpha"),
            d22.make_context("owner-alpha", "principal-alpha", "character-alpha-2"),
            d22.make_context("owner-beta", "principal-beta", "character-beta"),
        ]
        key = "key-shared-scope-01"
        results = []
        for idx, ctx in enumerate(ctxs):
            res = d22.accept_write(
                handle, conn, ctx,
                idempotency_key=key,
                request_id="req-shared-id",
                operation="create_resource",
                payload=_payload(f"scope-{idx}"),
            )
            self.assertTrue(res["ok"] and res["created"])
            results.append(res)
        self.assertEqual(len({r["operation_id"] for r in results}), 4)
        counts = d22.table_counts(handle, conn)
        self.assertEqual(counts, {
            "synthetic_resources": 4,
            "operations": 4,
            "idempotency_ledger": 4,
            "outbox_events": 4,
        })
        # request_id is not the key: same request_id with different key creates a new op;
        # same key with another request_id replays.
        new_res = d22.accept_write(
            handle, conn, ctxs[0],
            idempotency_key="key-other-request-02",
            request_id="req-shared-id",
            operation="create_resource",
            payload=_payload("scope-other"),
        )
        self.assertTrue(new_res["ok"] and new_res["created"])
        self.assertNotEqual(new_res["operation_id"], results[0]["operation_id"])
        replay = d22.accept_write(
            handle, conn, ctxs[0],
            idempotency_key=key,
            request_id="req-different-id",
            operation="create_resource",
            payload=_payload("scope-0"),
        )
        self.assertTrue(replay["ok"] and replay["replayed"])
        self.assertEqual(replay["operation_id"], results[0]["operation_id"])
        self.assertEqual(d22.table_counts(handle, conn)["operations"], 5)
        # Ledger persists key_digest only; key_digest is SHA-256; raw key absent from DB.
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        cols = [r[1] for r in conn.execute("PRAGMA table_info(idempotency_ledger)").fetchall()]
        self.assertIn("key_digest", cols)
        self.assertNotIn("key", cols)
        self.assertNotIn("idempotency_key", cols)
        row = conn.execute(
            "SELECT key_digest,payload_hash,operation_scope FROM idempotency_ledger "
            "WHERE owner_id=? AND principal_id=? AND operation_scope=?",
            (ctxs[0]["owner_id"], ctxs[0]["principal_id"], d22.operation_scope_for(ctxs[0]["character_id"])),
        ).fetchone()
        self.assertEqual(row[0], digest)
        self.assertNotIn(key.encode("utf-8"), handle["path"].read_bytes())
        self.assertNotIn("req-shared-id", handle["path"].read_bytes().decode("latin1"))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_fault_injection_rolls_back_all_tables_and_sanitizes(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "fault")
        conn = self.open_conn(handle)
        ctx = self.context()
        stages = (
            "after_begin",
            "after_resource_write",
            "after_operation_write",
            "after_ledger_write",
            "after_outbox_write",
            "before_commit",
        )
        for idx, target in enumerate(stages):
            payload = _payload(f"fault-{idx}")

            def hook(stage: str, target: str = target) -> None:
                if stage == target:
                    raise RuntimeError("secret /private/path 123456")

            with self.assertRaises(d22.ContractSafetyError) as caught:
                d22.accept_write(
                    handle, conn, ctx,
                    idempotency_key=f"key-fault-{idx:04d}",
                    request_id=f"req-fault-{idx}",
                    operation="create_resource",
                    payload=payload,
                    fault_hook=hook,
                )
            self.assertFalse(conn.in_transaction)
            self.assertNotIn("secret", str(caught.exception))
            self.assertNotIn("/", str(caught.exception))
            self.assertEqual(
                d22.table_counts(handle, conn),
                {
                    "synthetic_resources": 0,
                    "operations": 0,
                    "idempotency_ledger": 0,
                    "outbox_events": 0,
                },
            )
        # Retry after rollback succeeds once.
        ok = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-fault-0000",
            request_id="req-retry",
            operation="create_resource",
            payload=_payload("fault-0"),
        )
        self.assertTrue(ok["ok"] and ok["created"])
        self.assertEqual(d22.table_counts(handle, conn), {
            "synthetic_resources": 1,
            "operations": 1,
            "idempotency_ledger": 1,
            "outbox_events": 1,
        })
        # after_commit failure simulates lost response with committed state retained.
        with self.assertRaises(d22.ContractSafetyError):
            d22.accept_write(
                handle, conn, ctx,
                idempotency_key="key-commit-0001",
                request_id="req-commit",
                operation="create_resource",
                payload=_payload("fault-commit"),
                fault_hook=lambda stage: (_ for _ in ()).throw(
                    RuntimeError("secret lost")
                ) if stage == "after_commit" else None,
            )
        replay = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-commit-0001",
            request_id="req-commit-2",
            operation="create_resource",
            payload=_payload("fault-commit"),
        )
        self.assertTrue(replay["ok"] and replay["replayed"])
        self.assertEqual(d22.table_counts(handle, conn)["outbox_events"], 2)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_response_lost_reopen_retry_and_replay_after_version_advance(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "reopen")
        conn = self.open_conn(handle)
        ctx = self.context()
        p1 = _payload("note-open")
        first = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-reopen-0001",
            request_id="req-open-1",
            operation="create_resource",
            payload=p1,
        )
        self.assertTrue(first["ok"] and first["created"])
        # Simulate response loss after commit: close without using returned result.
        d22.close_connection(conn)
        conn = self.open_conn(handle)
        retry = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-reopen-0001",
            request_id="req-open-2",
            operation="create_resource",
            payload=p1,
        )
        self.assertTrue(retry["ok"] and retry["replayed"])
        self.assertEqual(retry["operation_id"], first["operation_id"])
        self.assertEqual(retry["resource_version"], 1)
        update = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-reopen-0002",
            request_id="req-open-3",
            operation="update_resource",
            payload={"resource_id": "note-open", "expected_version": 1, "title": "V2"},
        )
        self.assertTrue(update["ok"])
        d22.close_connection(conn)
        conn = self.open_conn(handle)
        replay = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-reopen-0001",
            request_id="req-open-4",
            operation="create_resource",
            payload=p1,
        )
        self.assertTrue(replay["ok"] and replay["replayed"])
        self.assertEqual(replay["operation_id"], first["operation_id"])
        self.assertEqual(replay["resource_version"], 2)
        counts = d22.table_counts(handle, conn)
        self.assertEqual(counts, {
            "synthetic_resources": 1,
            "operations": 2,
            "idempotency_ledger": 2,
            "outbox_events": 2,
        })
        # No residual lock.
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("ROLLBACK")
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_real_concurrent_same_key_same_and_different_payload(self) -> None:
        ws, _anchors = self.make_env()
        handle = self.make_store(ws, "race")
        ctx = self.context()

        def race(
            key: str, operation: str, payloads: tuple[dict, dict]
        ) -> tuple[dict, dict]:
            barrier = threading.Barrier(2)
            results: list[dict | None] = [None, None]
            errors: list[BaseException | None] = [None, None]

            def worker(idx: int) -> None:
                conn = None
                try:
                    conn = d22.open_connection(handle)
                    barrier.wait(timeout=5.0)
                    results[idx] = d22.accept_write(
                        handle, conn, ctx,
                        idempotency_key=key,
                        request_id=f"req-race-{idx}",
                        operation=operation,
                        payload=payloads[idx],
                    )
                except BaseException as exc:  # noqa: BLE001
                    errors[idx] = exc
                finally:
                    d22.close_connection(conn)

            threads = [threading.Thread(target=worker, args=(i,)) for i in (0, 1)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=8.0)
            self.assertFalse(any(thread.is_alive() for thread in threads))
            self.assertEqual(errors, [None, None])
            self.assertTrue(results[0] is not None and results[1] is not None)
            return results[0], results[1]  # type: ignore[return-value]

        # Same payload same key: one create, one replay, same operation.
        a, b = race(
            "key-race-same-01", "create_resource",
            (_payload("race-same"), _payload("race-same")),
        )
        self.assertTrue(a["ok"] and b["ok"])
        self.assertEqual(a["operation_id"], b["operation_id"])
        self.assertEqual(int(a["created"]) + int(b["created"]), 1)
        self.assertEqual(int(a["replayed"]) + int(b["replayed"]), 1)
        # Different payload same key: one success, one idempotency_conflict.
        c, d = race(
            "key-race-diff-01", "create_resource",
            (_payload("race-diff", "A"), _payload("race-diff", "B")),
        )
        self.assertEqual(int(c["ok"]) + int(d["ok"]), 1)
        self.assertEqual(
            int(c["code"] == "idempotency_conflict")
            + int(d["code"] == "idempotency_conflict"),
            1,
        )
        # Different payload update race: one update succeeds, one conflict, one version step.
        conn = self.open_conn(handle)
        seed = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-race-seed-01",
            request_id="req-race-seed",
            operation="create_resource",
            payload=_payload("race-update"),
        )
        self.assertTrue(seed["ok"])
        update_seed = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-race-seed-02",
            request_id="req-race-seed2",
            operation="update_resource",
            payload={"resource_id": "race-update", "expected_version": 1, "title": "Base"},
        )
        self.assertTrue(update_seed["ok"])
        e, f = race(
            "key-race-upd-01", "update_resource",
            (
                {"resource_id": "race-update", "expected_version": 2, "title": "U1"},
                {"resource_id": "race-update", "expected_version": 2, "title": "U2"},
            ),
        )
        self.assertEqual(int(e["ok"]) + int(f["ok"]), 1)
        self.assertEqual(
            int(e["code"] == "idempotency_conflict")
            + int(f["code"] == "idempotency_conflict"),
            1,
        )
        counts = d22.table_counts(handle, conn)
        self.assertEqual(counts, {
            "synthetic_resources": 3,
            "operations": 5,
            "idempotency_ledger": 5,
            "outbox_events": 5,
        })
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("ROLLBACK")

    def test_workspace_sentinel_cleanup_and_handle_boundaries(self) -> None:
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        sentinel = lc.Workspace.create()
        self.addCleanup(lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None)
        marker = sentinel.work_root / "sentinel-marker.txt"
        marker.write_bytes(b"synthetic-sentinel\n")
        sentinel_snapshot = (
            (sentinel.root / lc.WORKSPACE_MANIFEST_NAME).read_bytes(),
            marker.read_bytes(),
        )
        ws, anchors = self.make_env()
        handle = d22.create_store(ws, "guards", role="sender")
        conn = d22.open_connection(handle)
        ctx = self.context()
        try:
            # Raw path/copied handle/raw connection rejected.
            with self.assertRaises(d22.ContractValidationError):
                d22.guard_store(handle["path"])
            copied = dict(handle)
            copied["name"] = "other"
            with self.assertRaises(d22.ContractSafetyError):
                d22.guard_store(copied)
            raw = sqlite3.connect(str(handle["path"]))
            try:
                with self.assertRaises(d22.ContractSafetyError):
                    d22.accept_write(
                        handle, raw, ctx,
                        idempotency_key="key-raw-000001",
                        request_id="req-raw",
                        operation="create_resource",
                        payload=_payload("raw"),
                    )
            finally:
                raw.close()
            # Sidecar injection rejected and cleanup protects store rather than deleting it.
            wal = Path(str(handle["path"]) + "-wal")
            wal.write_bytes(b"x")
            with self.assertRaises(d22.ContractSafetyError):
                d22.guard_store(handle)
            d22.close_connection(conn)
            conn = None
            self.assertFalse(d22.cleanup_store(handle))
            self.assertTrue(handle["path"].exists())
            wal.unlink()
            # Existing target collision refuses overwrite and preserves sentinel bytes.
            collision = ws.work_root / "sender-collision.sqlite3"
            collision.write_bytes(b"existing-collision")
            with self.assertRaises(d22.ContractSafetyError):
                d22.create_store(ws, "collision", role="sender")
            self.assertEqual(collision.read_bytes(), b"existing-collision")
            self.assertTrue(d22.verify_workspace_anchors(anchors))
            self.assertTrue(d22.cleanup_store(handle))
            self.assertFalse(handle["path"].exists())
            # Full drill with unrelated sentinel workspace must not touch it.
            report = d22.run_idempotent_write_drill()
            d22.validate_idempotent_write_report(report)
            self.assertEqual(report["status"], "ok")
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(marker.read_bytes(), b"synthetic-sentinel\n")
            self.assertEqual(
                (sentinel.root / lc.WORKSPACE_MANIFEST_NAME).read_bytes(),
                sentinel_snapshot[0],
            )
            # Exception path: failing scenario cannot alter/delete sentinel or leak error.
            with mock.patch.object(
                d22, "_scenario_replay_version_scope",
                side_effect=RuntimeError("secret /private/path 777"),
            ):
                failed = d22.run_idempotent_write_drill()
            d22.validate_idempotent_write_report(failed)
            self.assertEqual(failed["status"], "failed")
            self.assertNotIn("secret", json.dumps(failed))
            self.assertNotIn("/private/path", json.dumps(failed))
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(marker.read_bytes(), b"synthetic-sentinel\n")
            self.assertEqual(
                (sentinel.root / lc.WORKSPACE_MANIFEST_NAME).read_bytes(),
                sentinel_snapshot[0],
            )
            # Own anchors/anchors not removed by store cleanup; workspace removed by cleanup.
            self.assertTrue(d22.verify_workspace_anchors(anchors))
        finally:
            d22.close_connection(conn)
            if handle["token"] in d22._STORE_REGISTRY:
                try:
                    d22.cleanup_store(handle)
                except Exception:
                    pass
            if os.path.lexists(collision_path := ws.work_root / "sender-collision.sqlite3"):
                collision_path.unlink()

    def test_report_validator_strict_types_values_limits_and_tampering(self) -> None:
        report = d22.run_idempotent_write_drill()
        d22.validate_idempotent_write_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["limits"], list(d22.FIXED_LIMITS))
        self.assertEqual(set(report["scenarios"]), set(d22.SCENARIO_NAMES))
        tamper_cases = []
        bad = copy.deepcopy(report)
        bad["format"] = "x"
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["format_version"] = 2
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["format_version"] = True
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["synthetic_only"] = False
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["limits"] = list(d22.FIXED_LIMITS) + ["extra"]
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["limits"] = list(reversed(d22.FIXED_LIMITS))
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["cleanup"]["workspace_removed"] = False
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["cleanup"]["cleanup_scope"] = "all_runtime"
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["scenarios"].pop(d22.SCENARIO_NAMES[0])
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        name = d22.SCENARIO_NAMES[0]
        bad["scenarios"][name]["passed"] = 1
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        key = d22.SCENARIO_SUMMARY_KEYS[name][0]
        bad["scenarios"][name]["summary"][key] = True
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["scenarios"][name]["summary"][key] = -1
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["scenarios"][name]["summary"][key] = 0
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["scenarios"][name]["summary"]["extra"] = 0
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        check_key = d22.SCENARIO_CHECKS[name][0]
        bad["scenarios"][name]["checks"][check_key] = 1
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["scenarios"][name]["checks"][check_key] = False
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["scenarios"][name]["checks"].pop(check_key)
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["redaction_policy"] = "raw"
        tamper_cases.append(bad)
        bad = copy.deepcopy(report)
        bad["duration_ms"] = float("nan")
        tamper_cases.append(bad)
        for candidate in tamper_cases:
            with self.assertRaises(d22.ContractValidationError):
                d22.validate_idempotent_write_report(candidate)
        failure = d22._failure_report(RuntimeError("secret"))
        d22.validate_idempotent_write_report(failure)
        self.assertEqual(failure["status"], "failed")
        for name in d22.SCENARIO_NAMES:
            summary = failure["scenarios"][name]["summary"]
            self.assertEqual(set(summary), set(d22.SCENARIO_SUMMARY_KEYS[name]))
            self.assertTrue(all(type(summary[k]) is int for k in summary))
        bad_failure = copy.deepcopy(failure)
        bad_failure["scenarios"][d22.SCENARIO_NAMES[0]]["summary"][
            d22.SCENARIO_SUMMARY_KEYS[d22.SCENARIO_NAMES[0]][0]
        ] = False
        with self.assertRaises(d22.ContractValidationError):
            d22.validate_idempotent_write_report(bad_failure)

    def test_cli_drill_json_redaction_and_invalid_args(self) -> None:
        script = str(HERE / "idempotent_write_drill.py")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run(
            [sys.executable, "-B", "-W", "error", script, "drill"],
            capture_output=True, text=True, timeout=120, env=env,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, "")
        report = json.loads(run.stdout)
        d22.validate_idempotent_write_report(report)
        self.assertEqual(report["status"], "ok")
        for token in (
            "key-", "owner-alpha", "principal-alpha", "character-alpha",
            "note-", "Synthetic", "SELECT ", "sqlite", "/", "\\",
        ):
            self.assertNotIn(token, run.stdout)
        # `test` entry is covered by data_integrity targeted runs to avoid recursive CLI tests.
        for args in (
            ["unknown", "secret-token", "/private/path"],
            ["drill", "--bogus", "secret-token"],
            ["dri", "secret-token"],
            ["drill", "/private/path"],
        ):
            bad = subprocess.run(
                [sys.executable, "-B", "-W", "error", script, *args],
                capture_output=True, text=True, timeout=30, env=env,
            )
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(bad.stderr, "")
            self.assertNotIn("secret-token", bad.stdout)
            self.assertNotIn("/private/path", bad.stdout)
            failure_report = json.loads(bad.stdout)
            d22.validate_idempotent_write_report(failure_report)
            self.assertEqual(failure_report["status"], "failed")

    def test_non_idle_transaction_guard_preserves_caller_work_and_role_mismatch(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "idle")
        conn = self.open_conn(handle)
        ctx = self.context()
        # Caller-owned transaction with uncommitted sentinel row.
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO synthetic_resources(owner_id,character_id,resource_id,"
            "kind,title,tags_json,version,state,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                "owner-alpha", "character-alpha", "sentinel-row", "note",
                "Sentinel", "[]", 1, "active", cd.utc_now(),
            ),
        )
        with self.assertRaises(d22.ContractSafetyError) as caught:
            d22._begin_immediate_bounded(conn)
        self.assertNotIn("sentinel", str(caught.exception))
        self.assertTrue(conn.in_transaction)
        with self.assertRaises(d22.ContractSafetyError):
            d22.accept_write(
                handle, conn, ctx,
                idempotency_key="key-idle-000001",
                request_id="req-idle",
                operation="create_resource",
                payload=_payload("note-idle"),
            )
        self.assertTrue(conn.in_transaction)
        with self.assertRaises(d22.ContractSafetyError):
            d22.get_operation(handle, conn, ctx, "op-" + "0" * 32)
        self.assertTrue(conn.in_transaction)
        sentinel = conn.execute(
            "SELECT resource_id FROM synthetic_resources WHERE resource_id=?",
            ("sentinel-row",),
        ).fetchone()
        self.assertEqual(sentinel, ("sentinel-row",))
        # Role mismatch rejected without starting/rollbacking any transaction.
        receiver = self.make_store(ws, "recv", role="receiver")
        rconn = self.open_conn(receiver)
        with self.assertRaises(d22.ContractValidationError):
            d22.accept_write(
                receiver, rconn, ctx,
                idempotency_key="key-role-000001",
                request_id="req-role",
                operation="create_resource",
                payload=_payload("note-role"),
            )
        with self.assertRaises(d22.ContractValidationError):
            d22.get_operation(receiver, rconn, ctx, "op-" + "0" * 32)
        self.assertFalse(rconn.in_transaction)
        # Caller can finish own transaction and sentinel persists.
        conn.execute("COMMIT")
        self.assertFalse(conn.in_transaction)
        ok = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-idle-000001",
            request_id="req-idle",
            operation="create_resource",
            payload=_payload("note-idle"),
        )
        self.assertTrue(ok["ok"] and ok["created"])
        counts = d22.table_counts(handle, conn)
        self.assertEqual(counts["synthetic_resources"], 2)
        self.assertEqual(counts["operations"], 1)
        self.assertEqual(counts["outbox_events"], 1)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_get_operation_http200_and_replay_ledger_operation_consistency(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "ledger")
        conn = self.open_conn(handle)
        ctx = self.context()
        payload = _payload("note-ledger")
        created = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-ledger-0001",
            request_id="req-ledger-1",
            operation="create_resource",
            payload=payload,
        )
        self.assertTrue(created["ok"] and created["created"])
        self.assertEqual(created["http_status"], 201)
        queried = d22.get_operation(handle, conn, ctx, created["operation_id"])
        self.assertTrue(queried["ok"])
        self.assertEqual(queried["http_status"], 200)
        self.assertFalse(queried["created"])
        self.assertFalse(queried["replayed"])
        self.assertEqual(queried["operation_id"], created["operation_id"])
        replay = d22.accept_write(
            handle, conn, ctx,
            idempotency_key="key-ledger-0001",
            request_id="req-ledger-2",
            operation="create_resource",
            payload=payload,
        )
        self.assertTrue(replay["ok"] and replay["replayed"])
        self.assertEqual(replay["http_status"], 200)
        op_id = created["operation_id"]
        # Tampering operation principal/scope/resource or ledger resource must be
        # rejected on replay/query (fixed sanitized error, never cross-domain).
        tamper_cases = [
            ("operations", "principal_id", "principal-alpha-2", True),
            ("operations", "operation_scope", d22.operation_scope_for("character-alpha-2"), True),
            ("operations", "resource_id", "note-other", True),
            ("operations", "payload_hash", "0" * 64, True),
            ("idempotency_ledger", "resource_id", "note-other", True),
            ("idempotency_ledger", "owner_id", "owner-beta", False),
            ("idempotency_ledger", "principal_id", "principal-alpha-2", False),
            ("idempotency_ledger", "operation_scope", d22.operation_scope_for("character-alpha-2"), False),
        ]
        before = d22.table_counts(handle, conn)
        for table, column, value, expect_raise in tamper_cases:
            with self.subTest(table=table, column=column):
                original = conn.execute(
                    f"SELECT {column} FROM {table} WHERE operation_id=?",
                    (op_id,),
                ).fetchone()[0]
                conn.execute(
                    f"UPDATE {table} SET {column}=? WHERE operation_id=?",
                    (value, op_id),
                )
                try:
                    if expect_raise:
                        with self.assertRaises(d22.ContractSafetyError) as caught:
                            d22.accept_write(
                                handle, conn, ctx,
                                idempotency_key="key-ledger-0001",
                                request_id="req-ledger-replay",
                                operation="create_resource",
                                payload=payload,
                            )
                        text = str(caught.exception)
                        self.assertNotIn("owner-beta", text)
                        self.assertNotIn("note-other", text)
                        self.assertNotIn("principal-alpha-2", text)
                    else:
                        safe = d22.accept_write(
                            handle, conn, ctx,
                            idempotency_key="key-ledger-0001",
                            request_id="req-ledger-replay",
                            operation="create_resource",
                            payload=payload,
                        )
                        self.assertFalse(safe["ok"])
                        self.assertEqual(safe["code"], "version_conflict")
                        self.assertEqual(d22.table_counts(handle, conn), before)
                    if table == "operations" and column in ("principal_id", "operation_scope"):
                        bad_query = d22.get_operation(handle, conn, ctx, op_id)
                        self.assertFalse(bad_query["ok"])
                        self.assertIn(bad_query["code"], ("not_found", "permission_denied"))
                    else:
                        with self.assertRaises(d22.ContractSafetyError):
                            d22.get_operation(handle, conn, ctx, op_id)
                finally:
                    conn.execute(
                        f"UPDATE {table} SET {column}=? WHERE operation_id=?",
                        (original, op_id),
                    )
        restored = d22.get_operation(handle, conn, ctx, op_id)
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["http_status"], 200)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_deep_json_recursion_and_lone_surrogate_rejected(self) -> None:
        ws, anchors = self.make_env()
        handle = self.make_store(ws, "encoding")
        conn = self.open_conn(handle)
        ctx = self.context()
        deep_json = '{"a":' * 1500 + "1" + "}" * 1500
        bad_payloads = [
            deep_json,
            "[" * 2000 + "0" + "]" * 2000,
            '{"resource_id":"note-sur","expected_version":0,"kind":"note",'
            '"title":"\\ud800","tags":[]}',
            '{"resource_id":"note-sur","expected_version":0,"kind":"note",'
            '"title":"' + chr(0xD800) + '","tags":[]}',
            _payload("note-sur", chr(0xD800)),
            _payload("note-sur", "ok", tags=[chr(0xDFFF)]),
            b"\xff\xfe\x00",
        ]
        for bad in bad_payloads:
            with self.subTest(kind=type(bad).__name__):
                res = d22.accept_write(
                    handle, conn, ctx,
                    idempotency_key="key-encoding-01",
                    request_id="req-encoding",
                    operation="create_resource",
                    payload=bad,
                )
                self.assertFalse(res["ok"])
                self.assertEqual(res["code"], "schema_validation_failed")
                self.assert_redacted_result(res)
                text = json.dumps(res, ensure_ascii=True)
                self.assertNotIn("\\ud800", text)
                self.assertNotIn("\\udfff", text)
        counts = d22.table_counts(handle, conn)
        self.assertEqual(counts, {
            "synthetic_resources": 0,
            "operations": 0,
            "idempotency_ledger": 0,
            "outbox_events": 0,
        })
        self.assertFalse(conn.in_transaction)
        self.assertTrue(d22.verify_workspace_anchors(anchors))


if __name__ == "__main__":
    unittest.main()
