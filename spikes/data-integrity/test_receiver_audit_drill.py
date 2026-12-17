#!/usr/bin/env python3
"""D29 接收端本地一致性审计专项测试（仅本地合成夹具）。"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import sqlite3
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import lifecycle_drill as lc  # noqa: E402
import idempotent_write_drill as d22  # noqa: E402
import pagination_recovery_drill as d25  # noqa: E402
import snapshot_audit_drill as d27  # noqa: E402
import receiver_audit_drill as d29  # noqa: E402


class ReceiverAuditTests(unittest.TestCase):
    maxDiff = None

    def make_case(self):
        ws, anchors, stream, receiver = d25.create_d25_workspace([])
        holder: dict[str, sqlite3.Connection | None] = {}

        def final_cleanup():
            d27._cleanup_case(ws, stream, receiver, [holder.get("wc"), holder.get("rc")])

        self.addCleanup(final_cleanup)
        holder["wc"] = d25.open_connection(stream)
        holder["rc"] = d25.open_connection(receiver)
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        return ws, anchors, stream, receiver, holder, ctx

    def seed(self, stream, wc, ctx, specs=None):
        d27._seed(
            stream, wc, ctx,
            specs or [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )

    def prepare_ready(self):
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx)
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p2)["ok"])
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="five", event_id="evt-a5", sequence_no=5,
        )
        p_next = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        snap_next = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(p_next["ok"] and snap_next["ok"])
        return ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next

    def test_initial_pages_checkpoint_empty_tail_and_replay_actual_rows(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx)
        self.assertEqual(d29._receiver_counts(rc, ctx), (0, 0, 0, 0))
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        cp = d29._checkpoint_row(rc, ctx)
        self.assertIsNotNone(cp)
        self.assertEqual((cp[2], cp[3], cp[4], cp[7], cp[8], cp[9], cp[10]), (1, 2, 0, 2, 2, 0, 2))
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p2)["ok"])
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 4, 1))
        cp2 = d29._checkpoint_row(rc, ctx)
        self.assertNotEqual(cp2[6], cp[6])
        self.assertEqual((cp2[3], cp2[4], cp2[7], cp2[8], cp2[9], cp2[10]), (4, 0, 2, 2, 0, 4))
        replay = d25.apply_page(receiver, rc, ctx, p2)
        self.assertTrue(replay["replayed"])
        self.assertEqual((replay["applied"], replay["duplicates"]), (0, 2))
        self.assertEqual(d29._checkpoint_row(rc, ctx), cp2)
        tail = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        tail_apply = d25.apply_page(receiver, rc, ctx, tail)
        self.assertTrue(tail_apply["replayed"])
        self.assertEqual((tail_apply["applied"], tail_apply["duplicates"]), (0, 0))
        self.assertEqual(d29._checkpoint_row(rc, ctx), cp2)
        ent_a = d25.entity_state(receiver, rc, ctx, "ent-a")
        ent_b = d25.entity_state(receiver, rc, ctx, "ent-b")
        self.assertEqual((ent_a["version"], ent_a["state"], ent_a["value"]), (2, "active", "three"))
        self.assertEqual((ent_b["version"], ent_b["state"], ent_b["value"]), (2, "active", "four"))
        self.assertEqual(
            rc.execute(
                "SELECT event_id FROM event_dedup ORDER BY sequence_no"
            ).fetchall(),
            [("evt-a1",), ("evt-b1",), ("evt-a2",), ("evt-b2",)],
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_snapshot_apply_replay_empty_snapshot_and_later_duplicate(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx)
        snap0 = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap0["ok"])
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, snap0["snapshot"])["ok"])
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 4, 1))
        cp = d29._checkpoint_row(rc, ctx)
        replay = d25.apply_snapshot(receiver, rc, ctx, snap0["snapshot"])
        self.assertTrue(replay["replayed"])
        self.assertEqual(replay["applied_entities"], 0)
        self.assertEqual((cp[7], cp[8], cp[9], cp[10]), (2, 2, 0, 4))
        before_proj = d29._dump_scope(rc, ctx)["projection_entities"]
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=2, value="three", event_id="evt-a2", sequence_no=5,
        )
        page = d25.fetch_page(stream, wc, ctx, cursor=snap0["snapshot"]["next_cursor"], page_size=2)
        applied = d25.apply_page(receiver, rc, ctx, page)
        self.assertTrue(applied["ok"])
        self.assertEqual((applied["applied"], applied["duplicates"], applied["last_sequence_no"]), (0, 1, 5))
        self.assertEqual(d29._dump_scope(rc, ctx)["projection_entities"], before_proj)
        self.assertEqual(
            rc.execute("SELECT event_id FROM event_dedup ORDER BY sequence_no").fetchall(),
            [("evt-a1",), ("evt-b1",), ("evt-a2",), ("evt-b2",)],
        )
        cp2 = d29._checkpoint_row(rc, ctx)
        self.assertEqual((cp2[3], cp2[10]), (5, 4))
        self.assertNotEqual(cp2[6], cp[6])
        # Empty snapshot on a fresh receiver is legal and creates bounded evidence.
        ws2, anchors2, stream2, receiver2, h2, ctx2 = self.make_case()
        empty_snap = d25.fetch_snapshot(stream2, h2["wc"], ctx2)["snapshot"]
        self.assertTrue(d25.apply_snapshot(receiver2, h2["rc"], ctx2, empty_snap)["ok"])
        self.assertEqual(d29._receiver_counts(h2["rc"], ctx2), (1, 0, 0, 1))
        empty_cp = d29._checkpoint_row(h2["rc"], ctx2)
        self.assertEqual((empty_cp[2], empty_cp[3], empty_cp[7], empty_cp[10]), (1, 0, 0, 0))
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        self.assertTrue(d22.verify_workspace_anchors(anchors2))

    def test_cleanup_snapshot_generation_switch_and_incremental(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        old_cursor_res = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertEqual(old_cursor_res["code"], "resync_required")
        snap_clean = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap_clean["ok"])
        self.assertEqual(snap_clean["snapshot"]["deletion_watermark"], 2)
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, snap_clean["snapshot"])["ok"])
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=4, value="six", event_id="evt-a6", sequence_no=6,
        )
        page_after_clean = d25.fetch_page(
            stream, wc, ctx, cursor=snap_clean["snapshot"]["next_cursor"], page_size=2
        )
        self.assertTrue(page_after_clean["ok"])
        self.assertEqual([e["sequence_no"] for e in page_after_clean["events"]], [6])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, page_after_clean)["ok"])
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "six")
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        snap_gen2 = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap_gen2["ok"])
        applied_gen2 = d25.apply_snapshot(receiver, rc, ctx, snap_gen2["snapshot"])
        self.assertTrue(applied_gen2["ok"])
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 0, 0, 1))
        cp = d29._checkpoint_row(rc, ctx)
        self.assertEqual((cp[1], cp[2], cp[3], cp[7], cp[10]), ("srv-instance-2", 2, 0, 0, 0))
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-x",
            version=1, value="gen2", event_id="evt-g1", sequence_no=1,
        )
        page_gen2 = d25.fetch_page(
            stream, wc, ctx, cursor=snap_gen2["snapshot"]["next_cursor"], page_size=2
        )
        self.assertTrue(d25.apply_page(receiver, rc, ctx, page_gen2)["ok"])
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-x")["value"], "gen2")
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 1, 1, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_projection_missing_rollback_and_mismatched_content_rejected(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        saved = d29._dump_scope(rc, ctx)
        params = d29._scope_params(ctx)
        rc.execute(
            "DELETE FROM projection_entities WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            params,
        )
        tampered = d29._dump_scope(rc, ctx)
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        self.assertEqual(d29._dump_scope(rc, ctx), tampered)
        d29._restore_scope(rc, ctx, saved)
        old_hash = d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"})
        rc.execute(
            "UPDATE projection_entities SET version=1,state='active',value='one',"
            "last_event_id='evt-a1',last_sequence_no=1,last_event_type='entity.upsert',"
            "last_payload_hash=? WHERE owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND entity_id='ent-a'",
            (old_hash,) + params,
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        d29._restore_scope(rc, ctx, saved)
        forged = d25._payload_hash({"entity_id": "ent-a", "version": 3, "value": "forged"})
        rc.execute(
            "UPDATE projection_entities SET value='forged',last_payload_hash=? "
            "WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND entity_id='ent-a'",
            (forged,) + params,
        )
        rc.execute(
            "UPDATE event_dedup SET payload_hash=? WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND event_id='evt-a3'",
            (forged,) + params,
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        d29._restore_scope(rc, ctx, saved)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p_next)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_historical_dedup_loss_and_orphan_rejected(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        saved = d29._dump_scope(rc, ctx)
        params = d29._scope_params(ctx)
        rc.execute(
            "DELETE FROM event_dedup WHERE owner_id=? AND character_id=? AND "
            "pairing_id=? AND stream_scope=? AND event_id='evt-a1'",
            params,
        )
        tampered = d29._dump_scope(rc, ctx)
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        self.assertEqual(d29._dump_scope(rc, ctx), tampered)
        d29._restore_scope(rc, ctx, saved)
        rc.execute(
            "INSERT INTO event_dedup(owner_id,character_id,pairing_id,stream_scope,"
            "event_id,event_type,payload_hash,sequence_no,applied_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            params + ("evt-orphan", "entity.upsert", "a" * 64, 99, d25.SNAPSHOT_FIXED_TIME),
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        d29._restore_scope(rc, ctx, saved)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p_next)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_cursor_sync_state_and_checkpoint_corruption_rejected(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        saved = d29._dump_scope(rc, ctx)
        params = d29._scope_params(ctx)
        corruptions = (
            ("UPDATE sync_state SET cursor='cur.bad' WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?", params),
            ("UPDATE sync_state SET last_sequence_no=99 WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?", params),
            ("UPDATE sync_state SET deletion_watermark=2 WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?", params),
            ("DELETE FROM sync_state WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?", params),
            ("UPDATE receiver_audit_checkpoints SET state_digest=? WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?", ("0" * 64,) + params),
            ("UPDATE receiver_audit_checkpoints SET projection_count=99 WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?", params),
            ("DELETE FROM receiver_audit_checkpoints WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?", params),
        )
        for sql, args in corruptions:
            rc.execute(sql, args)
            tampered = d29._dump_scope(rc, ctx)
            d29._expect_apply_rejected(receiver, rc, ctx, p_next)
            d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
            self.assertEqual(d29._dump_scope(rc, ctx), tampered)
            d29._restore_scope(rc, ctx, saved)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p_next)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_overlimit_bad_types_and_huge_sequence_rejected_safely(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        saved = d29._dump_scope(rc, ctx)
        params = d29._scope_params(ctx)
        rc.execute(
            "UPDATE event_dedup SET sequence_no=? WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND event_id='evt-a1'",
            (d25.SQLITE_INT_MAX,) + params,
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        d29._restore_scope(rc, ctx, saved)
        rc.execute(
            "UPDATE event_dedup SET applied_at='not-a-time' WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND event_id='evt-a1'",
            params,
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._restore_scope(rc, ctx, saved)
        rc.execute(
            "UPDATE receiver_audit_checkpoints SET projection_count='bad' WHERE "
            "owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
            params,
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._restore_scope(rc, ctx, saved)
        extra_dedup = []
        for index in range(1, 62):
            extra_dedup.append(
                params
                + (
                    f"evt-x{index:02d}", "entity.upsert", "b" * 64, 1,
                    d25.SNAPSHOT_FIXED_TIME,
                )
            )
        rc.executemany(
            "INSERT INTO event_dedup(owner_id,character_id,pairing_id,stream_scope,"
            "event_id,event_type,payload_hash,sequence_no,applied_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            extra_dedup,
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._restore_scope(rc, ctx, saved)
        extra_proj = []
        for index in range(1, 32):
            entity_id = f"ent-y{index:02d}"
            extra_proj.append(
                params + (
                    entity_id, 1, "active", "v", "evt-a1", 1, "entity.upsert",
                    d25._payload_hash({"entity_id": entity_id, "version": 1, "value": "v"}),
                    d25.SNAPSHOT_FIXED_TIME,
                )
            )
        rc.executemany(
            "INSERT INTO projection_entities(owner_id,character_id,pairing_id,"
            "stream_scope,entity_id,version,state,value,last_event_id,"
            "last_sequence_no,last_event_type,last_payload_hash,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            extra_proj,
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._restore_scope(rc, ctx, saved)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p_next)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_multi_scope_isolation_and_source_unchanged(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        d27._seed(
            stream, wc, profile,
            [("evt-p1", "entity.upsert", "ent-p", 1, "p-one")],
        )
        prof_page = d25.fetch_page(stream, wc, profile, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, profile, prof_page)["ok"])
        prof_saved = d29._dump_scope(rc, profile)
        source_rows = wc.execute(
            "SELECT * FROM stream_events ORDER BY sequence_no"
        ).fetchall()
        rc.execute(
            "DELETE FROM projection_entities WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            d29._scope_params(ctx),
        )
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        self.assertEqual(d29._dump_scope(rc, profile), prof_saved)
        replay_prof = d25.apply_page(receiver, rc, profile, prof_page)
        self.assertTrue(replay_prof["replayed"])
        self.assertEqual(
            wc.execute("SELECT * FROM stream_events ORDER BY sequence_no").fetchall(),
            source_rows,
        )
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_fault_hook_error_and_interrupt_rollback_checkpoint_no_residue(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        saved = d29._dump_scope(rc, ctx)
        for snapshot_mode, stage in ((False, "before_commit"), (True, "snapshot_after_insert")):
            def hook(current, target=stage):
                if current == target:
                    raise RuntimeError("secret-receiver-fault")
            item = snap_next["snapshot"] if snapshot_mode else p_next
            res = d29._expect_apply_failure(
                receiver, rc, ctx, item, snapshot=snapshot_mode, fault_hook=hook
            )
            self.assertNotIn("secret-receiver-fault", json.dumps(res))
            self.assertEqual(d29._dump_scope(rc, ctx), saved)
            self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
            self.assertTrue(d27._sidecars_absent(receiver["path"]))
        def interrupt(stage):
            if stage == "before_commit":
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            d25.apply_page(receiver, rc, ctx, p_next, fault_hook=interrupt)
        self.assertFalse(rc.in_transaction)
        self.assertEqual(d29._dump_scope(rc, ctx), saved)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        def interrupt_snap(stage):
            if stage == "snapshot_after_insert":
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            d25.apply_snapshot(receiver, rc, ctx, snap_next["snapshot"], fault_hook=interrupt_snap)
        self.assertFalse(rc.in_transaction)
        self.assertEqual(d29._dump_scope(rc, ctx), saved)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p_next)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_response_loss_commit_reopen_replay_and_continuation(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        hook_called = {"done": False}
        def after_commit(stage):
            if stage == "after_commit":
                hook_called["done"] = True
                raise RuntimeError("secret-lost-response")
        res = d25.apply_page(receiver, rc, ctx, p_next, fault_hook=after_commit)
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "synthetic_failure")
        self.assertTrue(hook_called["done"])
        committed = d29._dump_scope(rc, ctx)
        self.assertEqual(d29._receiver_counts(rc, ctx)[1:3], (2, 5))
        d25.close_connection(rc)
        rc = d25.open_connection(receiver)
        replay = d25.apply_page(receiver, rc, ctx, p_next)
        self.assertTrue(replay["replayed"])
        self.assertEqual((replay["applied"], replay["duplicates"]), (0, 1))
        self.assertEqual(d29._dump_scope(rc, ctx), committed)
        snap_apply = d25.apply_snapshot(receiver, rc, ctx, snap_next["snapshot"])
        self.assertTrue(snap_apply["ok"])
        self.assertEqual(d29._receiver_counts(rc, ctx)[1:3], (2, 5))
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        d25.close_connection(rc)

    def test_checkpoint_refresh_failure_rolls_back_and_other_connection_continues(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        saved = d29._dump_scope(rc, ctx)
        original = d25._refresh_receiver_audit_checkpoint
        try:
            def fail_request(*args, **kwargs):
                raise d25._RequestError("schema_validation_failed", 400, False)
            d25._refresh_receiver_audit_checkpoint = fail_request
            res = d29._expect_apply_failure(receiver, rc, ctx, p_next)
            self.assertNotIn("schema_validation_failed", json.dumps(res))
            self.assertEqual(d29._dump_scope(rc, ctx), saved)
            self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
            self.assertTrue(d27._sidecars_absent(receiver["path"]))
            def fail_internal(*args, **kwargs):
                raise RuntimeError("secret-refresh-failure")
            d25._refresh_receiver_audit_checkpoint = fail_internal
            res2 = d29._expect_apply_failure(
                receiver, rc, ctx, snap_next["snapshot"], snapshot=True
            )
            self.assertNotIn("secret-refresh-failure", json.dumps(res2))
            self.assertEqual(d29._dump_scope(rc, ctx), saved)
            self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
            self.assertTrue(d27._sidecars_absent(receiver["path"]))
        finally:
            d25._refresh_receiver_audit_checkpoint = original
        rc2 = d25.open_connection(receiver)
        try:
            applied = d25.apply_page(receiver, rc2, ctx, p_next)
            self.assertTrue(applied["ok"])
            self.assertEqual(applied["last_sequence_no"], 5)
            self.assertTrue(d25.apply_snapshot(receiver, rc2, ctx, snap_next["snapshot"])["ok"])
        finally:
            d25.close_connection(rc2)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_caller_transaction_rejected_without_rollback(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        caller = d25.open_connection(receiver)
        try:
            caller.execute("BEGIN")
            caller.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            before = d29._dump_scope(caller, ctx)
            for is_snapshot, item in ((False, p_next), (True, snap_next["snapshot"])):
                with self.assertRaises(d25.PaginationSafetyError):
                    if is_snapshot:
                        d25.apply_snapshot(receiver, caller, ctx, item)
                    else:
                        d25.apply_page(receiver, caller, ctx, item)
                self.assertTrue(caller.in_transaction)
                self.assertEqual(d29._dump_scope(caller, ctx), before)
        finally:
            if caller.in_transaction:
                caller.execute("ROLLBACK")
            d25.close_connection(caller)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_external_restore_resumes_original_cursor_and_snapshot(self) -> None:
        ws, anchors, stream, receiver, wc, rc, ctx, p_next, snap_next = self.prepare_ready()
        saved = d29._dump_scope(rc, ctx)
        source_rows = wc.execute(
            "SELECT * FROM stream_events ORDER BY sequence_no"
        ).fetchall()
        params = d29._scope_params(ctx)
        rc.execute(
            "DELETE FROM projection_entities WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-b'",
            params,
        )
        rc.execute(
            "UPDATE receiver_audit_checkpoints SET state_digest=? WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=?",
            ("0" * 64,) + params,
        )
        tampered = d29._dump_scope(rc, ctx)
        d29._expect_apply_rejected(receiver, rc, ctx, p_next)
        d29._expect_apply_rejected(receiver, rc, ctx, snap_next["snapshot"], snapshot=True)
        self.assertEqual(d29._dump_scope(rc, ctx), tampered)
        self.assertEqual(
            wc.execute("SELECT * FROM stream_events ORDER BY sequence_no").fetchall(),
            source_rows,
        )
        d29._restore_scope(rc, ctx, saved)
        applied = d25.apply_page(receiver, rc, ctx, p_next)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["last_sequence_no"], 5)
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 5, 1))
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, snap_next["snapshot"])["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_checkpoint_evidence_bounded_metadata_counts_and_no_raw_content(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx)
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        cp1 = d29._checkpoint_row(rc, ctx)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p2)["ok"])
        cp2 = d29._checkpoint_row(rc, ctx)
        self.assertEqual(
            (cp2[0], cp2[2], cp2[3], cp2[4], cp2[7], cp2[8], cp2[9], cp2[10]),
            (d25.RECEIVER_AUDIT_VERSION, 1, 4, 0, 2, 2, 0, 4),
        )
        self.assertNotEqual(cp1[5], cp2[5])
        self.assertNotEqual(cp1[6], cp2[6])
        self.assertEqual(len(cp2[5]), 64)
        self.assertEqual(len(cp2[6]), 64)
        rows = rc.execute("SELECT * FROM receiver_audit_checkpoints").fetchall()
        self.assertEqual(len(rows), 1)
        evidence = repr(rows)
        for raw in ("cur.", "evt-", "ent-", "one", "two", "three", "four"):
            self.assertNotIn(raw, evidence)
        cols = [
            row[1]
            for row in rc.execute("PRAGMA table_info(receiver_audit_checkpoints)").fetchall()
        ]
        self.assertNotIn("cursor", cols)
        self.assertNotIn("value", cols)
        self.assertIn("cursor_digest", cols)
        self.assertIn("state_digest", cols)
        self.assertEqual(rc.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_report_validator_cli_redaction_named_scenarios_and_sentinel_cleanup(self) -> None:
        report = d29.run_receiver_audit_drill()
        d29.validate_receiver_audit_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(set(report["scenarios"]), set(d29.SCENARIO_NAMES))
        for name in d29.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertEqual(set(item["checks"]), set(d29.SCENARIO_CHECKS[name]))
            self.assertTrue(all(item["checks"].values()))
            self.assertEqual(set(item["summary"]), set(d29.SCENARIO_SUMMARY_KEYS[name]))
            self.assertTrue(d29._summary_success_valid(name, item["summary"]))
            for value in item["summary"].values():
                self.assertIs(type(value), int)
                self.assertGreaterEqual(value, 0)
        failure = d29._failure_report()
        d29.validate_receiver_audit_report(failure)
        self.assertEqual(failure["status"], "failed")

        def mutate(func):
            item = copy.deepcopy(report)
            func(item)
            with self.assertRaises(d29.ReceiverAuditError):
                d29.validate_receiver_audit_report(item)

        mutate(lambda r: r.update({"extra": 1}))
        mutate(lambda r: r.update({"format": "other"}))
        mutate(lambda r: r.update({"format_version": True}))
        mutate(lambda r: r.update({"synthetic_only": False}))
        mutate(lambda r: r.update({"test_only": False}))
        mutate(lambda r: r.update({"status": "failed"}))
        mutate(lambda r: r.update({"redaction_policy": "raw"}))
        mutate(lambda r: r.update({"duration_ms": float("nan")}))
        mutate(lambda r: r.update({"duration_ms": float("inf")}))
        mutate(lambda r: r.update({"duration_ms": True}))
        mutate(lambda r: r.update({"duration_ms": -1}))
        mutate(lambda r: r.update({"limits": list(d29.FIXED_LIMITS[:-1])}))
        mutate(lambda r: r["scenarios"].pop(d29.SCENARIO_NAMES[0]))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]].update({"extra": True}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]].update({"passed": 1}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["checks"].pop("cleanup_ok"))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": 1}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": False}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["summary"].pop("initial_pages_applied"))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["summary"].update({"initial_pages_applied": True}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["summary"].update({"initial_pages_applied": -1}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["summary"].update({"initial_pages_applied": 1.5}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[0]]["summary"].update({"initial_pages_applied": 1}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[1]]["summary"].update({"corruption_cases_rejected": 0}))
        mutate(lambda r: r["scenarios"][d29.SCENARIO_NAMES[2]]["summary"].update({"refresh_failures_rolled_back": 0}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": False, "cleanup_scope": "current_drill_workspaces_only"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": True, "cleanup_scope": "all"}}))
        copy_report = copy.deepcopy(report)
        copy_report["scenarios"][d29.SCENARIO_NAMES[0]] = d29._scenario_failure(d29.SCENARIO_NAMES[0])
        copy_report["status"] = "failed"
        d29.validate_receiver_audit_report(copy_report)
        copy_report["status"] = "ok"
        with self.assertRaises(d29.ReceiverAuditError):
            d29.validate_receiver_audit_report(copy_report)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = d29.main(["drill"])
        self.assertEqual(rc, 0)
        cli_report = json.loads(out.getvalue())
        d29.validate_receiver_audit_report(cli_report)
        self.assertEqual(cli_report["status"], "ok")
        dumped = out.getvalue()
        self.assertNotIn("/", dumped)
        self.assertNotIn("\\", dumped)
        for token in (
            "owner-alpha", "character-alpha", "pairing-alpha", "cur.",
            "secret-", "SELECT ", "sqlite", lc.RUNTIME_DIR.name,
        ):
            self.assertNotIn(token, dumped)
        for argv in (
            ["drill", "synthetic-argument"],
            ["test", "synthetic-argument"],
            ["dr", "synthetic-argument"],
            ["unknown", "synthetic-argument"],
            [],
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = d29.main(argv)
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            d29.validate_receiver_audit_report(payload)
            self.assertEqual(payload["status"], "failed")
            self.assertNotIn("synthetic-argument", buf.getvalue())
        sentinel = lc.Workspace.create()
        try:
            sentinel_file = sentinel.work_root / "sentinel.txt"
            sentinel_file.write_text("unchanged", encoding="utf-8")
            d29.run_receiver_audit_drill()
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(sentinel_file.read_text(encoding="utf-8"), "unchanged")
        finally:
            sentinel.cleanup()


if __name__ == "__main__":
    unittest.main()
