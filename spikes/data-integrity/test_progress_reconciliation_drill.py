#!/usr/bin/env python3
"""D31 接收库整体回退检测与同步进度对账专项测试（仅本地合成夹具）。"""
from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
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
import progress_reconciliation_drill as d31  # noqa: E402


class ProgressReconciliationTests(unittest.TestCase):
    maxDiff = None

    def make_case(self):
        ws, anchors, stream, receiver = d25.create_d25_workspace([])
        holder: dict[str, sqlite3.Connection | None] = {}

        def cleanup():
            d27._cleanup_case(ws, stream, receiver, [holder.get("wc"), holder.get("rc")])

        self.addCleanup(cleanup)
        holder["wc"] = d25.open_connection(stream)
        holder["rc"] = d25.open_connection(receiver)
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        return ws, anchors, stream, receiver, holder, ctx

    def seed(self, stream, wc, ctx, count=4, prefix="evt-a"):
        specs = []
        for index in range(1, count + 1):
            short = "a" if index % 2 else "b"
            version = (index + 1) // 2
            specs.append(
                (
                    f"evt-{short}{version}",
                    "entity.upsert",
                    f"ent-{short}",
                    version,
                    f"value-{short}-{version}",
                )
            )
        d27._seed(stream, wc, ctx, specs)
        return specs

    def pages(self, stream, wc, ctx, count=2, page_size=2):
        result = []
        cursor = None
        while len(result) < count:
            page = d25.fetch_page(stream, wc, ctx, cursor=cursor, page_size=page_size)
            self.assertTrue(page["ok"])
            result.append(page)
            cursor = page["next_cursor"]
            if page["has_more"] is False:
                break
        return result

    def test_initial_uninitialized_confirm_and_actual_ack_row(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=2)
        rec = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(rec["ok"])
        self.assertEqual(rec["status"], "uninitialized")
        self.assertTrue(rec["detection_blind_spot"])
        self.assertEqual(rec["blind_spot_reason"], "no_acknowledged_progress")
        self.assertFalse(rec["changed"])
        self.assertIsNone(rec["acknowledged_progress"])
        self.assertIsNone(rec["receiver_progress"])
        self.assertEqual(d31._dump_ack_rows(wc, ctx), [])
        conf_empty = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(conf_empty["ok"])
        self.assertEqual(conf_empty["status"], "uninitialized")
        self.assertFalse(conf_empty["changed"])
        self.assertFalse(conf_empty["ack_written"])
        page = self.pages(stream, wc, ctx, count=1)[0]
        applied = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, page)
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["status"], "initialized")
        self.assertTrue(applied["changed"])
        self.assertTrue(applied["ack_written"])
        self.assertTrue(applied["detection_blind_spot"])
        self.assertEqual(applied["blind_spot_reason"], "no_acknowledged_progress")
        self.assertEqual(applied["acknowledged_progress"]["last_sequence_no"], 2)
        rows = d31._dump_ack_rows(wc, ctx)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(len(row), 13)
        self.assertEqual(row[0], d31._workspace_digest(d31._read_meta(wc)))
        self.assertEqual((row[1], row[2], row[3], row[4]), (
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        ))
        self.assertEqual(row[5], d31.ACK_VERSION)
        self.assertEqual(row[6], "srv-instance-1")
        self.assertEqual((row[7], row[8], row[9]), (1, 2, 0))
        self.assertEqual(len(row[10]), 64)
        self.assertEqual(len(row[11]), 64)
        self.assertEqual(len(row[12]), 64)
        self.assertEqual(
            row[12],
            d31._ack_record_digest(
                d25._store_meta(wc, "cursor_key"),
                ctx,
                row[0],
                row[6],
                row[7],
                row[8],
                row[9],
                row[10],
                row[11],
            ),
        )
        sync = rc.execute(
            "SELECT cursor FROM sync_state WHERE owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            d29._scope_params(ctx),
        ).fetchone()
        self.assertEqual(row[10], hashlib.sha256(sync[0].encode()).hexdigest())
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 2, 1))
        again = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(again["ok"])
        self.assertEqual(again["status"], "confirmed")
        self.assertFalse(again["detection_blind_spot"])
        self.assertIsNone(again["blind_spot_reason"])
        same = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(same["ok"])
        self.assertEqual(same["status"], "confirmed")
        self.assertFalse(same["changed"])
        self.assertFalse(same["ack_written"])
        self.assertEqual(d31._dump_ack_rows(wc, ctx), rows)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_advance_same_position_replay_and_equivalent_snapshot_semantic_digest(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=4)
        p1, p2 = self.pages(stream, wc, ctx, count=2)
        r1 = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p1)
        r2 = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)
        self.assertTrue(r1["ok"] and r2["ok"])
        self.assertEqual((r1["status"], r2["status"]), ("initialized", "advanced"))
        self.assertFalse(r2["detection_blind_spot"])
        ack_before = d31._dump_ack_rows(wc, ctx)
        replay = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)
        self.assertTrue(replay["ok"])
        self.assertTrue(replay["apply"]["replayed"])
        self.assertEqual((replay["apply"]["applied"], replay["apply"]["duplicates"]), (0, 2))
        self.assertEqual(replay["confirmation"]["status"], "confirmed")
        self.assertFalse(replay["confirmation"]["changed"])
        self.assertFalse(replay["confirmation"]["ack_written"])
        self.assertFalse(replay["detection_blind_spot"])
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack_before)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        snap_res = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        self.assertTrue(snap_res["ok"])
        self.assertEqual(snap_res["confirmation"]["status"], "confirmed")
        self.assertFalse(snap_res["confirmation"]["changed"])
        self.assertFalse(snap_res["confirmation"]["ack_written"])
        self.assertEqual(
            snap_res["acknowledged_progress"]["state_digest"],
            r2["acknowledged_progress"]["state_digest"],
        )
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack_before)
        snap2 = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        self.assertTrue(snap2["ok"])
        self.assertTrue(snap2["apply"]["replayed"])
        self.assertEqual(snap2["confirmation"]["status"], "confirmed")
        self.assertFalse(snap2["confirmation"]["changed"])
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack_before)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_rollback_detected_blocks_page_confirm_and_snapshot(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=8)
        pages = self.pages(stream, wc, ctx, count=4)
        rollback_dump = None
        final_dump = None
        for index, page in enumerate(pages):
            res = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, page)
            self.assertTrue(res["ok"])
            if index == 1:
                rollback_dump = d29._dump_scope(rc, ctx)
            if index == 3:
                final_dump = d29._dump_scope(rc, ctx)
        ack_before = d31._dump_ack_rows(wc, ctx)
        self.assertEqual(ack_before[0][8], 8)
        d31._restore_receiver_scope(rc, ctx, rollback_dump)
        audit = d25._audit_receiver_scope(
            rc, ctx, d25._store_meta(rc, "cursor_key"), verify_checkpoint=True
        )
        self.assertFalse(audit["empty"])
        self.assertEqual(audit["sync"]["last_sequence_no"], 4)
        rec = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertFalse(rec["ok"])
        self.assertEqual(rec["status"], "rollback_detected")
        self.assertEqual(rec["code"], "progress_rollback_detected")
        self.assertTrue(rec["rollback_detected"])
        self.assertFalse(rec["safe_to_proceed"])
        self.assertEqual(rec["receiver_progress"]["last_sequence_no"], 4)
        self.assertEqual(rec["acknowledged_progress"]["last_sequence_no"], 8)
        rollback_dump_view = d29._dump_scope(rc, ctx)
        blocked = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[2])
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["code"], "progress_rollback_detected")
        self.assertFalse(blocked["receiver_committed"])
        self.assertEqual(d29._dump_scope(rc, ctx), rollback_dump_view)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack_before)
        conf = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertFalse(conf["ok"])
        self.assertEqual(conf["status"], "rollback_detected")
        self.assertEqual(d29._dump_scope(rc, ctx), rollback_dump_view)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack_before)
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        blocked_snap = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        self.assertFalse(blocked_snap["ok"])
        self.assertEqual(blocked_snap["status"], "rollback_detected")
        self.assertEqual(d29._dump_scope(rc, ctx), rollback_dump_view)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack_before)
        d31._restore_receiver_scope(rc, ctx, final_dump)
        restored = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["status"], "confirmed")
        switched = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        self.assertTrue(switched["ok"])
        self.assertEqual(switched["status"], "advanced")
        self.assertEqual(switched["acknowledged_progress"]["instance_generation"], 2)
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=1,
            value="gen2-one", event_id="evt-g1", sequence_no=1,
        )
        gen2_page = d25.fetch_page(
            stream, wc, ctx, cursor=snap["snapshot"]["next_cursor"], page_size=2
        )
        resumed = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, gen2_page)
        self.assertTrue(resumed["ok"])
        self.assertEqual(resumed["acknowledged_progress"]["last_sequence_no"], 1)
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 1, 1, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_cleanup_watermark_snapshot_advance_and_rollback_block(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=6)
        pages = self.pages(stream, wc, ctx, count=3)
        rollback_dump = None
        for index, page in enumerate(pages):
            self.assertTrue(
                d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, page)["ok"]
            )
            if index == 1:
                rollback_dump = d29._dump_scope(rc, ctx)
        final_dump = d29._dump_scope(rc, ctx)
        ack_before = d31._dump_ack_rows(wc, ctx)
        self.assertEqual((ack_before[0][8], ack_before[0][9]), (6, 0))
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["snapshot"]["deletion_watermark"], 2)
        wc.execute(
            f"UPDATE {d31.PROGRESS_TABLE} SET state_digest=? WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=?",
            ("c" * 64,) + d29._scope_params(ctx),
        )
        tampered_ack = d31._dump_ack_rows(wc, ctx)
        bad_watermark = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        self.assertFalse(bad_watermark["ok"])
        self.assertEqual(bad_watermark["status"], "ack_corrupt")
        self.assertEqual(d29._dump_scope(rc, ctx), final_dump)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered_ack)
        bad_conf = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(bad_conf["status"], "ack_corrupt")
        self.assertEqual(d29._dump_scope(rc, ctx), final_dump)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered_ack)
        d31._restore_ack_rows(wc, ctx, ack_before)
        advanced = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        self.assertTrue(advanced["ok"])
        self.assertEqual(advanced["status"], "advanced")
        self.assertFalse(advanced["detection_blind_spot"])
        self.assertEqual(
            (advanced["acknowledged_progress"]["last_sequence_no"],
             advanced["acknowledged_progress"]["deletion_watermark"]),
            (6, 2),
        )
        cleanup_dump = d29._dump_scope(rc, ctx)
        ack_clean = d31._dump_ack_rows(wc, ctx)
        self.assertEqual(ack_clean[0][9], 2)
        d31._restore_receiver_scope(rc, ctx, rollback_dump)
        rollback_old = d29._dump_scope(rc, ctx)
        blocked = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, snap["snapshot"]
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["status"], "rollback_detected")
        self.assertEqual(d29._dump_scope(rc, ctx), rollback_old)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack_clean)
        self.assertEqual(
            d25._audit_receiver_scope(
                rc, ctx, d25._store_meta(rc, "cursor_key"), verify_checkpoint=True
            )["sync"]["last_sequence_no"],
            4,
        )
        # new cleanup snapshot must not clear the rolled-back trace
        self.assertNotEqual(rollback_old, cleanup_dump)
        d31._restore_receiver_scope(rc, ctx, cleanup_dump)
        reconciled = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(reconciled["ok"])
        self.assertEqual(reconciled["status"], "confirmed")
        self.assertEqual(reconciled["acknowledged_progress"]["deletion_watermark"], 2)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_ack_corruption_duplicate_and_state_conflict_not_overwritten(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=4)
        p1, p2 = self.pages(stream, wc, ctx, count=2)
        for page in (p1, p2):
            self.assertTrue(
                d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, page)["ok"]
            )
        saved = d31._dump_ack_rows(wc, ctx)
        params = d29._scope_params(ctx)
        corruptions = (
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET cursor_digest=? WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                ("0" * 64,) + params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET ack_version='2' WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET last_sequence_no=? WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                (d25.SQLITE_INT_MAX,) + params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET state_digest=? WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                ("c" * 64,) + params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET workspace_digest=? WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                ("e" * 64,) + params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET server_instance_id='srv-instance-2' "
                "WHERE owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET instance_generation=2 WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET deletion_watermark=1 WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ),
            (
                f"UPDATE {d31.PROGRESS_TABLE} SET ack_digest=? WHERE owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                ("0" * 64,) + params,
            ),
        )
        for sql, args in corruptions:
            wc.execute(sql, args)
            tampered = d31._dump_ack_rows(wc, ctx)
            rec = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
            blocked = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)
            conf = d31.confirm_progress(stream, wc, receiver, rc, ctx)
            self.assertFalse(rec["ok"])
            self.assertEqual(rec["status"], "ack_corrupt")
            self.assertEqual(rec["code"], "progress_ack_corrupt")
            self.assertFalse(blocked["ok"])
            self.assertFalse(conf["ok"])
            self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered)
            d31._restore_ack_rows(wc, ctx, saved)
        foreign = list(saved[0])
        foreign[0] = "f" * 64
        wc.execute(
            f"INSERT INTO {d31.PROGRESS_TABLE} VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            tuple(foreign),
        )
        tampered = d31._dump_ack_rows(wc, ctx)
        rec = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(rec["status"], "ack_corrupt")
        self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered)
        d31._restore_ack_rows(wc, ctx, saved)
        new_state_digest = "b" * 64
        new_ack_digest = d31._ack_record_digest(
            d25._store_meta(wc, "cursor_key"),
            ctx,
            saved[0][0],
            saved[0][6],
            saved[0][7],
            saved[0][8],
            saved[0][9],
            saved[0][10],
            new_state_digest,
        )
        wc.execute(
            f"UPDATE {d31.PROGRESS_TABLE} SET state_digest=?,ack_digest=? WHERE "
            "owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
            (new_state_digest, new_ack_digest) + params,
        )
        tampered = d31._dump_ack_rows(wc, ctx)
        self.assertEqual(tampered[0][12], new_ack_digest)
        rec = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        blocked = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)
        conf = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(rec["status"], "state_conflict")
        self.assertEqual(rec["code"], "progress_state_conflict")
        self.assertFalse(blocked["ok"])
        self.assertEqual(conf["status"], "state_conflict")
        self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered)
        d31._restore_ack_rows(wc, ctx, saved)
        self.assertTrue(d31.reconcile_progress(stream, wc, receiver, rc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_source_binding_wrong_workspace_context_and_stale_boundaries(self) -> None:
        ws1, anchors1, stream1, receiver1, h1, ctx = self.make_case()
        ws2, anchors2, stream2, receiver2, h2, ctx2 = self.make_case()
        wc1, rc1 = h1["wc"], h1["rc"]
        wc2, rc2 = h2["wc"], h2["rc"]
        self.seed(stream1, wc1, ctx, count=4)
        self.seed(stream2, wc2, ctx, count=2)
        p1 = self.pages(stream1, wc1, ctx, count=1)[0]
        self.assertTrue(
            d31.apply_page_reconciled(stream1, wc1, receiver1, rc1, ctx, p1)["ok"]
        )
        ack1 = d31._dump_ack_rows(wc1, ctx)
        dump2 = d29._dump_scope(rc2, ctx)
        wrong = d31.reconcile_progress(stream1, wc1, receiver2, rc2, ctx)
        self.assertFalse(wrong["ok"])
        self.assertEqual(wrong["status"], "binding_mismatch")
        self.assertEqual(wrong["code"], "progress_binding_mismatch")
        self.assertEqual(d31._dump_ack_rows(wc1, ctx), ack1)
        self.assertEqual(d29._dump_scope(rc2, ctx), dump2)
        for bad_ctx, code, status in (
            ({}, "unauthenticated", 401),
            ({**ctx, "permission_active": False}, "permission_denied", 403),
            ({**ctx, "extra": 1}, "unauthenticated", 401),
        ):
            res = d31.reconcile_progress(stream1, wc1, receiver1, rc1, bad_ctx)
            self.assertFalse(res["ok"])
            self.assertEqual((res["code"], res["http_status"]), (code, status))
        page2 = d25.fetch_page(stream1, wc1, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertTrue(page2["ok"])
        d25.set_deletion_watermark(stream1, wc1, ctx, 1, purge_events=True)
        old_ack = d31._dump_ack_rows(wc1, ctx)
        stale_page = d31.apply_page_reconciled(
            stream1, wc1, receiver1, rc1, ctx, page2
        )
        self.assertFalse(stale_page["ok"])
        self.assertEqual(stale_page["status"], "source_boundary_changed")
        self.assertTrue(stale_page["snapshot_required"])
        self.assertFalse(stale_page["receiver_committed"])
        self.assertEqual(d31._dump_ack_rows(wc1, ctx), old_ack)
        conf_old = d31.confirm_progress(stream1, wc1, receiver1, rc1, ctx)
        self.assertFalse(conf_old["ok"])
        self.assertEqual(conf_old["status"], "source_boundary_changed")
        self.assertEqual(d31._dump_ack_rows(wc1, ctx), old_ack)
        snap = d25.fetch_snapshot(stream1, wc1, ctx)
        applied = d31.apply_snapshot_reconciled(
            stream1, wc1, receiver1, rc1, ctx, snap["snapshot"]
        )
        self.assertTrue(applied["ok"])
        self.assertEqual(applied["acknowledged_progress"]["deletion_watermark"], 1)
        self.assertTrue(d22.verify_workspace_anchors(anchors1))
        self.assertTrue(d22.verify_workspace_anchors(anchors2))

    def test_normal_generation_switch_old_snapshot_and_rollback_trace(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=4)
        p1, p2 = self.pages(stream, wc, ctx, count=2)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p1)["ok"]
        )
        rollback_dump = d29._dump_scope(rc, ctx)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)["ok"]
        )
        final_dump = d29._dump_scope(rc, ctx)
        old_snapshot = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        ack4 = d31._dump_ack_rows(wc, ctx)
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        gen2 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        wc.execute(
            f"UPDATE {d31.PROGRESS_TABLE} SET state_digest=? WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=?",
            ("c" * 64,) + d29._scope_params(ctx),
        )
        tampered_ack = d31._dump_ack_rows(wc, ctx)
        bad_switch = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, gen2
        )
        self.assertFalse(bad_switch["ok"])
        self.assertEqual(bad_switch["status"], "ack_corrupt")
        self.assertEqual(d29._dump_scope(rc, ctx), final_dump)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered_ack)
        bad_confirm = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(bad_confirm["status"], "ack_corrupt")
        self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered_ack)
        d31._restore_ack_rows(wc, ctx, ack4)
        d31._restore_receiver_scope(rc, ctx, rollback_dump)
        blocked = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, gen2
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["status"], "rollback_detected")
        self.assertEqual(d29._dump_scope(rc, ctx), rollback_dump)
        d31._restore_receiver_scope(rc, ctx, final_dump)
        old_rejected = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, old_snapshot
        )
        self.assertFalse(old_rejected["ok"])
        self.assertEqual(old_rejected["status"], "source_boundary_changed")
        self.assertTrue(old_rejected["snapshot_required"])
        switched = d31.apply_snapshot_reconciled(
            stream, wc, receiver, rc, ctx, gen2
        )
        self.assertTrue(switched["ok"])
        self.assertEqual(switched["status"], "advanced")
        self.assertEqual(switched["acknowledged_progress"]["instance_generation"], 2)
        self.assertEqual(switched["acknowledged_progress"]["last_sequence_no"], 0)
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 0, 0, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_partial_reopen_prefetched_tail_not_confirmed(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=8)
        batch1 = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
        self.assertTrue(batch1["ok"] and len(batch1["pages"]) == 2)
        self.assertTrue(
            d31.apply_page_reconciled(
                stream, wc, receiver, rc, ctx, batch1["pages"][0]
            )["ok"]
        )
        rec = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(rec["status"], "confirmed")
        self.assertEqual(rec["receiver_progress"]["last_sequence_no"], 2)
        self.assertEqual(rec["acknowledged_progress"]["last_sequence_no"], 2)
        d25.close_connection(wc)
        d25.close_connection(rc)
        h["wc"] = d25.open_connection(stream)
        h["rc"] = d25.open_connection(receiver)
        wc, rc = h["wc"], h["rc"]
        resumed = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(resumed["status"], "confirmed")
        self.assertEqual(resumed["acknowledged_progress"]["last_sequence_no"], 2)
        applied2 = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, batch1["pages"][1]
        )
        self.assertTrue(applied2["ok"])
        self.assertEqual(applied2["acknowledged_progress"]["last_sequence_no"], 4)
        batch2 = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=batch1["pages"][1]["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertTrue(batch2["ok"] and len(batch2["pages"]) == 2)
        self.assertTrue(
            d31.apply_page_reconciled(
                stream, wc, receiver, rc, ctx, batch2["pages"][0]
            )["ok"]
        )
        mid = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(mid["acknowledged_progress"]["last_sequence_no"], 6)
        self.assertEqual(mid["receiver_progress"]["last_sequence_no"], 6)
        final = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, batch2["pages"][1]
        )
        self.assertTrue(final["ok"])
        self.assertEqual(final["acknowledged_progress"]["last_sequence_no"], 8)
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 8, 1))
        self.assertEqual(d31._dump_ack_rows(wc, ctx)[0][8], 8)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_progress_fault_before_commit_reconcile_and_confirm_recovery(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=8)
        pages = self.pages(stream, wc, ctx, count=4)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[0])["ok"]
        )
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[1])["ok"]
        )
        ack4 = d31._dump_ack_rows(wc, ctx)
        def fail_commit(stage):
            if stage == "before_commit":
                raise RuntimeError("secret-progress-fault")
        lost = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, pages[2],
            progress_fault_hook=fail_commit,
        )
        self.assertFalse(lost["ok"])
        self.assertEqual(lost["code"], "progress_unconfirmed")
        self.assertTrue(lost["receiver_committed"])
        self.assertFalse(lost["progress_confirmed"])
        self.assertFalse(lost["confirmation"]["ack_written"])
        self.assertNotIn("secret-progress-fault", json.dumps(lost))
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack4)
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 6)
        self.assertFalse(wc.in_transaction)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        unack = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(unack["status"], "unacknowledged_progress")
        self.assertTrue(unack["detection_blind_spot"])
        self.assertEqual(unack["acknowledged_progress"]["last_sequence_no"], 4)
        self.assertEqual(unack["receiver_progress"]["last_sequence_no"], 6)
        recovered = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(recovered["ok"])
        self.assertEqual(recovered["status"], "advanced")
        self.assertTrue(recovered["detection_blind_spot"])
        self.assertEqual(d31._dump_ack_rows(wc, ctx)[0][8], 6)
        # after_compare failure on next page
        ack6 = d31._dump_ack_rows(wc, ctx)
        def fail_compare(stage):
            if stage == "after_compare":
                raise RuntimeError("secret-compare-fault")
        lost2 = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, pages[3],
            progress_fault_hook=fail_compare,
        )
        self.assertFalse(lost2["ok"])
        self.assertEqual(lost2["code"], "progress_unconfirmed")
        self.assertTrue(lost2["receiver_committed"])
        self.assertFalse(lost2["confirmation"]["ack_written"])
        self.assertNotIn("secret-compare-fault", json.dumps(lost2))
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack6)
        recovered2 = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(recovered2["ok"])
        self.assertEqual(recovered2["acknowledged_progress"]["last_sequence_no"], 8)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_progress_after_commit_loss_and_receiver_apply_response_loss(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=6)
        pages = self.pages(stream, wc, ctx, count=3)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[0])["ok"]
        )
        ack2 = d31._dump_ack_rows(wc, ctx)
        def fail_after_commit(stage):
            if stage == "after_commit":
                raise RuntimeError("secret-ack-lost")
        lost_ack = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, pages[1],
            progress_fault_hook=fail_after_commit,
        )
        self.assertFalse(lost_ack["ok"])
        self.assertEqual(lost_ack["code"], "progress_unconfirmed")
        self.assertTrue(lost_ack["receiver_committed"])
        self.assertFalse(lost_ack["progress_confirmed"])
        self.assertTrue(lost_ack["confirmation"]["ack_written"])
        self.assertTrue(lost_ack["confirmation"]["changed"])
        self.assertNotIn("secret-ack-lost", json.dumps(lost_ack))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 4)
        ack4 = d31._dump_ack_rows(wc, ctx)
        self.assertNotEqual(ack4, ack2)
        self.assertEqual(ack4[0][8], 4)
        reopen = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(reopen["ok"])
        self.assertEqual(reopen["status"], "confirmed")
        self.assertEqual(reopen["acknowledged_progress"]["last_sequence_no"], 4)
        def fail_apply_commit(stage):
            if stage == "after_commit":
                raise RuntimeError("secret-apply-lost")
        lost_apply = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, pages[2],
            apply_fault_hook=fail_apply_commit,
        )
        self.assertFalse(lost_apply["ok"])
        self.assertEqual(lost_apply["code"], "synthetic_failure")
        self.assertEqual(lost_apply["apply_outcome"], "committed_unconfirmed")
        self.assertEqual(lost_apply["receiver_commit_state"], "committed")
        self.assertIs(lost_apply["receiver_committed"], True)
        self.assertFalse(lost_apply["progress_confirmed"])
        self.assertFalse(lost_apply["safe_to_proceed"])
        self.assertFalse(lost_apply["blind_retry_allowed"])
        self.assertIsNone(lost_apply["confirmation"])
        self.assertTrue(lost_apply["unacknowledged_progress"])
        self.assertTrue(lost_apply["detection_blind_spot"])
        self.assertEqual(lost_apply["receiver_progress"]["last_sequence_no"], 6)
        self.assertEqual(lost_apply["acknowledged_progress"]["last_sequence_no"], 4)
        self.assertNotIn("secret-apply-lost", json.dumps(lost_apply))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 6)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack4)
        d25.close_connection(wc)
        d25.close_connection(rc)
        h["wc"] = d25.open_connection(stream)
        h["rc"] = d25.open_connection(receiver)
        wc, rc = h["wc"], h["rc"]
        unack = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(unack["status"], "unacknowledged_progress")
        self.assertEqual(unack["acknowledged_progress"]["last_sequence_no"], 4)
        self.assertEqual(unack["receiver_progress"]["last_sequence_no"], 6)
        replay = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[2])
        self.assertTrue(replay["ok"])
        self.assertTrue(replay["apply"]["replayed"])
        self.assertEqual((replay["apply"]["applied"], replay["apply"]["duplicates"]), (0, 2))
        self.assertEqual(replay["acknowledged_progress"]["last_sequence_no"], 6)
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 6, 1))
        # snapshot path committed_unconfirmed + reopen/replay no duplicates
        ws2, anchors2, stream2, receiver2, h2, ctx2 = self.make_case()
        wc2, rc2 = h2["wc"], h2["rc"]
        self.seed(stream2, wc2, ctx2, count=4)
        snap_page1 = self.pages(stream2, wc2, ctx2, count=1)[0]
        self.assertTrue(
            d31.apply_page_reconciled(
                stream2, wc2, receiver2, rc2, ctx2, snap_page1
            )["ok"]
        )
        ack_snap2 = d31._dump_ack_rows(wc2, ctx2)
        snapshot = d25.fetch_snapshot(stream2, wc2, ctx2)["snapshot"]
        def fail_snapshot_after_commit(stage):
            if stage == "after_commit":
                raise RuntimeError("secret-snapshot-lost")
        lost_snapshot = d31.apply_snapshot_reconciled(
            stream2, wc2, receiver2, rc2, ctx2, snapshot,
            apply_fault_hook=fail_snapshot_after_commit,
        )
        self.assertFalse(lost_snapshot["ok"])
        self.assertEqual(lost_snapshot["code"], "synthetic_failure")
        self.assertEqual(lost_snapshot["apply_outcome"], "committed_unconfirmed")
        self.assertEqual(lost_snapshot["receiver_commit_state"], "committed")
        self.assertIs(lost_snapshot["receiver_committed"], True)
        self.assertFalse(lost_snapshot["progress_confirmed"])
        self.assertFalse(lost_snapshot["blind_retry_allowed"])
        self.assertIsNone(lost_snapshot["confirmation"])
        self.assertTrue(lost_snapshot["unacknowledged_progress"])
        self.assertEqual(lost_snapshot["receiver_progress"]["last_sequence_no"], 4)
        self.assertEqual(lost_snapshot["acknowledged_progress"]["last_sequence_no"], 2)
        self.assertNotIn("secret-snapshot-lost", json.dumps(lost_snapshot))
        self.assertEqual(d29._receiver_counts(rc2, ctx2), (1, 2, 4, 1))
        self.assertEqual(d31._dump_ack_rows(wc2, ctx2), ack_snap2)
        d25.close_connection(wc2)
        d25.close_connection(rc2)
        h2["wc"] = d25.open_connection(stream2)
        h2["rc"] = d25.open_connection(receiver2)
        wc2, rc2 = h2["wc"], h2["rc"]
        unack_snap = d31.reconcile_progress(
            stream2, wc2, receiver2, rc2, ctx2
        )
        self.assertEqual(unack_snap["status"], "unacknowledged_progress")
        self.assertEqual(unack_snap["acknowledged_progress"]["last_sequence_no"], 2)
        self.assertEqual(unack_snap["receiver_progress"]["last_sequence_no"], 4)
        replay_snap = d31.apply_snapshot_reconciled(
            stream2, wc2, receiver2, rc2, ctx2, snapshot
        )
        self.assertTrue(replay_snap["ok"])
        self.assertTrue(replay_snap["apply"]["replayed"])
        self.assertEqual(replay_snap["acknowledged_progress"]["last_sequence_no"], 4)
        self.assertEqual(d29._receiver_counts(rc2, ctx2), (1, 2, 4, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors2))
        # pre-commit rollback page failure preserves snapshot_required
        ws3, anchors3, stream3, receiver3, h3, ctx3 = self.make_case()
        wc3, rc3 = h3["wc"], h3["rc"]
        self.seed(stream3, wc3, ctx3, count=4)
        p1_3, p2_3 = self.pages(stream3, wc3, ctx3, count=2)
        self.assertTrue(
            d31.apply_page_reconciled(
                stream3, wc3, receiver3, rc3, ctx3, p1_3
            )["ok"]
        )
        dump3 = d29._dump_scope(rc3, ctx3)
        ack3 = d31._dump_ack_rows(wc3, ctx3)
        bad_page = copy.deepcopy(p2_3)
        bad_page["next_cursor"] = "cur.bad"
        rolled_page = d31.apply_page_reconciled(
            stream3, wc3, receiver3, rc3, ctx3, bad_page
        )
        self.assertFalse(rolled_page["ok"])
        self.assertEqual(rolled_page["code"], "resync_required")
        self.assertTrue(rolled_page["snapshot_required"])
        self.assertEqual(rolled_page["apply_outcome"], "rolled_back")
        self.assertEqual(rolled_page["receiver_commit_state"], "rolled_back")
        self.assertIs(rolled_page["receiver_committed"], False)
        self.assertFalse(rolled_page["progress_confirmed"])
        self.assertFalse(rolled_page["blind_retry_allowed"])
        self.assertIsNone(rolled_page["confirmation"])
        self.assertEqual(rolled_page["receiver_progress"]["last_sequence_no"], 2)
        self.assertEqual(rolled_page["acknowledged_progress"]["last_sequence_no"], 2)
        self.assertEqual(d29._dump_scope(rc3, ctx3), dump3)
        self.assertEqual(d31._dump_ack_rows(wc3, ctx3), ack3)
        # pre-commit snapshot rollback preserves snapshot_required
        ws4, anchors4, stream4, receiver4, h4, ctx4 = self.make_case()
        wc4, rc4 = h4["wc"], h4["rc"]
        self.seed(stream4, wc4, ctx4, count=2)
        old_snap = d25.fetch_snapshot(stream4, wc4, ctx4)["snapshot"]
        d27._seed(
            stream4, wc4, ctx4,
            [
                ("evt-a2", "entity.upsert", "ent-a", 2, "value-a-2"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "value-b-2"),
            ],
        )
        for page in self.pages(stream4, wc4, ctx4, count=2):
            self.assertTrue(
                d31.apply_page_reconciled(
                    stream4, wc4, receiver4, rc4, ctx4, page
                )["ok"]
            )
        dump4 = d29._dump_scope(rc4, ctx4)
        ack4_rows = d31._dump_ack_rows(wc4, ctx4)
        rolled_snap = d31.apply_snapshot_reconciled(
            stream4, wc4, receiver4, rc4, ctx4, old_snap
        )
        self.assertFalse(rolled_snap["ok"])
        self.assertEqual(rolled_snap["code"], "resync_required")
        self.assertTrue(rolled_snap["snapshot_required"])
        self.assertEqual(rolled_snap["apply_outcome"], "rolled_back")
        self.assertEqual(rolled_snap["receiver_commit_state"], "rolled_back")
        self.assertIs(rolled_snap["receiver_committed"], False)
        self.assertFalse(rolled_snap["blind_retry_allowed"])
        self.assertEqual(rolled_snap["receiver_progress"]["last_sequence_no"], 4)
        self.assertEqual(rolled_snap["acknowledged_progress"]["last_sequence_no"], 4)
        self.assertEqual(d29._dump_scope(rc4, ctx4), dump4)
        self.assertEqual(d31._dump_ack_rows(wc4, ctx4), ack4_rows)
        # indeterminate when observation cannot establish outcome: no stale precheck reuse
        original_observe = d31._observe_after_apply
        def failed_observe(*args, **kwargs):
            return {
                "ok": False,
                "failure_status": "observation_failed",
                "failure_code": "progress_unconfirmed",
                "snapshot_required": False,
                "receiver_progress": None,
                "acknowledged_progress": None,
                "source_boundary": None,
                "rollback_detected": False,
                "unacknowledged_progress": False,
            }
        try:
            d31._observe_after_apply = failed_observe
            def fail_before_commit(stage):
                if stage == "after_begin":
                    raise RuntimeError("secret-before-commit")
            indeterminate = d31.apply_page_reconciled(
                stream3, wc3, receiver3, rc3, ctx3, p2_3,
                apply_fault_hook=fail_before_commit,
            )
            self.assertEqual(indeterminate["apply_outcome"], "indeterminate")
            self.assertEqual(indeterminate["receiver_commit_state"], "indeterminate")
            self.assertIsNone(indeterminate["receiver_committed"])
            self.assertIsNone(indeterminate["receiver_progress"])
            self.assertIsNone(indeterminate["acknowledged_progress"])
            self.assertIsNone(indeterminate["confirmation"])
            self.assertFalse(indeterminate["blind_retry_allowed"])
            self.assertTrue(indeterminate["detection_blind_spot"])
            self.assertEqual(indeterminate["blind_spot_reason"], "apply_outcome_indeterminate")
            self.assertNotIn("secret-before-commit", json.dumps(indeterminate))
            self.assertEqual(d29._dump_scope(rc3, ctx3), dump3)
            self.assertEqual(d31._dump_ack_rows(wc3, ctx3), ack3)
        finally:
            d31._observe_after_apply = original_observe
        reopened3 = d31.reconcile_progress(stream3, wc3, receiver3, rc3, ctx3)
        self.assertTrue(reopened3["ok"])
        self.assertEqual(reopened3["status"], "confirmed")
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        self.assertTrue(d22.verify_workspace_anchors(anchors3))
        self.assertTrue(d22.verify_workspace_anchors(anchors4))

    def test_progress_interrupt_recovery_and_caller_transaction_protection(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=6)
        pages = self.pages(stream, wc, ctx, count=3)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[0])["ok"]
        )
        ack2 = d31._dump_ack_rows(wc, ctx)
        def interrupt_before_commit(stage):
            if stage == "before_commit":
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            d31.apply_page_reconciled(
                stream, wc, receiver, rc, ctx, pages[1],
                progress_fault_hook=interrupt_before_commit,
            )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 4)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack2)
        unack = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(unack["status"], "unacknowledged_progress")
        replay = d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[1])
        self.assertTrue(replay["ok"])
        self.assertTrue(replay["apply"]["replayed"])
        self.assertEqual(replay["apply"]["applied"], 0)
        self.assertEqual(d31._dump_ack_rows(wc, ctx)[0][8], 4)
        caller_src = d25.open_connection(stream)
        caller_rc = d25.open_connection(receiver)
        try:
            caller_src.execute("BEGIN")
            caller_src.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            before_ack = d31._dump_ack_rows(caller_src, ctx)
            for call in (
                lambda: d31.reconcile_progress(stream, caller_src, receiver, rc, ctx),
                lambda: d31.confirm_progress(stream, caller_src, receiver, rc, ctx),
                lambda: d31.apply_page_reconciled(
                    stream, caller_src, receiver, rc, ctx, pages[2]
                ),
            ):
                with self.assertRaises(d25.PaginationSafetyError):
                    call()
                self.assertTrue(caller_src.in_transaction)
                self.assertEqual(d31._dump_ack_rows(caller_src, ctx), before_ack)
            caller_rc.execute("BEGIN")
            caller_rc.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            before_dump = d29._dump_scope(caller_rc, ctx)
            for call in (
                lambda: d31.reconcile_progress(stream, wc, receiver, caller_rc, ctx),
                lambda: d31.confirm_progress(stream, wc, receiver, caller_rc, ctx),
                lambda: d31.apply_page_reconciled(
                    stream, wc, receiver, caller_rc, ctx, pages[2]
                ),
            ):
                with self.assertRaises(d25.PaginationSafetyError):
                    call()
                self.assertTrue(caller_rc.in_transaction)
                self.assertEqual(d29._dump_scope(caller_rc, ctx), before_dump)
        finally:
            if caller_src.in_transaction:
                caller_src.execute("ROLLBACK")
            if caller_rc.in_transaction:
                caller_rc.execute("ROLLBACK")
            d25.close_connection(caller_src)
            d25.close_connection(caller_rc)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_offline_d25_unknown_progress_late_confirm_and_no_regress(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=6)
        pages = self.pages(stream, wc, ctx, count=3)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[0])["ok"]
        )
        rollback_dump = None
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, pages[1])["ok"]
        )
        rollback_dump = d29._dump_scope(rc, ctx)
        ack4 = d31._dump_ack_rows(wc, ctx)
        offline = d25.apply_page(receiver, rc, ctx, pages[2])
        self.assertTrue(offline["ok"])
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 6)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack4)
        ahead_dump = d29._dump_scope(rc, ctx)
        wc.execute(
            f"UPDATE {d31.PROGRESS_TABLE} SET state_digest=? WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=?",
            ("c" * 64,) + d29._scope_params(ctx),
        )
        tampered_ahead = d31._dump_ack_rows(wc, ctx)
        bad_ahead = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertFalse(bad_ahead["ok"])
        self.assertEqual(bad_ahead["status"], "ack_corrupt")
        self.assertEqual(bad_ahead["code"], "progress_ack_corrupt")
        bad_confirm_ahead = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(bad_confirm_ahead["status"], "ack_corrupt")
        bad_apply_ahead = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, pages[2]
        )
        self.assertEqual(bad_apply_ahead["status"], "ack_corrupt")
        self.assertEqual(d29._dump_scope(rc, ctx), ahead_dump)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), tampered_ahead)
        d31._restore_ack_rows(wc, ctx, ack4)
        unack = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(unack["status"], "unacknowledged_progress")
        self.assertEqual(unack["detection_blind_spot"], True)
        def fail_ack_after_commit(stage):
            if stage == "after_commit":
                raise RuntimeError("secret-confirm-lost")
        lost_conf = d31.confirm_progress(
            stream, wc, receiver, rc, ctx, fault_hook=fail_ack_after_commit
        )
        self.assertFalse(lost_conf["ok"])
        self.assertEqual(lost_conf["code"], "progress_unconfirmed")
        self.assertTrue(lost_conf["ack_written"])
        self.assertTrue(lost_conf["changed"])
        self.assertNotIn("secret-confirm-lost", json.dumps(lost_conf))
        ack6 = d31._dump_ack_rows(wc, ctx)
        self.assertEqual(ack6[0][8], 6)
        final_dump = d29._dump_scope(rc, ctx)
        confirmed = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(confirmed["status"], "confirmed")
        # a late / old receiver state cannot regress the higher ack
        d31._restore_receiver_scope(rc, ctx, rollback_dump)
        stale = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertFalse(stale["ok"])
        self.assertEqual(stale["status"], "rollback_detected")
        stale_conf = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertFalse(stale_conf["ok"])
        self.assertEqual(stale_conf["status"], "rollback_detected")
        blocked = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, pages[2]
        )
        self.assertFalse(blocked["ok"])
        self.assertEqual(blocked["status"], "rollback_detected")
        self.assertEqual(d29._dump_scope(rc, ctx), rollback_dump)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack6)
        d31._restore_receiver_scope(rc, ctx, final_dump)
        same = d31.confirm_progress(stream, wc, receiver, rc, ctx)
        self.assertTrue(same["ok"])
        self.assertEqual(same["status"], "confirmed")
        self.assertFalse(same["changed"])
        self.assertFalse(same["ack_written"])
        self.assertEqual(d31._dump_ack_rows(wc, ctx), ack6)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_cross_scope_isolation_ack_rows_and_receiver_rows(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        self.seed(stream, wc, ctx, count=4)
        d27._seed(
            stream, wc, profile,
            [
                ("evt-p1", "entity.upsert", "ent-p", 1, "p-one"),
                ("evt-p2", "entity.upsert", "ent-p", 2, "p-two"),
                ("evt-p3", "entity.upsert", "ent-p", 3, "p-three"),
                ("evt-p4", "entity.upsert", "ent-p", 4, "p-four"),
            ],
        )
        main_pages = self.pages(stream, wc, ctx, count=2)
        prof_pages = self.pages(stream, wc, profile, count=2)
        self.assertTrue(
            d31.apply_page_reconciled(
                stream, wc, receiver, rc, ctx, main_pages[0]
            )["ok"]
        )
        main_ack = d31._dump_ack_rows(wc, ctx)
        self.assertTrue(
            d31.apply_page_reconciled(
                stream, wc, receiver, rc, profile, prof_pages[0]
            )["ok"]
        )
        prof_ack = d31._dump_ack_rows(wc, profile)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), main_ack)
        self.assertEqual(len(main_ack), 1)
        self.assertEqual(len(prof_ack), 1)
        self.assertEqual(main_ack[0][0], prof_ack[0][0])
        self.assertNotEqual(main_ack[0][4], prof_ack[0][4])
        wc.execute(
            f"UPDATE {d31.PROGRESS_TABLE} SET cursor_digest=? WHERE owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=?",
            ("0" * 64,) + d29._scope_params(profile),
        )
        prof_bad = d31.reconcile_progress(stream, wc, receiver, rc, profile)
        self.assertEqual(prof_bad["status"], "ack_corrupt")
        main_ok = d31.apply_page_reconciled(
            stream, wc, receiver, rc, ctx, main_pages[1]
        )
        self.assertTrue(main_ok["ok"])
        self.assertEqual(main_ok["acknowledged_progress"]["last_sequence_no"], 4)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), d31._dump_ack_rows(wc, ctx))
        d31._restore_ack_rows(wc, profile, prof_ack)
        prof_ok = d31.apply_page_reconciled(
            stream, wc, receiver, rc, profile, prof_pages[1]
        )
        self.assertTrue(prof_ok["ok"])
        self.assertEqual(prof_ok["acknowledged_progress"]["last_sequence_no"], 4)
        self.assertEqual(d31._dump_ack_rows(wc, ctx)[0][8], 4)
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 4, 1))
        self.assertEqual(d29._receiver_counts(rc, profile), (1, 1, 4, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_progress_table_fixed_metadata_restore_fixture_and_independent_digests(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=4)
        p1, p2 = self.pages(stream, wc, ctx, count=2)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p1)["ok"]
        )
        rollback_dump = d29._dump_scope(rc, ctx)
        self.assertTrue(
            d31.apply_page_reconciled(stream, wc, receiver, rc, ctx, p2)["ok"]
        )
        ack = d31._dump_ack_rows(wc, ctx)
        self.assertEqual(len(ack), 1)
        row = ack[0]
        columns = [
            r[1]
            for r in wc.execute(
                f"PRAGMA table_info({d31.PROGRESS_TABLE})"
            ).fetchall()
        ]
        self.assertEqual(
            columns,
            [
                "workspace_digest",
                "owner_id",
                "character_id",
                "pairing_id",
                "stream_scope",
                "ack_version",
                "server_instance_id",
                "instance_generation",
                "last_sequence_no",
                "deletion_watermark",
                "cursor_digest",
                "state_digest",
                "ack_digest",
            ],
        )
        for forbidden in ("cursor", "value", "payload", "event_id", "entity_id"):
            self.assertNotIn(forbidden, columns)
        evidence = repr(ack)
        for raw in ("cur.", "evt-", "ent-", "va-", "vb-"):
            self.assertNotIn(raw, evidence)
        self.assertEqual(row[10], d31._cursor_digest(
            d25._store_meta(wc, "cursor_key"), ctx, "srv-instance-1", 1, 4, 0
        ))
        audit = d25._audit_receiver_scope(
            rc, ctx, d25._store_meta(rc, "cursor_key"), verify_checkpoint=True
        )
        expected_state = d31._semantic_state_digest(
            ctx, audit["sync"], audit["cursor_digest"], audit["projections"], audit["dedups"]
        )
        self.assertEqual(row[11], expected_state)
        self.assertEqual(
            row[12],
            d31._ack_record_digest(
                d25._store_meta(wc, "cursor_key"),
                ctx,
                row[0],
                row[6],
                row[7],
                row[8],
                row[9],
                row[10],
                row[11],
            ),
        )
        self.assertEqual(row[0], d31._workspace_digest(d31._read_meta(wc)))
        before_final = d29._dump_scope(rc, ctx)
        before_ack = d31._dump_ack_rows(wc, ctx)
        inode_before = os.lstat(receiver["path"]).st_ino
        d31._restore_receiver_scope(rc, ctx, rollback_dump)
        self.assertEqual(
            d25._audit_receiver_scope(
                rc, ctx, d25._store_meta(rc, "cursor_key"), verify_checkpoint=True
            )["sync"]["last_sequence_no"],
            2,
        )
        rollback_result = d31.reconcile_progress(stream, wc, receiver, rc, ctx)
        self.assertEqual(rollback_result["status"], "rollback_detected")
        self.assertEqual(d31._dump_ack_rows(wc, ctx), before_ack)
        d31._restore_receiver_scope(rc, ctx, before_final)
        self.assertEqual(d29._dump_scope(rc, ctx), before_final)
        self.assertEqual(os.lstat(receiver["path"]).st_ino, inode_before)
        self.assertEqual(
            receiver["main_identity"],
            (os.lstat(receiver["path"]).st_dev, os.lstat(receiver["path"]).st_ino),
        )
        d31._restore_ack_rows(wc, ctx, before_ack)
        self.assertEqual(d31._dump_ack_rows(wc, ctx), before_ack)
        self.assertTrue(d31.reconcile_progress(stream, wc, receiver, rc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_report_validator_cli_redaction_named_scenarios_and_sentinel_cleanup(self) -> None:
        report = d31.run_progress_reconciliation_drill()
        d31.validate_progress_reconciliation_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(set(report["scenarios"]), set(d31.SCENARIO_NAMES))
        for name in d31.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertEqual(set(item["checks"]), set(d31.SCENARIO_CHECKS[name]))
            self.assertTrue(all(item["checks"].values()))
            self.assertEqual(set(item["summary"]), set(d31.SCENARIO_SUMMARY_KEYS[name]))
            self.assertTrue(d31._summary_success_valid(name, item["summary"]))
            for value in item["summary"].values():
                self.assertIs(type(value), int)
                self.assertGreaterEqual(value, 0)
        failure = d31._failure_report()
        d31.validate_progress_reconciliation_report(failure)
        self.assertEqual(failure["status"], "failed")

        def mutate(func):
            item = copy.deepcopy(report)
            func(item)
            with self.assertRaises(d31.ProgressReconciliationError):
                d31.validate_progress_reconciliation_report(item)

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
        mutate(lambda r: r.update({"limits": list(d31.FIXED_LIMITS[:-1])}))
        mutate(lambda r: r["scenarios"].pop(d31.SCENARIO_NAMES[0]))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]].update({"extra": True}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]].update({"passed": 1}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["checks"].pop("cleanup_ok"))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": 1}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": False}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["summary"].pop("pages_applied"))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["summary"].update({"pages_applied": True}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["summary"].update({"pages_applied": -1}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["summary"].update({"pages_applied": 1.5}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[0]]["summary"].update({"pages_applied": 3}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[1]]["summary"].update({"rollback_detected": 0}))
        mutate(lambda r: r["scenarios"][d31.SCENARIO_NAMES[2]]["summary"].update({"final_main_ack_sequence": 0}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": False, "cleanup_scope": "current_drill_workspaces_only"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": True, "cleanup_scope": "all"}}))
        copy_report = copy.deepcopy(report)
        copy_report["scenarios"][d31.SCENARIO_NAMES[0]] = d31._scenario_failure(d31.SCENARIO_NAMES[0])
        copy_report["status"] = "failed"
        d31.validate_progress_reconciliation_report(copy_report)
        copy_report["status"] = "ok"
        with self.assertRaises(d31.ProgressReconciliationError):
            d31.validate_progress_reconciliation_report(copy_report)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = d31.main(["drill"])
        self.assertEqual(rc, 0)
        cli_report = json.loads(out.getvalue())
        d31.validate_progress_reconciliation_report(cli_report)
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
                rc = d31.main(argv)
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            d31.validate_progress_reconciliation_report(payload)
            self.assertEqual(payload["status"], "failed")
            self.assertNotIn("synthetic-argument", buf.getvalue())
        sentinel = lc.Workspace.create()
        try:
            sentinel_file = sentinel.work_root / "sentinel.txt"
            sentinel_file.write_text("unchanged", encoding="utf-8")
            d31.run_progress_reconciliation_drill()
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(sentinel_file.read_text(encoding="utf-8"), "unchanged")
        finally:
            sentinel.cleanup()


if __name__ == "__main__":
    unittest.main()
