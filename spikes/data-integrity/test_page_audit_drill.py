#!/usr/bin/env python3
"""D28 增量分页源端一致性审计专项测试（仅本地合成夹具）。"""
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
import sync_consistency_drill as d26  # noqa: E402
import snapshot_audit_drill as d27  # noqa: E402
import page_audit_drill as d28  # noqa: E402

PAGE_FIELDS = {
    "ok", "code", "http_status", "retryable", "server_instance_id",
    "instance_generation", "events", "next_cursor", "has_more", "page_size",
    "deletion_watermark", "page_binding",
}


class PageAuditTests(unittest.TestCase):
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

    @staticmethod
    def seed(stream, conn, ctx, specs):
        d27._seed(stream, conn, ctx, specs)

    @staticmethod
    def dump_tables(conn):
        queries = {
            "meta": "SELECT key,value FROM contract_meta ORDER BY key",
            "streams": "SELECT * FROM stream_streams ORDER BY server_instance_id,owner_id,character_id,pairing_id,stream_scope",
            "events": "SELECT * FROM stream_events ORDER BY server_instance_id,owner_id,character_id,pairing_id,stream_scope,sequence_no",
            "identities": "SELECT * FROM stream_event_identities ORDER BY server_instance_id,owner_id,character_id,pairing_id,stream_scope,event_id",
            "entities": "SELECT * FROM stream_snapshot_entities ORDER BY server_instance_id,owner_id,character_id,pairing_id,stream_scope,entity_id",
            "checkpoints": "SELECT * FROM stream_audit_checkpoints ORDER BY server_instance_id,owner_id,character_id,pairing_id,stream_scope",
        }
        return {name: conn.execute(sql).fetchall() for name, sql in queries.items()}

    def assert_page_rejected(self, stream, conn, ctx, **kwargs):
        d28._expect_page_rejected(stream, conn, ctx, **kwargs)

    def assert_snapshot_rejected(self, stream, conn, ctx, safety=False):
        return d28._expect_snapshot_rejected(stream, conn, ctx, safety=safety)

    def test_valid_pages_duplicates_tail_repeat_and_receiver_rows(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-bdel", "entity.deleted", "ent-b", 2, None),
                ("evt-bdel2", "entity.deleted", "ent-b", 3, None),
                ("evt-a3", "entity.upsert", "ent-a", 3, "four"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(p1["ok"])
        self.assertEqual(set(p1), PAGE_FIELDS)
        self.assertEqual([e["sequence_no"] for e in p1["events"]], [1, 2])
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertEqual([e["sequence_no"] for e in p2["events"]], [3, 4])
        self.assertEqual(d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2), p2)
        p3 = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        p4 = d25.fetch_page(stream, wc, ctx, cursor=p3["next_cursor"], page_size=2)
        self.assertEqual([e["sequence_no"] for e in p3["events"]], [5, 6])
        self.assertEqual([e["sequence_no"] for e in p4["events"]], [7])
        p5 = d25.fetch_page(stream, wc, ctx, cursor=p4["next_cursor"], page_size=2)
        self.assertTrue(p5["ok"])
        self.assertEqual(p5["events"], [])
        self.assertFalse(p5["has_more"])
        self.assertEqual(p5["next_cursor"], p4["next_cursor"])
        duplicates = 0
        for page in (p1, p2, p3, p4):
            applied = d25.apply_page(receiver, rc, ctx, page)
            self.assertTrue(applied["ok"], applied)
            duplicates += applied["duplicates"]
        self.assertEqual(duplicates, 1)
        self.assertEqual(d28._receiver_rows(rc, ctx), (2, 6, 1))
        ent_a = d25.entity_state(receiver, rc, ctx, "ent-a")
        ent_b = d25.entity_state(receiver, rc, ctx, "ent-b")
        self.assertEqual((ent_a["version"], ent_a["state"], ent_a["value"]), (3, "active", "four"))
        self.assertEqual((ent_b["version"], ent_b["state"], ent_b["value"]), (3, "deleted", ""))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_empty_stream_pages_snapshot_and_invalid_inputs_no_leak(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        digest = d27._file_digest(stream["path"])
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertEqual(p1, p2)
        self.assertTrue(p1["ok"])
        self.assertEqual(set(p1), PAGE_FIELDS)
        self.assertEqual(p1["events"], [])
        self.assertFalse(p1["has_more"])
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["snapshot"]["captured_sequence_no"], 0)
        self.assertEqual(snap["snapshot"]["entities"], [])
        self.assertEqual(snap["snapshot"]["event_ledger"], [])
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, snap["snapshot"])["ok"])
        for size in (0, 6, True):
            res = d25.fetch_page(stream, wc, ctx, page_size=size)
            self.assertEqual(res["code"], "invalid_request")
        bad_ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events",
            permission_active=False,
        )
        self.assertEqual(d25.fetch_page(stream, wc, bad_ctx)["code"], "permission_denied")
        bad_cursor = d25.fetch_page(stream, wc, ctx, cursor="cur.bad")
        self.assertEqual(bad_cursor["code"], "resync_required")
        self.assertTrue(bad_cursor.get("snapshot_required"))
        self.assertEqual(d27._file_digest(stream["path"]), digest)
        self.assertFalse(wc.in_transaction)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertEqual(d28._receiver_rows(rc, ctx), (0, 0, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_cleanup_old_cursor_resync_snapshot_incremental_and_out_of_page_corruption(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(p1["ok"])
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        self.assert_page_rejected(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["snapshot"]["captured_sequence_no"], 4)
        self.assertEqual(snap["snapshot"]["deletion_watermark"], 2)
        self.assertEqual(
            [e["sequence_no"] for e in snap["snapshot"]["event_ledger"]],
            [1, 2, 3, 4],
        )
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, snap["snapshot"])["ok"])
        tail = d25.fetch_page(
            stream, wc, ctx, cursor=snap["snapshot"]["next_cursor"], page_size=2
        )
        self.assertTrue(tail["ok"])
        self.assertEqual(tail["events"], [])
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        saved3 = d27._event_row(wc, instance, ctx, 3)
        swapped = d25._canonical_bytes(
            {"entity_id": "ent-a", "version": 9, "value": "swapped"}
        ).decode("utf-8")
        swapped_hash = d25._payload_hash(
            {"entity_id": "ent-a", "version": 9, "value": "swapped"}
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=3",
            (swapped, swapped_hash) + params,
        )
        self.assert_page_rejected(
            stream, wc, ctx, cursor=snap["snapshot"]["next_cursor"], page_size=2
        )
        self.assert_snapshot_rejected(stream, wc, ctx)
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=3",
            (saved3[8], saved3[9]) + params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="five", event_id="evt-a5", sequence_no=5,
        )
        inc = d25.fetch_page(
            stream, wc, ctx, cursor=snap["snapshot"]["next_cursor"], page_size=2
        )
        self.assertTrue(inc["ok"])
        self.assertEqual([e["sequence_no"] for e in inc["events"]], [5])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, inc)["ok"])
        state = d25.entity_state(receiver, rc, ctx, "ent-a")
        self.assertEqual((state["version"], state["value"]), (3, "five"))
        self.assertEqual(d28._receiver_rows(rc, ctx), (2, 5, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_payload_hash_swap_and_event_id_replacement_rejected_and_restored(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(p1["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        receiver_digest = d27._file_digest(receiver["path"])
        receiver_rows = d28._receiver_rows(rc, ctx)
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        saved4 = d27._event_row(wc, instance, ctx, 4)
        swapped = d25._canonical_bytes(
            {"entity_id": "ent-b", "version": 9, "value": "valid-pair"}
        ).decode("utf-8")
        swapped_hash = d25._payload_hash(
            {"entity_id": "ent-b", "version": 9, "value": "valid-pair"}
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            (swapped, swapped_hash) + params,
        )
        tampered = self.dump_tables(wc)
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        self.assertEqual(self.dump_tables(wc), tampered)
        self.assertEqual(d28._receiver_rows(rc, ctx), receiver_rows)
        self.assertEqual(d27._file_digest(receiver["path"]), receiver_digest)
        wc.execute(
            "UPDATE stream_events SET payload_json=?,payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            (saved4[8], saved4[9]) + params,
        )
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        wc.execute(
            "UPDATE stream_events SET event_id='evt-b2b' WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=4",
            params,
        )
        tampered = self.dump_tables(wc)
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        self.assertEqual(self.dump_tables(wc), tampered)
        wc.execute(
            "UPDATE stream_events SET event_id=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=4",
            (saved4[1],) + params,
        )
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertEqual(d28._receiver_rows(rc, ctx), receiver_rows)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_permission_source_and_time_metadata_corruption_rejected(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        cp = d27._checkpoint_row(wc, instance, ctx)
        for column, altered in (
            ("permission_version", 7),
            ("source_principal_id", "principal-beta"),
            ("source_instance_id", "source-02"),
            ("occurred_at", "2026-01-02T00:00:00Z"),
            ("received_at", "2026-01-03T00:00:00Z"),
        ):
            original = wc.execute(
                f"SELECT {column} FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=3",
                params,
            ).fetchone()[0]
            wc.execute(
                f"UPDATE stream_events SET {column}=? WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=3",
                (altered,) + params,
            )
            tampered = self.dump_tables(wc)
            self.assert_page_rejected(stream, wc, ctx, page_size=2)
            self.assert_snapshot_rejected(stream, wc, ctx)
            self.assertEqual(self.dump_tables(wc), tampered)
            wc.execute(
                f"UPDATE stream_events SET {column}=? WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=3",
                (original,) + params,
            )
            self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
            self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
            self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_history_ledger_corruption_rejected_and_restored(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        original = wc.execute(
            "SELECT payload_hash FROM stream_event_identities WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a2'",
            params,
        ).fetchone()[0]
        wc.execute(
            "UPDATE stream_event_identities SET payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a2'",
            ("f" * 64,) + params,
        )
        tampered = self.dump_tables(wc)
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        self.assertEqual(self.dump_tables(wc), tampered)
        wc.execute(
            "UPDATE stream_event_identities SET payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a2'",
            (original,) + params,
        )
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_projection_missing_and_old_valid_version_rejected(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "two"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "bee"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        saved = d27._entity_row(wc, instance, ctx, "ent-a")
        wc.execute(
            "DELETE FROM stream_snapshot_entities WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND entity_id='ent-a'",
            params,
        )
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        d27._insert_entity_row(wc, instance, ctx, saved)
        old_hash = d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"})
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=1,state='active',value='one',"
            "last_event_id='evt-a1',last_sequence_no=1,last_event_type='entity.upsert',"
            "last_payload_hash=? WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            (old_hash,) + params,
        )
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            saved[1:] + params,
        )
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_checkpoint_tamper_and_missing_rejected(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "two"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        cp = d27._checkpoint_row(wc, instance, ctx)
        d27._set_checkpoint_digest(wc, instance, ctx, "0" * 64)
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        d27._set_checkpoint_digest(wc, instance, ctx, str(cp[4]))
        wc.execute(
            "DELETE FROM stream_audit_checkpoints WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
            params,
        )
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        wc.execute(
            "INSERT INTO stream_audit_checkpoints(server_instance_id,owner_id,"
            "character_id,pairing_id,stream_scope,instance_generation,audit_version,"
            "max_sequence_no,deletion_watermark,digest,identity_count,"
            "retained_event_count,entity_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            params + cp,
        )
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_watermark_and_huge_sequence_metadata_rejected_safely(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(p1["ok"])
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=2 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=0 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        wc.execute(
            "UPDATE stream_streams SET max_sequence_no=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (d25.SQLITE_INT_MAX,) + params,
        )
        tampered = self.dump_tables(wc)
        self.assert_page_rejected(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        self.assertEqual(self.dump_tables(wc), tampered)
        wc.execute(
            "UPDATE stream_streams SET max_sequence_no=3 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_generation_corruption_rejected_page_snapshot_and_write_no_refresh(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "two"),
            ],
        )
        instance, generation = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        cp = d27._checkpoint_row(wc, instance, ctx)
        wc.execute(
            "UPDATE stream_streams SET instance_generation=9 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        d28._expect_page_safety_failure(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx, safety=True)
        tampered = self.dump_tables(wc)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
                version=3, value="three", event_id="evt-a3", sequence_no=3,
            )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(self.dump_tables(wc), tampered)
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        wc.execute(
            "UPDATE stream_streams SET instance_generation=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (generation,) + params,
        )
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_out_of_page_missing_row_rejected_no_write_and_restore_resumes(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        p1 = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(p1["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        receiver_state = d28._receiver_rows(rc, ctx)
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        saved4 = d27._event_row(wc, instance, ctx, 4)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=4",
            params,
        )
        tampered = self.dump_tables(wc)
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_page_rejected(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        self.assertEqual(self.dump_tables(wc), tampered)
        self.assertEqual(d28._receiver_rows(rc, ctx), receiver_state)
        d27._insert_event_row(wc, instance, ctx, saved4)
        p2 = d25.fetch_page(stream, wc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertTrue(p2["ok"])
        self.assertEqual([e["sequence_no"] for e in p2["events"]], [3, 4])
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p2)["ok"])
        self.assertEqual(d28._receiver_rows(rc, ctx), (2, 4, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_multi_scope_isolation_profile_cleanup_and_incremental(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
            ],
        )
        self.seed(
            stream, wc, profile,
            [
                ("evt-p1", "entity.upsert", "ent-p", 1, "p-one"),
                ("evt-p2", "entity.upsert", "ent-p", 2, "p-two"),
            ],
        )
        d25.set_deletion_watermark(stream, wc, profile, 1, purge_events=True)
        prof_snap = d25.fetch_snapshot(stream, wc, profile)
        self.assertTrue(prof_snap["ok"])
        d25.append_event(
            stream, wc, profile, event_type="entity.upsert", entity_id="ent-p",
            version=3, value="p-three", event_id="evt-p3", sequence_no=3,
        )
        prof_page = d25.fetch_page(
            stream, wc, profile, cursor=prof_snap["snapshot"]["next_cursor"], page_size=2
        )
        self.assertTrue(prof_page["ok"])
        self.assertEqual([e["sequence_no"] for e in prof_page["events"]], [3])
        self.assertTrue(d25.apply_snapshot(receiver, rc, profile, prof_snap["snapshot"])["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, profile, prof_page)["ok"])
        prof_state = d28._receiver_rows(rc, profile)
        prof_snap_after = d25.fetch_snapshot(stream, wc, profile)
        instance, _ = d27._stream_instance(wc)
        params = d28._ctx_params(instance, ctx)
        saved = d27._event_row(wc, instance, ctx, 2)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=2",
            params,
        )
        self.assert_page_rejected(stream, wc, ctx, page_size=2)
        self.assert_snapshot_rejected(stream, wc, ctx)
        self.assertEqual(d25.fetch_snapshot(stream, wc, profile), prof_snap_after)
        self.assertEqual(
            d25.fetch_page(
                stream, wc, profile,
                cursor=prof_snap["snapshot"]["next_cursor"], page_size=2,
            ),
            prof_page,
        )
        self.assertEqual(d28._receiver_rows(rc, profile), prof_state)
        self.assertEqual(d28._receiver_rows(rc, ctx), (0, 0, 0))
        d27._insert_event_row(wc, instance, ctx, saved)
        self.assertTrue(d25.fetch_page(stream, wc, ctx, page_size=2)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_read_hook_error_interrupt_caller_transaction_and_no_lock_leak(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "two"),
            ],
        )
        digest = d27._file_digest(stream["path"])

        def error_hook(stage):
            if stage == "after_events":
                raise RuntimeError("secret-page-marker")

        with self.assertRaises(d25.PaginationSafetyError) as err:
            d25.fetch_page(stream, wc, ctx, page_size=2, read_hook=error_hook)
        self.assertNotIn("secret-page-marker", str(err.exception))
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d27._file_digest(stream["path"]), digest)
        self.assertTrue(d27._sidecars_absent(stream["path"]))

        def interrupt_hook(stage):
            if stage == "after_state":
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            d25.fetch_page(stream, wc, ctx, page_size=2, read_hook=interrupt_hook)
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d27._file_digest(stream["path"]), digest)
        caller = d25.open_connection(stream)
        try:
            caller.execute("BEGIN")
            caller.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            with self.assertRaises(d25.PaginationSafetyError):
                d25.fetch_page(stream, caller, ctx, page_size=2)
            self.assertTrue(caller.in_transaction)
        finally:
            if caller.in_transaction:
                caller.execute("ROLLBACK")
            d25.close_connection(caller)
        page = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(page["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_concurrent_reader_page_audit_handoff_and_new_commit_pages(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        baseline = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(baseline["ok"])
        thread, paused, release, state = d26._spawn_reader(
            stream, ctx, "page", pause_stage="after_state", page_size=2
        )
        try:
            self.assertTrue(paused.is_set())
            exc, elapsed, value = d26._busy_attempt(
                lambda: d25.append_event(
                    stream, wc, ctx, event_type="entity.upsert",
                    entity_id="ent-a", version=3, value="five",
                    event_id="evt-a5", sequence_no=5,
                )
            )
            self.assertIsInstance(exc, d25.PaginationBusyError)
            self.assertIsNone(value)
            self.assertGreaterEqual(elapsed, d26.BUSY_WAIT_MIN_SECONDS)
            self.assertLessEqual(elapsed, d26.BUSY_WAIT_MAX_SECONDS)
            self.assertTrue(paused.is_set())
            self.assertFalse(wc.in_transaction)
        finally:
            done = d26._finish_reader(thread, release, state)
        self.assertIsNone(done.get("error"))
        self.assertEqual(done["result"], baseline)
        self.assertFalse(done["in_transaction_after"])
        self.assertEqual(
            done["stages"],
            ["after_cursor_key", "after_instance", "after_state", "after_events", "before_return"],
        )
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="five", event_id="evt-a5", sequence_no=5,
        )
        p2 = d25.fetch_page(stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2)
        p3 = d25.fetch_page(stream, wc, ctx, cursor=p2["next_cursor"], page_size=2)
        self.assertTrue(p2["ok"] and p3["ok"])
        self.assertEqual([e["sequence_no"] for e in p2["events"]], [3, 4])
        self.assertEqual([e["sequence_no"] for e in p3["events"]], [5])
        for page in (baseline, p2, p3):
            self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
        self.assertEqual(d28._receiver_rows(rc, ctx), (2, 5, 1))
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "five")
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_report_validator_cli_redaction_named_scenarios_and_sentinel_cleanup(self) -> None:
        report = d28.run_page_audit_drill()
        d28.validate_page_audit_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(set(report["scenarios"]), set(d28.SCENARIO_NAMES))
        for name in d28.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertEqual(set(item["checks"]), set(d28.SCENARIO_CHECKS[name]))
            self.assertTrue(all(item["checks"].values()))
            self.assertEqual(set(item["summary"]), set(d28.SCENARIO_SUMMARY_KEYS[name]))
            self.assertTrue(d28._summary_success_valid(name, item["summary"]))
            for value in item["summary"].values():
                self.assertIs(type(value), int)
                self.assertGreaterEqual(value, 0)
        failure = d28._failure_report()
        d28.validate_page_audit_report(failure)
        self.assertEqual(failure["status"], "failed")

        def mutate(func):
            item = copy.deepcopy(report)
            func(item)
            with self.assertRaises(d28.PageAuditError):
                d28.validate_page_audit_report(item)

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
        mutate(lambda r: r.update({"limits": list(d28.FIXED_LIMITS[:-1])}))
        mutate(lambda r: r["scenarios"].pop(d28.SCENARIO_NAMES[0]))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]].update({"extra": True}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]].update({"passed": 1}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["checks"].pop("cleanup_ok"))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": 1}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": False}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["summary"].pop("valid_pages_accepted"))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["summary"].update({"valid_pages_accepted": True}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["summary"].update({"valid_pages_accepted": -1}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["summary"].update({"valid_pages_accepted": 1.5}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[0]]["summary"].update({"valid_pages_accepted": 1}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[1]]["summary"].update({"corruption_cases_rejected": 0}))
        mutate(lambda r: r["scenarios"][d28.SCENARIO_NAMES[2]]["summary"].update({"empty_pages_accepted": 0}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": False, "cleanup_scope": "current_drill_workspaces_only"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": True, "cleanup_scope": "all"}}))
        copy_report = copy.deepcopy(report)
        copy_report["scenarios"][d28.SCENARIO_NAMES[0]] = d28._scenario_failure(d28.SCENARIO_NAMES[0])
        copy_report["status"] = "failed"
        d28.validate_page_audit_report(copy_report)
        copy_report["status"] = "ok"
        with self.assertRaises(d28.PageAuditError):
            d28.validate_page_audit_report(copy_report)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = d28.main(["drill"])
        self.assertEqual(rc, 0)
        cli_report = json.loads(out.getvalue())
        d28.validate_page_audit_report(cli_report)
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
                rc = d28.main(argv)
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            d28.validate_page_audit_report(payload)
            self.assertEqual(payload["status"], "failed")
            self.assertNotIn("synthetic-argument", buf.getvalue())
        sentinel = lc.Workspace.create()
        try:
            sentinel_file = sentinel.work_root / "sentinel.txt"
            sentinel_file.write_text("unchanged", encoding="utf-8")
            d28.run_page_audit_drill()
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(sentinel_file.read_text(encoding="utf-8"), "unchanged")
        finally:
            sentinel.cleanup()


if __name__ == "__main__":
    unittest.main()
