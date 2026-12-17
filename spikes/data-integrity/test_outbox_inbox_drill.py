#!/usr/bin/env python3
"""D23 合成 Outbox/Inbox 可靠交接与未知对账测试。"""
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
import outbox_inbox_drill as d23  # noqa: E402


class OutboxInboxDrillTests(unittest.TestCase):
    def make_env(self) -> tuple[lc.Workspace, dict, dict]:
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        ws = d22.create_contract_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        anchors = d22.create_workspace_anchors(ws)
        sender = d22.create_store(ws, "sender", role="sender")
        receiver = d22.create_store(ws, "receiver", role="receiver")
        self.addCleanup(lambda: d22.cleanup_store(sender))
        self.addCleanup(lambda: d22.cleanup_store(receiver))
        return ws, anchors, {"sender": sender, "receiver": receiver}

    def open_conn(self, handle: dict) -> sqlite3.Connection:
        conn = d22.open_connection(handle)
        self.addCleanup(d22.close_connection, conn)
        return conn

    def ctx(self) -> dict:
        return d22.make_context("owner-alpha", "principal-alpha", "character-alpha")

    def new_event(
        self, sender: dict, sender_conn: sqlite3.Connection, idx: int, title: str = "Synthetic"
    ) -> tuple[dict, dict]:
        write, env = d23._new_pending_event(
            sender["ws"], sender, sender_conn,
            key=f"key-d23-test-{idx:02d}",
            request_id=f"req-d23-test-{idx}",
            resource_id=f"note-test-{idx}",
            title=title,
        )
        return write, env

    def test_receiver_dedup_conflict_scope_and_atomic_rollback(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        write1, env1 = self.new_event(sender, sconn, 1)
        first = d23.receive_delivery(receiver, rconn, env1)
        self.assertTrue(first["applied"] and not first["duplicate"])
        receipt = first["receipt"]
        self.assertTrue(d23._validate_receipt(receipt, env1))
        dup = d23.receive_delivery(receiver, rconn, env1)
        self.assertTrue(dup["ok"] and dup["duplicate"] and not dup["applied"])
        self.assertEqual(dup["receipt"]["effect_id"], receipt["effect_id"])
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # Same event or operation with different content/identity is conflict.
        alt_payload = json.dumps(
            {"operation": "create_resource", "payload": {
                "resource_id": env1["resource_id"], "expected_version": 0,
                "kind": "note", "title": "Changed", "tags": ["a"],
            }},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        )
        bad_event = {**env1, "payload_json": alt_payload,
                     "payload_hash": __import__("hashlib").sha256(alt_payload.encode()).hexdigest()}
        self.assertEqual(
            d23.receive_delivery(receiver, rconn, bad_event)["code"], "event_conflict"
        )
        bad_op = {**env1, "event_id": "evt-" + "0" * 32}
        self.assertEqual(
            d23.receive_delivery(receiver, rconn, bad_op)["code"], "event_conflict"
        )
        # Cross-owner authority and cross-scope collision are rejected without effect.
        cross_owner = {
            **env1,
            "event_id": "evt-" + "1" * 32,
            "owner_id": "owner-beta",
            "character_id": "character-beta",
            "operation_scope": d22.operation_scope_for("character-beta"),
        }
        self.assertEqual(
            d23.receive_delivery(receiver, rconn, cross_owner)["code"], "scope_conflict"
        )
        cross_scope = {
            **env1,
            "owner_id": "owner-alpha",
            "character_id": "character-alpha-2",
            "operation_scope": d22.operation_scope_for("character-alpha-2"),
        }
        self.assertEqual(
            d23.receive_delivery(receiver, rconn, cross_scope)["code"], "scope_conflict"
        )
        bad_hash = {**env1, "payload_hash": "0" * 64}
        self.assertEqual(
            d23.receive_delivery(receiver, rconn, bad_hash)["code"], "schema_validation_failed"
        )
        invalid_env = {**env1, "extra": True}
        self.assertEqual(
            d23.receive_delivery(receiver, rconn, invalid_env)["code"], "schema_validation_failed"
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # Role/bound connection guards.
        with self.assertRaises(d22.ContractSafetyError):
            d23.receive_delivery(sender, rconn, env1)
        with self.assertRaises(d23.DeliveryValidationError):
            d23.receive_delivery(sender, sconn, env1)
        with self.assertRaises(d22.ContractValidationError):
            d23.receive_delivery(receiver["path"], rconn, env1)
        raw = sqlite3.connect(str(receiver["path"]))
        try:
            with self.assertRaises(d22.ContractSafetyError):
                d23.receive_delivery(receiver, raw, env1)
        finally:
            raw.close()
        # Receiver mid-transaction fault rolls back inbox+effect atomically at each stage.
        _, env2 = self.new_event(sender, sconn, 2)
        for stage in (
            "receiver_after_begin",
            "receiver_after_inbox",
            "receiver_after_effect",
            "receiver_before_commit",
        ):
            def hook(at: str, stage: str = stage) -> None:
                if at == stage:
                    raise RuntimeError("secret /private/path 12345")

            with self.assertRaises(d23.DeliverySafetyError) as caught:
                d23.receive_delivery(receiver, rconn, env2, fault_hook=hook)
            self.assertFalse(rconn.in_transaction)
            self.assertNotIn("secret", str(caught.exception))
            self.assertNotIn("/", str(caught.exception))
            self.assertEqual(
                d22.table_counts(receiver, rconn),
                {"inbox_events": 1, "receiver_effects": 1},
            )
        retry = d23.receive_delivery(receiver, rconn, env2)
        self.assertTrue(retry["applied"])
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 2, "receiver_effects": 2},
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_receiver_concurrent_delivery_and_authority_boundaries(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        _, env1 = self.new_event(sender, sconn, 3)
        barrier = threading.Barrier(2)
        outcomes: list[dict | None] = [None, None]
        errors: list[BaseException | None] = [None, None]

        def worker(idx: int) -> None:
            conn = None
            try:
                conn = d22.open_connection(receiver)
                barrier.wait(timeout=5.0)
                outcomes[idx] = d23.receive_delivery(receiver, conn, env1)
            except BaseException as exc:  # noqa: BLE001
                errors[idx] = exc
            finally:
                d22.close_connection(conn)

        threads = [threading.Thread(target=worker, args=(i,)) for i in (0, 1)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=8.0)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(errors, [None, None])
        self.assertTrue(all(o is not None and o["ok"] for o in outcomes))
        self.assertEqual(sum(1 for o in outcomes if o["applied"]), 1)
        self.assertEqual(sum(1 for o in outcomes if o["duplicate"]), 1)
        self.assertEqual(outcomes[0]["receipt"]["effect_id"], outcomes[1]["receipt"]["effect_id"])
        rconn = self.open_conn(receiver)
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # Concurrent different payload for same event id: one applies, other conflict.
        _, env2 = self.new_event(sender, sconn, 4)
        other = json.loads(env2["payload_json"])
        other["payload"]["title"] = "Concurrent Other"
        other_json = json.dumps(
            other, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        other_env = {
            **env2,
            "payload_json": other_json,
            "payload_hash": __import__("hashlib").sha256(
                other_json.encode()
            ).hexdigest(),
        }
        barrier2 = threading.Barrier(2)
        outcomes2: list[dict | None] = [None, None]
        errors2: list[BaseException | None] = [None, None]

        def worker2(idx: int) -> None:
            conn = None
            try:
                conn = d22.open_connection(receiver)
                barrier2.wait(timeout=5.0)
                env = env2 if idx == 0 else other_env
                outcomes2[idx] = d23.receive_delivery(receiver, conn, env)
            except BaseException as exc:  # noqa: BLE001
                errors2[idx] = exc
            finally:
                d22.close_connection(conn)

        t2 = [threading.Thread(target=worker2, args=(i,)) for i in (0, 1)]
        for t in t2:
            t.start()
        for t in t2:
            t.join(timeout=8.0)
        self.assertEqual(errors2, [None, None])
        self.assertEqual(sum(1 for o in outcomes2 if o and o.get("applied")), 1)
        self.assertEqual(
            sum(1 for o in outcomes2 if o and o.get("code") == "event_conflict"), 1
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 2, "receiver_effects": 2},
        )
        rconn.execute("BEGIN IMMEDIATE")
        rconn.execute("ROLLBACK")
        # Sender and receiver transactions are independent: sender outbox still pending.
        self.assertEqual(
            d23._sender_status_counts(sender, sconn),
            {"delivered": 0, "unknown": 0, "pending": 2},
        )
        meta = dict(rconn.execute("SELECT key,value FROM contract_meta").fetchall())
        self.assertEqual(meta["role"], "receiver")
        self.assertEqual(meta["owner_scope"], "synthetic_receiver_owner_alpha_v1")
        smeta = dict(sconn.execute("SELECT key,value FROM contract_meta").fetchall())
        self.assertEqual(smeta["owner_scope"], "synthetic_sender_fixed_scopes_v1")
        with self.assertRaises(d23.DeliveryValidationError):
            d23.deliver_event(
                receiver, rconn, sender, sconn, env1["event_id"]
            )
        with self.assertRaises(d22.ContractSafetyError):
            d22.guard_store({**sender, "role": "sender", "name": "other"})
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_delivery_valid_duplicate_due_and_invalid_receipt(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        ctx = self.ctx()
        write1, env1 = self.new_event(sender, sconn, 5)
        ok = d23.deliver_event(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertTrue(ok["ok"] and ok["delivered"] and not ok["duplicate"])
        self.assertEqual(
            d23._sender_status_counts(sender, sconn),
            {"delivered": 1, "unknown": 0, "pending": 0},
        )
        self.assertEqual(
            d22.get_operation(sender, sconn, ctx, write1["operation_id"])["operation_status"],
            "completed",
        )
        row = d23._sender_outbox_row(sconn, env1["event_id"])
        self.assertTrue(d23._stored_receipt_valid(row, env1))
        dup = d23.deliver_event(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertTrue(dup["ok"] and dup["duplicate"])
        self.assertEqual(
            d23.deliver_due(sender, sconn, receiver, rconn)["attempted"], 0
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # Invalid receipt must not mark sender completed.
        _, env2 = self.new_event(sender, sconn, 6)
        bad = d23.deliver_event(
            sender, sconn, receiver, rconn, env2["event_id"],
            receipt_mutator=lambda r: {**r, "receipt_digest": "0" * 64},
        )
        self.assertEqual(bad["code"], "receipt_invalid")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env2["event_id"])["status"], "unknown"
        )
        self.assertEqual(
            d22.get_operation(sender, sconn, ctx, _op_for(sconn, env2))["operation_status"],
            "unknown",
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn)["receiver_effects"], 2
        )
        rec2 = d23.reconcile_unknown(sender, sconn, receiver, rconn, env2["event_id"])
        self.assertTrue(rec2["ok"] and rec2["reconciled"])
        self.assertEqual(
            d23._sender_outbox_row(sconn, env2["event_id"])["status"], "delivered"
        )
        # Wrong receipt (error/wrong identity) also must not complete.
        _, env3 = self.new_event(sender, sconn, 7)
        wrong = d23.deliver_event(
            sender, sconn, receiver, rconn, env3["event_id"],
            receipt_mutator=lambda r: {**r, "status": "failed", "effect_id": "eff-" + "0" * 32},
        )
        self.assertEqual(wrong["code"], "receipt_invalid")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env3["event_id"])["status"], "unknown"
        )
        rec3 = d23.reconcile_unknown(sender, sconn, receiver, rconn, env3["event_id"])
        self.assertTrue(rec3["ok"])
        # Stored receipt tamper on a delivered event: not treated as valid evidence.
        sconn.execute(
            "UPDATE outbox_events SET receipt_digest=? WHERE event_id=?",
            ("0" * 64, env1["event_id"]),
        )
        tampered = d23.deliver_event(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertEqual(tampered["code"], "evidence_invalid")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "unknown"
        )
        self.assertEqual(
            d22.get_operation(sender, sconn, ctx, write1["operation_id"])["operation_status"],
            "unknown",
        )
        restored = d23.reconcile_unknown(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertTrue(restored["ok"] and restored["reconciled"])
        self.assertEqual(
            d22.get_operation(sender, sconn, ctx, write1["operation_id"])["operation_status"],
            "completed",
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 3, "receiver_effects": 3},
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_receipt_lost_unknown_reconcile_and_new_key_blocked(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        ctx = self.ctx()
        write1, env1 = self.new_event(sender, sconn, 8)

        def lose(stage: str) -> None:
            if stage == "after_receiver_commit":
                raise RuntimeError("secret /private/path 123")

        res = d23.deliver_event(
            sender, sconn, receiver, rconn, env1["event_id"], fault_hook=lose
        )
        self.assertEqual(res["code"], "outcome_unknown")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "unknown"
        )
        self.assertEqual(
            d22.get_operation(sender, sconn, ctx, write1["operation_id"])["operation_status"],
            "unknown",
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # Unknown is not auto-replayed and blocks new-key operation on same resource.
        self.assertEqual(d23.deliver_due(sender, sconn, receiver, rconn)["attempted"], 0)
        again = d23.deliver_event(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertEqual(again["code"], "outcome_unknown")
        new_key = d22.accept_write(
            sender, sconn, ctx,
            idempotency_key="key-d23-block-01",
            request_id="req-block",
            operation="update_resource",
            payload={"resource_id": "note-test-8", "expected_version": 1, "title": "Blocked"},
        )
        self.assertEqual(new_key["code"], "state_conflict")
        counts = d22.table_counts(sender, sconn)
        self.assertEqual(counts, {
            "synthetic_resources": 1, "operations": 1,
            "idempotency_ledger": 1, "outbox_events": 1,
        })
        # Reopen both stores; unknown persists; reconcile uses trusted receiver evidence.
        d22.close_connection(sconn)
        d22.close_connection(rconn)
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "unknown"
        )
        rec = d23.reconcile_unknown(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertTrue(rec["ok"] and rec["reconciled"])
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "delivered"
        )
        self.assertEqual(
            d22.get_operation(sender, sconn, ctx, write1["operation_id"])["operation_status"],
            "completed",
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        rec_again = d23.reconcile_unknown(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertTrue(rec_again["ok"] and rec_again["already_delivered"])
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # After reconciliation new key is allowed; receiver still has one effect.
        allowed = d22.accept_write(
            sender, sconn, ctx,
            idempotency_key="demo-201",
            request_id="req-allowed",
            operation="update_resource",
            payload={"resource_id": "note-test-8", "expected_version": 1, "title": "Allowed"},
        )
        self.assertTrue(allowed["ok"])
        self.assertEqual(allowed["resource_version"], 2)
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_no_evidence_interrupt_evidence_conflict_and_reopen_unresolved(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        ctx = self.ctx()
        write1, env1 = self.new_event(sender, sconn, 9)

        def interrupt(stage: str) -> None:
            if stage == "receiver_after_inbox":
                raise RuntimeError("receiver interrupted")

        res = d23.deliver_event(
            sender, sconn, receiver, rconn, env1["event_id"], fault_hook=interrupt
        )
        self.assertEqual(res["code"], "outcome_unknown")
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 0, "receiver_effects": 0},
        )
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "unknown"
        )
        unresolved = d23.reconcile_unknown(sender, sconn, receiver, rconn, env1["event_id"])
        self.assertEqual(unresolved["code"], "unknown_unresolved")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "unknown"
        )
        self.assertEqual(d23.deliver_due(sender, sconn, receiver, rconn)["attempted"], 0)
        new_key = d22.accept_write(
            sender, sconn, ctx,
            idempotency_key="demo-202",
            request_id="req-unres",
            operation="update_resource",
            payload={"resource_id": "note-test-9", "expected_version": 1, "title": "Nope"},
        )
        self.assertEqual(new_key["code"], "state_conflict")
        # Query original operation requires auth and still reports unknown.
        queried = d22.get_operation(sender, sconn, ctx, write1["operation_id"])
        self.assertEqual(queried["operation_status"], "unknown")
        revoked = {**ctx, "permission_active": False}
        self.assertEqual(
            d22.get_operation(sender, sconn, revoked, write1["operation_id"])["code"],
            "permission_denied",
        )
        wrong = d22.make_context("owner-beta", "principal-beta", "character-beta")
        self.assertEqual(
            d22.get_operation(sender, sconn, wrong, write1["operation_id"])["code"],
            "not_found",
        )
        # Reopen both stores: unresolved stays unknown, no auto effect.
        d22.close_connection(sconn)
        d22.close_connection(rconn)
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        self.assertEqual(
            d23.reconcile_unknown(sender, sconn, receiver, rconn, env1["event_id"])["code"],
            "unknown_unresolved",
        )
        self.assertEqual(d23.deliver_due(sender, sconn, receiver, rconn)["attempted"], 0)
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 0, "receiver_effects": 0},
        )
        # Inconsistent receiver evidence is not trusted to mark completed.
        _, env2 = self.new_event(sender, sconn, 10)
        bad_receipt = d23.deliver_event(
            sender, sconn, receiver, rconn, env2["event_id"],
            receipt_mutator=lambda r: {**r, "receipt_digest": "0" * 64},
        )
        self.assertEqual(bad_receipt["code"], "receipt_invalid")
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        rconn.execute(
            "UPDATE receiver_effects SET payload_hash=? WHERE event_id=?",
            ("0" * 64, env2["event_id"]),
        )
        conflict = d23.reconcile_unknown(sender, sconn, receiver, rconn, env2["event_id"])
        self.assertEqual(conflict["code"], "evidence_conflict")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env2["event_id"])["status"], "unknown"
        )
        self.assertEqual(d23.deliver_due(sender, sconn, receiver, rconn)["attempted"], 0)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_safe_retry_pre_attempt_and_sender_commit_boundaries(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        ctx = self.ctx()
        _, env1 = self.new_event(sender, sconn, 11)

        def not_started(stage: str) -> None:
            if stage == "before_attempt":
                raise RuntimeError("transport not started")

        pre = d23.deliver_event(
            sender, sconn, receiver, rconn, env1["event_id"], fault_hook=not_started
        )
        self.assertEqual(pre["code"], "delivery_retryable")
        self.assertTrue(pre["retryable"])
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "pending"
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 0, "receiver_effects": 0},
        )
        due = d23.deliver_due(sender, sconn, receiver, rconn)
        self.assertEqual(due["delivered"], 1)
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # Sender local write failure rolls back business+ledger+operation+outbox.
        def fail_local(stage: str) -> None:
            if stage == "after_outbox_write":
                raise RuntimeError("secret /private/path 555")

        with self.assertRaises(d22.ContractSafetyError) as caught:
            d22.accept_write(
                sender, sconn, ctx,
                idempotency_key="key-d23-local-fail",
                request_id="req-local-fail",
                operation="create_resource",
                payload={
                    "resource_id": "note-local-fail", "expected_version": 0,
                    "kind": "note", "title": "Local Fail", "tags": ["a"],
                },
                fault_hook=fail_local,
            )
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual(
            d22.table_counts(sender, sconn),
            {
                "synthetic_resources": 1, "operations": 1,
                "idempotency_ledger": 1, "outbox_events": 1,
            },
        )
        # Response lost after sender commit: retry same key replays, delivery once.
        def lose_response(stage: str) -> None:
            if stage == "after_commit":
                raise RuntimeError("secret lost response")

        with self.assertRaises(d22.ContractSafetyError):
            d22.accept_write(
                sender, sconn, ctx,
                idempotency_key="demo-203",
                request_id="req-lost-resp",
                operation="create_resource",
                payload={
                    "resource_id": "note-lost-resp", "expected_version": 0,
                    "kind": "note", "title": "Lost Response", "tags": ["a"],
                },
                fault_hook=lose_response,
            )
        d22.close_connection(sconn)
        sconn = self.open_conn(sender)
        replay = d22.accept_write(
            sender, sconn, ctx,
            idempotency_key="demo-203",
            request_id="req-lost-resp-2",
            operation="create_resource",
            payload={
                "resource_id": "note-lost-resp", "expected_version": 0,
                "kind": "note", "title": "Lost Response", "tags": ["a"],
            },
        )
        self.assertTrue(replay["ok"] and replay["replayed"])
        self.assertEqual(
            d23._sender_status_counts(sender, sconn),
            {"delivered": 1, "unknown": 0, "pending": 1},
        )
        due2 = d23.deliver_due(sender, sconn, receiver, rconn)
        self.assertEqual(due2["delivered"], 1)
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 2, "receiver_effects": 2},
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_workspace_sentinel_cleanup_source_protection_and_exceptions(self) -> None:
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        sentinel = lc.Workspace.create()
        self.addCleanup(lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None)
        marker = sentinel.work_root / "sentinel-marker.txt"
        marker.write_bytes(b"synthetic-sentinel\n")
        manifest_path = sentinel.root / lc.WORKSPACE_MANIFEST_NAME
        sentinel_bytes = (manifest_path.read_bytes(), marker.read_bytes())
        report = d23.run_outbox_inbox_drill()
        d23.validate_outbox_inbox_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(manifest_path.read_bytes(), sentinel_bytes[0])
        self.assertEqual(marker.read_bytes(), sentinel_bytes[1])
        with mock.patch.object(
            d23, "_scenario_receiver_dedup",
            side_effect=RuntimeError("secret /private/path 888"),
        ):
            failed = d23.run_outbox_inbox_drill()
        d23.validate_outbox_inbox_report(failed)
        self.assertEqual(failed["status"], "failed")
        self.assertNotIn("secret", json.dumps(failed))
        self.assertNotIn("/private/path", json.dumps(failed))
        self.assertEqual(manifest_path.read_bytes(), sentinel_bytes[0])
        self.assertEqual(marker.read_bytes(), sentinel_bytes[1])
        # Own store cleanup protects anchors/sentinel/collision and refuses while open/linked.
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        self.assertFalse(d22.cleanup_store(sender))
        self.assertFalse(d22.cleanup_store(receiver))
        self.assertTrue(sender["path"].exists() and receiver["path"].exists())
        d22.close_connection(rconn)
        self.assertTrue(d22.cleanup_store(receiver))
        self.assertTrue(sender["path"].exists())
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        # Sidecar injection protects sender store from cleanup.
        wal = Path(str(sender["path"]) + "-wal")
        wal.write_bytes(b"x")
        self.assertFalse(d22.cleanup_store(sender))
        self.assertTrue(sender["path"].exists())
        wal.unlink()
        d22.close_connection(sconn)
        self.assertTrue(d22.cleanup_store(sender))
        # Existing target collision refused, preserving contents.
        collision = ws.work_root / "receiver-collision.sqlite3"
        collision.write_bytes(b"existing-collision")
        with self.assertRaises(d22.ContractSafetyError):
            d22.create_store(ws, "collision", role="receiver")
        self.assertEqual(collision.read_bytes(), b"existing-collision")
        # Extra local sentinel file untouched by cleanup.
        local_sentinel = ws.work_root / "local-sentinel.txt"
        local_sentinel.write_bytes(b"local-sentinel")
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        self.assertEqual(local_sentinel.read_bytes(), b"local-sentinel")

    def test_report_validator_strict_types_values_limits_and_tampering(self) -> None:
        report = d23.run_outbox_inbox_drill()
        d23.validate_outbox_inbox_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["limits"], list(d23.FIXED_LIMITS))
        tamper_cases = []
        for mutator in (
            lambda r: r.__setitem__("format", "x"),
            lambda r: r.__setitem__("format_version", 2),
            lambda r: r.__setitem__("format_version", True),
            lambda r: r.__setitem__("synthetic_only", False),
            lambda r: r.__setitem__("limits", list(d23.FIXED_LIMITS) + ["extra"]),
            lambda r: r.__setitem__("limits", list(reversed(d23.FIXED_LIMITS))),
            lambda r: r["cleanup"].__setitem__("workspace_removed", False),
            lambda r: r["cleanup"].__setitem__("cleanup_scope", "all"),
            lambda r: r["scenarios"].pop(d23.SCENARIO_NAMES[0]),
            lambda r: r.__setitem__("redaction_policy", "raw"),
            lambda r: r.__setitem__("duration_ms", float("inf")),
        ):
            bad = copy.deepcopy(report)
            mutator(bad)
            tamper_cases.append(bad)
        for idx, name in enumerate(d23.SCENARIO_NAMES):
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["passed"] = 1
            tamper_cases.append(bad)
            key = d23.SCENARIO_SUMMARY_KEYS[name][0]
            for value in (True, -1, 0, "1"):
                bad = copy.deepcopy(report)
                bad["scenarios"][name]["summary"][key] = value
                tamper_cases.append(bad)
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["summary"]["extra"] = 0
            tamper_cases.append(bad)
            check_key = d23.SCENARIO_CHECKS[name][0]
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["checks"][check_key] = 1
            tamper_cases.append(bad)
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["checks"].pop(check_key)
            tamper_cases.append(bad)
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["checks"][check_key] = False
            tamper_cases.append(bad)
        for candidate in tamper_cases:
            with self.assertRaises(d23.DeliveryValidationError):
                d23.validate_outbox_inbox_report(candidate)
        failure = d23._failure_report(RuntimeError("secret"))
        d23.validate_outbox_inbox_report(failure)
        self.assertEqual(failure["status"], "failed")
        for name in d23.SCENARIO_NAMES:
            self.assertTrue(all(type(v) is int for v in failure["scenarios"][name]["summary"].values()))
        bad_failure = copy.deepcopy(failure)
        name = d23.SCENARIO_NAMES[0]
        bad_failure["scenarios"][name]["summary"][d23.SCENARIO_SUMMARY_KEYS[name][0]] = False
        with self.assertRaises(d23.DeliveryValidationError):
            d23.validate_outbox_inbox_report(bad_failure)

    def test_cli_drill_json_redaction_and_invalid_args(self) -> None:
        script = str(HERE / "outbox_inbox_drill.py")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run(
            [sys.executable, "-B", "-W", "error", script, "drill"],
            capture_output=True, text=True, timeout=120, env=env,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, "")
        report = json.loads(run.stdout)
        d23.validate_outbox_inbox_report(report)
        self.assertEqual(report["status"], "ok")
        for token in (
            "key-d23", "owner-alpha", "principal-alpha", "character-alpha",
            "note-", "Synthetic", "SELECT ", "sqlite", "/", "\\",
        ):
            self.assertNotIn(token, run.stdout)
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
            d23.validate_outbox_inbox_report(failure_report)
            self.assertEqual(failure_report["status"], "failed")



    def test_atomic_claim_concurrent_stale_readers_and_receipt_loss(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        ctx = self.ctx()
        orig_receive = d23.receive_delivery
        calls: list[int] = []
        lock = threading.Lock()

        def counting_receive(*args, **kwargs):
            with lock:
                calls.append(1)
            return orig_receive(*args, **kwargs)

        def run_paused(
            event_id: str,
            hook_stage: str,
            *,
            receipt_mutator=None,
        ):
            entered = threading.Event()
            release = threading.Event()
            outcome: list[dict] = []
            errors: list[BaseException] = []

            def hook(stage: str) -> None:
                if stage == hook_stage:
                    entered.set()
                    if not release.wait(timeout=5.0):
                        raise RuntimeError("pause timeout")

            def worker() -> None:
                w_sconn = w_rconn = None
                try:
                    w_sconn = d22.open_connection(sender)
                    w_rconn = d22.open_connection(receiver)
                    outcome.append(
                        d23.deliver_event(
                            sender, w_sconn, receiver, w_rconn,
                            event_id, fault_hook=hook,
                            receipt_mutator=receipt_mutator,
                        )
                    )
                except BaseException as exc:  # noqa: BLE001
                    errors.append(exc)
                finally:
                    d22.close_connection(w_sconn)
                    d22.close_connection(w_rconn)

            thread = threading.Thread(target=worker)
            thread.start()
            self.assertTrue(entered.wait(timeout=5.0))
            return thread, release, outcome, errors

        with mock.patch.object(d23, "receive_delivery", side_effect=counting_receive):
            # Case 1: stale reader pauses before_attempt; competitor completes delivery.
            _, env1 = self.new_event(sender, sconn, 30)
            t1, release1, outcome1, errors1 = run_paused(
                env1["event_id"], "before_attempt"
            )
            b1 = d23.deliver_event(sender, sconn, receiver, rconn, env1["event_id"])
            self.assertTrue(b1["ok"] and b1["delivered"] and not b1["duplicate"])
            release1.set()
            t1.join(timeout=8.0)
            self.assertFalse(t1.is_alive())
            self.assertEqual(errors1, [])
            a1 = outcome1[0]
            self.assertTrue(a1["ok"] and a1["delivered"] and a1["duplicate"])
            row1 = d23._sender_outbox_row(sconn, env1["event_id"])
            self.assertEqual(row1["status"], "delivered")
            self.assertTrue(d23._stored_receipt_valid(row1, env1))
            self.assertEqual(
                d22.get_operation(sender, sconn, ctx, _op_for(sconn, env1))[
                    "operation_status"
                ],
                "completed",
            )
            self.assertEqual(len(calls), 1)

            # Case 2: stale reader pauses before_attempt; competitor loses receipt.
            write2, env2 = self.new_event(sender, sconn, 31)
            t2, release2, outcome2, errors2 = run_paused(
                env2["event_id"], "before_attempt"
            )

            def lose(stage: str) -> None:
                if stage == "after_receiver_commit":
                    raise RuntimeError("receipt lost")

            b2 = d23.deliver_event(
                sender, sconn, receiver, rconn, env2["event_id"], fault_hook=lose
            )
            self.assertEqual(b2["code"], "outcome_unknown")
            self.assertEqual(
                d23._sender_outbox_row(sconn, env2["event_id"])["status"], "unknown"
            )
            self.assertEqual(
                d22.get_operation(sender, sconn, ctx, write2["operation_id"])[
                    "operation_status"
                ],
                "unknown",
            )
            release2.set()
            t2.join(timeout=8.0)
            self.assertFalse(t2.is_alive())
            self.assertEqual(errors2, [])
            a2 = outcome2[0]
            self.assertEqual(a2["code"], "outcome_unknown")
            self.assertEqual(
                d23._sender_outbox_row(sconn, env2["event_id"])["status"], "unknown"
            )
            self.assertEqual(len(calls), 2)

            # Case 3: stale completion paused after receiver commit; competitor
            # reconciles and completes first; stale result cannot downgrade delivered.
            write3, env3 = self.new_event(sender, sconn, 32)
            t3, release3, outcome3, errors3 = run_paused(
                env3["event_id"], "after_receiver_commit"
            )
            b3 = d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env3["event_id"]
            )
            self.assertTrue(b3["ok"] and b3["reconciled"])
            release3.set()
            t3.join(timeout=8.0)
            self.assertFalse(t3.is_alive())
            self.assertEqual(errors3, [])
            a3 = outcome3[0]
            self.assertTrue(a3["ok"] and a3["delivered"] and a3["duplicate"])
            row3 = d23._sender_outbox_row(sconn, env3["event_id"])
            self.assertEqual(row3["status"], "delivered")
            self.assertTrue(d23._stored_receipt_valid(row3, env3))
            self.assertEqual(
                d22.get_operation(sender, sconn, ctx, write3["operation_id"])[
                    "operation_status"
                ],
                "completed",
            )
            self.assertEqual(len(calls), 3)

            # Case 4: stale completion with corrupt receipt pauses; competitor
            # reconciles valid delivered state first; stale invalid result must
            # not overwrite the newer delivered state.
            write4, env4 = self.new_event(sender, sconn, 33)

            def corrupt(receipt: dict) -> dict:
                changed = dict(receipt)
                changed["receipt_digest"] = "0" * 64
                return changed

            t4, release4, outcome4, errors4 = run_paused(
                env4["event_id"], "after_receiver_commit",
                receipt_mutator=corrupt,
            )
            b4 = d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env4["event_id"]
            )
            self.assertTrue(b4["ok"] and b4["reconciled"])
            release4.set()
            t4.join(timeout=8.0)
            self.assertFalse(t4.is_alive())
            self.assertEqual(errors4, [])
            a4 = outcome4[0]
            self.assertEqual(a4["code"], "receipt_invalid")
            row4 = d23._sender_outbox_row(sconn, env4["event_id"])
            self.assertEqual(row4["status"], "delivered")
            self.assertTrue(d23._stored_receipt_valid(row4, env4))
            self.assertEqual(
                d22.get_operation(sender, sconn, ctx, write4["operation_id"])[
                    "operation_status"
                ],
                "completed",
            )
            self.assertEqual(len(calls), 4)
            self.assertEqual(
                d22.table_counts(receiver, rconn),
                {"inbox_events": 4, "receiver_effects": 4},
            )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_receipt_effect_identity_evidence_and_uncommitted_not_visible(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        write1, env1 = self.new_event(sender, sconn, 40)
        expected1 = d23._receiver_effect_id(env1)
        other_effect = "eff-" + ("f" * 32 if expected1 != "eff-" + ("f" * 32) else "e" * 32)

        def forge_other_effect(receipt: dict) -> dict:
            mutated = dict(receipt)
            mutated["effect_id"] = other_effect
            mutated["receipt_digest"] = d23._receipt_body_digest(
                {key: mutated[key] for key in d23.RECEIPT_BODY_FIELDS}
            )
            return mutated

        forged = forge_other_effect(d23._make_receipt(env1, expected1))
        self.assertFalse(d23._validate_receipt(forged, env1))
        bad = d23.deliver_event(
            sender, sconn, receiver, rconn, env1["event_id"],
            receipt_mutator=forge_other_effect,
        )
        self.assertEqual(bad["code"], "receipt_invalid")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "unknown"
        )
        self.assertEqual(
            d22.get_operation(sender, sconn, self.ctx(), write1["operation_id"])[
                "operation_status"
            ],
            "unknown",
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        rec1 = d23.reconcile_unknown(
            sender, sconn, receiver, rconn, env1["event_id"]
        )
        self.assertTrue(rec1["ok"] and rec1["reconciled"])
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "delivered"
        )
        # Validly self-consistent receipt with no committed receiver evidence.
        write2, env2 = self.new_event(sender, sconn, 41)
        expected2 = d23._receiver_effect_id(env2)
        fake_receipt = d23._make_receipt(env2, expected2)
        fake = {
            "ok": True,
            "code": "ok",
            "http_status": 201,
            "retryable": False,
            "applied": True,
            "duplicate": False,
            "receipt": fake_receipt,
        }
        with mock.patch.object(d23, "receive_delivery", return_value=fake):
            no_evidence = d23.deliver_event(
                sender, sconn, receiver, rconn, env2["event_id"]
            )
        self.assertEqual(no_evidence["code"], "receipt_invalid")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env2["event_id"])["status"], "unknown"
        )
        self.assertEqual(
            d22.get_operation(sender, sconn, self.ctx(), write2["operation_id"])[
                "operation_status"
            ],
            "unknown",
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        # Caller-owned uncommitted receiver transaction must not be read as
        # committed evidence nor rollbacked by reconciliation.
        rconn_tx = self.open_conn(receiver)
        rconn_tx.execute("BEGIN IMMEDIATE")
        now = cd.utc_now()
        rconn_tx.execute(
            "INSERT INTO inbox_events(event_id,operation_id,owner_id,character_id,"
            "operation_scope,resource_id,event_type,payload_hash,payload_json,"
            "effect_id,status,received_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                env2["event_id"],
                env2["operation_id"],
                env2["owner_id"],
                env2["character_id"],
                env2["operation_scope"],
                env2["resource_id"],
                env2["event_type"],
                env2["payload_hash"],
                env2["payload_json"],
                expected2,
                "applied",
                now,
            ),
        )
        rconn_tx.execute(
            "INSERT INTO receiver_effects(effect_id,event_id,operation_id,owner_id,"
            "character_id,operation_scope,resource_id,payload_hash,effect_value_json,"
            "applied_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                expected2,
                env2["event_id"],
                env2["operation_id"],
                env2["owner_id"],
                env2["character_id"],
                env2["operation_scope"],
                env2["resource_id"],
                env2["payload_hash"],
                env2["payload_json"],
                now,
            ),
        )
        self.assertEqual(
            rconn_tx.execute("SELECT COUNT(*) FROM receiver_effects").fetchone()[0], 2
        )
        unresolved = d23.reconcile_unknown(
            sender, sconn, receiver, rconn, env2["event_id"]
        )
        self.assertEqual(unresolved["code"], "unknown_unresolved")
        self.assertTrue(rconn_tx.in_transaction)
        self.assertEqual(
            d23._sender_outbox_row(sconn, env2["event_id"])["status"], "unknown"
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        rconn_tx.execute("ROLLBACK")
        self.assertFalse(rconn_tx.in_transaction)
        self.assertEqual(
            rconn_tx.execute("SELECT COUNT(*) FROM receiver_effects").fetchone()[0], 1
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_envelope_strict_canonical_scope_and_sender_consistency(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)

        def canonical_wrapper(payload_obj: dict) -> str:
            return json.dumps(
                {"operation": "create_resource", "payload": payload_obj},
                ensure_ascii=False, sort_keys=True, separators=(",", ":"),
            )

        def build_env(
            resource_id: str,
            *,
            payload_obj: dict | None = None,
            payload_json: str | None = None,
            payload_hash: str | None = None,
            owner: str = "owner-alpha",
            character: str = "character-alpha",
            scope: str | None = None,
            event_type: str = "resource.created",
            event_id: str | None = None,
            op_id: str | None = None,
        ) -> dict:
            if payload_obj is None:
                payload_obj = {
                    "resource_id": resource_id, "expected_version": 0,
                    "kind": "note", "title": "Strict", "tags": ["a"],
                }
            if payload_json is None:
                payload_json = canonical_wrapper(payload_obj)
            if payload_hash is None:
                payload_hash = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
            if op_id is None:
                op_id = "op-" + hashlib.sha256(
                    f"strict|{resource_id}|{event_type}|{payload_hash}".encode()
                ).hexdigest()[:32]
            if event_id is None:
                event_id = d23._expected_event_id(op_id, payload_hash)
            if scope is None:
                scope = d22.operation_scope_for(character)
            return {
                "event_id": event_id,
                "operation_id": op_id,
                "owner_id": owner,
                "character_id": character,
                "operation_scope": scope,
                "resource_id": resource_id,
                "event_type": event_type,
                "payload_hash": payload_hash,
                "payload_json": payload_json,
            }

        cross_scope = build_env(
            "note-strict-cross",
            character="character-alpha-2",
            scope=d22.operation_scope_for("character-alpha-2"),
        )
        unknown_field_payload = {
            "resource_id": "note-strict-unknown", "expected_version": 0,
            "kind": "note", "title": "Strict", "tags": ["a"], "extra": 1,
        }
        unknown_field = build_env(
            "note-strict-unknown", payload_obj=unknown_field_payload
        )
        bool_payload = {
            "resource_id": "note-strict-bool", "expected_version": True,
            "kind": "note", "title": "Strict", "tags": ["a"],
        }
        bool_version = build_env("note-strict-bool", payload_obj=bool_payload)
        unsorted_payload = {
            "resource_id": "note-strict-tags", "expected_version": 0,
            "kind": "note", "title": "Strict", "tags": ["b", "a"],
        }
        unsorted_tags = build_env("note-strict-tags", payload_obj=unsorted_payload)
        spaced_payload = {
            "resource_id": "note-strict-space", "expected_version": 0,
            "kind": "note", "title": "Strict", "tags": ["a"],
        }
        spaced_json = json.dumps(
            {"operation": "create_resource", "payload": spaced_payload},
            ensure_ascii=False, sort_keys=True, separators=(", ", ": "),
        )
        noncanonical = build_env(
            "note-strict-space", payload_json=spaced_json
        )
        wrong_type = build_env(
            "note-strict-type", event_type="resource.updated"
        )
        bad_hash = build_env("note-strict-hash", payload_hash="0" * 64)
        mismatch_event = build_env(
            "note-strict-event", event_id="evt-" + "0" * 32
        )
        deep_json = (
            '{"operation":"create_resource","payload":'
            + '{"a":' * 1200 + "1" + "}" * 1200 + "}"
        )
        deep_env = build_env(
            "note-strict-deep", payload_json=deep_json,
            payload_hash=hashlib.sha256(deep_json.encode()).hexdigest(),
        )
        surrogate_json = (
            '{"operation":"create_resource","payload":{'
            '"expected_version":0,"kind":"note","resource_id":"note-strict-sur",'
            '"tags":[],"title":"' + chr(0xD800) + '"}}'
        )
        surrogate_env = build_env(
            "note-strict-sur", payload_json=surrogate_json,
            payload_hash="0" * 64,
        )
        cases = [
            (cross_scope, "scope_conflict"),
            (unknown_field, "schema_validation_failed"),
            (bool_version, "schema_validation_failed"),
            (unsorted_tags, "schema_validation_failed"),
            (noncanonical, "schema_validation_failed"),
            (wrong_type, "schema_validation_failed"),
            (bad_hash, "schema_validation_failed"),
            (mismatch_event, "event_conflict"),
            (deep_env, "schema_validation_failed"),
            (surrogate_env, "schema_validation_failed"),
        ]
        for env, expected_code in cases:
            with self.subTest(resource=env["resource_id"]):
                result = d23.receive_delivery(receiver, rconn, env)
                self.assertFalse(result["ok"])
                self.assertEqual(result["code"], expected_code)
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 0, "receiver_effects": 0},
        )
        # Sender operation/Outbox/ledger consistency validation before any receiver call.
        write, env = self.new_event(sender, sconn, 50)
        original_op = sconn.execute(
            "SELECT principal_id,operation_type,status FROM operations WHERE operation_id=?",
            (write["operation_id"],),
        ).fetchone()
        original_ledger_res = sconn.execute(
            "SELECT resource_id FROM idempotency_ledger WHERE operation_id=?",
            (write["operation_id"],),
        ).fetchone()[0]
        original_event_type = d23._sender_outbox_row(sconn, env["event_id"])["event_type"]
        tamper_cases = [
            (
                "UPDATE operations SET status='completed' WHERE operation_id=?",
                (write["operation_id"],),
            ),
            (
                "UPDATE operations SET principal_id='principal-alpha-2' WHERE operation_id=?",
                (write["operation_id"],),
            ),
            (
                "UPDATE idempotency_ledger SET resource_id='note-other' WHERE operation_id=?",
                (write["operation_id"],),
            ),
            (
                "UPDATE outbox_events SET event_type='resource.updated' WHERE event_id=?",
                (env["event_id"],),
            ),
        ]
        try:
            for statement, params in tamper_cases:
                with self.subTest(statement=statement):
                    sconn.execute(statement, params)
                    try:
                        with self.assertRaises(d23.DeliverySafetyError) as caught:
                            d23.deliver_event(
                                sender, sconn, receiver, rconn, env["event_id"]
                            )
                        text = str(caught.exception)
                        self.assertNotIn("principal-alpha-2", text)
                        self.assertNotIn("note-other", text)
                        self.assertNotIn("resource.updated", text)
                    finally:
                        sconn.execute(
                            "UPDATE operations SET principal_id=?,operation_type=?,status=? "
                            "WHERE operation_id=?",
                            (*original_op, write["operation_id"]),
                        )
                        sconn.execute(
                            "UPDATE idempotency_ledger SET resource_id=? WHERE operation_id=?",
                            (original_ledger_res, write["operation_id"]),
                        )
                        sconn.execute(
                            "UPDATE outbox_events SET event_type=? WHERE event_id=?",
                            (original_event_type, env["event_id"]),
                        )
                    self.assertEqual(
                        d22.table_counts(receiver, rconn),
                        {"inbox_events": 0, "receiver_effects": 0},
                    )
            delivered = d23.deliver_event(
                sender, sconn, receiver, rconn, env["event_id"]
            )
            self.assertTrue(delivered["ok"] and delivered["delivered"])
            self.assertEqual(
                d22.table_counts(receiver, rconn),
                {"inbox_events": 1, "receiver_effects": 1},
            )
        finally:
            sconn.execute(
                "UPDATE operations SET principal_id=?,operation_type=?,status=? WHERE operation_id=?",
                (*original_op, write["operation_id"]),
            )
            sconn.execute(
                "UPDATE idempotency_ledger SET resource_id=? WHERE operation_id=?",
                (original_ledger_res, write["operation_id"]),
            )
            sconn.execute(
                "UPDATE outbox_events SET event_type=? WHERE event_id=?",
                (original_event_type, env["event_id"]),
            )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_stale_completion_and_concurrent_reconcile_no_overwrite(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        ctx = self.ctx()
        write, env = self.new_event(sender, sconn, 60)

        def lose(stage: str) -> None:
            if stage == "after_receiver_commit":
                raise RuntimeError("receipt lost")

        lost = d23.deliver_event(
            sender, sconn, receiver, rconn, env["event_id"], fault_hook=lose
        )
        self.assertEqual(lost["code"], "outcome_unknown")
        self.assertEqual(
            d23._sender_outbox_row(sconn, env["event_id"])["status"], "unknown"
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        orig_complete = d23._complete_unknown_from_evidence
        barrier = threading.Barrier(2)
        results: list[dict | None] = [None, None]
        errors: list[BaseException | None] = [None, None]

        def synced_complete(*args, **kwargs):
            barrier.wait(timeout=5.0)
            return orig_complete(*args, **kwargs)

        def worker(idx: int) -> None:
            w_sconn = w_rconn = None
            try:
                w_sconn = d22.open_connection(sender)
                w_rconn = d22.open_connection(receiver)
                results[idx] = d23.reconcile_unknown(
                    sender, w_sconn, receiver, w_rconn, env["event_id"]
                )
            except BaseException as exc:  # noqa: BLE001
                errors[idx] = exc
            finally:
                d22.close_connection(w_sconn)
                d22.close_connection(w_rconn)

        with mock.patch.object(
            d23, "_complete_unknown_from_evidence", side_effect=synced_complete
        ):
            threads = [
                threading.Thread(target=worker, args=(i,)) for i in (0, 1)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=8.0)
            self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors, [None, None])
        self.assertTrue(all(r is not None and r["ok"] for r in results))
        self.assertTrue(
            any(r is not None and r.get("already_delivered") is False for r in results)
        )
        self.assertTrue(
            any(r is not None and r.get("already_delivered") is True for r in results)
        )
        row = d23._sender_outbox_row(sconn, env["event_id"])
        self.assertEqual(row["status"], "delivered")
        self.assertTrue(d23._stored_receipt_valid(row, env))
        self.assertEqual(
            d22.get_operation(sender, sconn, ctx, write["operation_id"])[
                "operation_status"
            ],
            "completed",
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 1, "receiver_effects": 1},
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_external_transaction_guards_preserve_caller_transactions(self) -> None:
        ws, anchors, stores = self.make_env()
        sender, receiver = stores["sender"], stores["receiver"]
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        write1, env1 = self.new_event(sender, sconn, 70)
        # Sender connection non-idle with uncommitted sentinel must reject and
        # never rollback caller's transaction.
        sconn.execute("BEGIN IMMEDIATE")
        sconn.execute(
            "INSERT INTO synthetic_resources(owner_id,character_id,resource_id,"
            "kind,title,tags_json,version,state,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                "owner-alpha", "character-alpha", "sentinel-d23-sender", "note",
                "Sentinel", "[]", 1, "active", cd.utc_now(),
            ),
        )
        with self.assertRaises(d23.DeliverySafetyError):
            d23.deliver_event(
                sender, sconn, receiver, rconn, env1["event_id"]
            )
        self.assertTrue(sconn.in_transaction)
        self.assertEqual(
            sconn.execute(
                "SELECT COUNT(*) FROM synthetic_resources WHERE resource_id=?",
                ("sentinel-d23-sender",),
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "pending"
        )
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 0, "receiver_effects": 0},
        )
        sconn.execute("COMMIT")
        self.assertFalse(sconn.in_transaction)
        # Receiver connection non-idle with uncommitted sentinel.
        rconn.execute("BEGIN IMMEDIATE")
        rconn.execute(
            "INSERT INTO inbox_events(event_id,operation_id,owner_id,character_id,"
            "operation_scope,resource_id,event_type,payload_hash,payload_json,"
            "effect_id,status,received_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "evt-" + "a" * 32, "op-" + "a" * 32, "owner-alpha",
                "character-alpha", d22.operation_scope_for("character-alpha"),
                "sentinel-inbox", "resource.created", "a" * 64, "{}",
                "eff-" + "a" * 32, "applied", cd.utc_now(),
            ),
        )
        with self.assertRaises(d23.DeliverySafetyError):
            d23.receive_delivery(receiver, rconn, env1)
        self.assertTrue(rconn.in_transaction)
        self.assertEqual(
            rconn.execute(
                "SELECT COUNT(*) FROM inbox_events WHERE resource_id=?",
                ("sentinel-inbox",),
            ).fetchone()[0],
            1,
        )
        with self.assertRaises(d23.DeliverySafetyError):
            d23.deliver_event(sender, sconn, receiver, rconn, env1["event_id"])
        with self.assertRaises(d23.DeliverySafetyError):
            d23.deliver_due(sender, sconn, receiver, rconn)
        self.assertTrue(rconn.in_transaction)
        self.assertEqual(
            rconn.execute(
                "SELECT COUNT(*) FROM inbox_events WHERE resource_id=?",
                ("sentinel-inbox",),
            ).fetchone()[0],
            1,
        )
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "pending"
        )
        rconn.execute("ROLLBACK")
        self.assertFalse(rconn.in_transaction)
        self.assertEqual(
            d22.table_counts(receiver, rconn),
            {"inbox_events": 0, "receiver_effects": 0},
        )
        # Reconcile entry also rejects non-idle sender without rollback.
        sconn.execute("BEGIN IMMEDIATE")
        sconn.execute(
            "INSERT INTO synthetic_resources(owner_id,character_id,resource_id,"
            "kind,title,tags_json,version,state,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                "owner-alpha", "character-alpha", "sentinel-d23-reconcile", "note",
                "Sentinel", "[]", 1, "active", cd.utc_now(),
            ),
        )
        with self.assertRaises(d23.DeliverySafetyError):
            d23.reconcile_unknown(
                sender, sconn, receiver, rconn, env1["event_id"]
            )
        self.assertTrue(sconn.in_transaction)
        self.assertEqual(
            sconn.execute(
                "SELECT COUNT(*) FROM synthetic_resources WHERE resource_id=?",
                ("sentinel-d23-reconcile",),
            ).fetchone()[0],
            1,
        )
        sconn.execute("COMMIT")
        self.assertFalse(sconn.in_transaction)
        # Role mismatch rejected without modifying stores.
        with self.assertRaises(d23.DeliveryValidationError):
            d23.receive_delivery(sender, sconn, env1)
        with self.assertRaises(d23.DeliveryValidationError):
            d23.deliver_event(
                receiver, rconn, sender, sconn, env1["event_id"]
            )
        self.assertEqual(
            d23._sender_outbox_row(sconn, env1["event_id"])["status"], "pending"
        )
        delivered = d23.deliver_event(
            sender, sconn, receiver, rconn, env1["event_id"]
        )
        self.assertTrue(delivered["ok"] and delivered["delivered"])
        self.assertEqual(
            d22.get_operation(sender, sconn, self.ctx(), write1["operation_id"])[
                "operation_status"
            ],
            "completed",
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))


def _op_for(conn: sqlite3.Connection, env: dict) -> str:
    row = conn.execute(
        "SELECT operation_id FROM outbox_events WHERE event_id=?",
        (env["event_id"],),
    ).fetchone()
    assert row is not None
    return row[0]


if __name__ == "__main__":
    unittest.main()
