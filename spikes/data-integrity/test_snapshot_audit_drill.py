#!/usr/bin/env python3
"""D27 权威事件与快照一致性审计专项测试（仅本地合成夹具）。"""
from __future__ import annotations

import contextlib
import copy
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

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import idempotent_write_drill as d22  # noqa: E402
import pagination_recovery_drill as d25  # noqa: E402
import snapshot_audit_drill as d27  # noqa: E402


class SnapshotAuditTests(unittest.TestCase):
    maxDiff = None

    def make_case(self):
        ws, anchors, stream, receiver = d25.create_d25_workspace([])
        holder: dict[str, sqlite3.Connection | None] = {}

        def final_cleanup():
            d27._cleanup_case(
                ws, stream, receiver, [holder.get("wc"), holder.get("rc")]
            )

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

    def test_no_cleanup_derivation_handles_duplicate_stale_and_tombstone_updates(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-aold", "entity.upsert", "ent-a", 1, "old"),
                ("evt-bdel", "entity.deleted", "ent-b", 2, None),
                ("evt-bdel2", "entity.deleted", "ent-b", 3, None),
                ("evt-bres", "entity.upsert", "ent-b", 4, "resurrect"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        body = snap["snapshot"]
        self.assertEqual(body["captured_sequence_no"], 8)
        self.assertEqual(body["deletion_watermark"], 0)
        entities = {e["entity_id"]: e for e in body["entities"]}
        self.assertEqual(entities["ent-a"]["version"], 2)
        self.assertEqual(entities["ent-a"]["value"], "three")
        self.assertEqual(entities["ent-a"]["last_event_id"], "evt-a2")
        self.assertEqual(entities["ent-a"]["last_sequence_no"], 3)
        self.assertEqual(entities["ent-b"]["state"], "deleted")
        self.assertEqual(entities["ent-b"]["version"], 3)
        self.assertEqual(entities["ent-b"]["last_event_id"], "evt-bdel2")
        self.assertEqual(entities["ent-b"]["last_sequence_no"], 7)
        ledger = {e["event_id"]: e for e in body["event_ledger"]}
        self.assertEqual(set(ledger), {"evt-a1", "evt-b1", "evt-a2", "evt-aold", "evt-bdel", "evt-bdel2", "evt-bres"})
        self.assertEqual(ledger["evt-a2"]["sequence_no"], 3)
        cp = d27._checkpoint_row(wc, instance, ctx)
        self.assertEqual(cp[2:], (8, 0, cp[4], 7, 8, 2))
        applied = d25.apply_snapshot(receiver, rc, ctx, body)
        self.assertTrue(applied["ok"])
        self.assertEqual(d27._receiver_counts(rc, ctx), (2, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_missing_event_and_payload_corruption_rejected_without_snapshot_or_writes(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        receiver_digest = d27._file_digest(receiver["path"])
        saved2 = d27._event_row(wc, instance, ctx, 2)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=2",
            params,
        )
        code = d27._expect_snapshot_failure(stream, wc, ctx)
        self.assertEqual(code, "schema_validation_failed")
        self.assertEqual(d27._receiver_counts(rc, ctx), (0, 0))
        self.assertEqual(d27._file_digest(receiver["path"]), receiver_digest)
        d27._insert_event_row(wc, instance, ctx, saved2)
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        saved_payload = wc.execute(
            "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            params,
        ).fetchone()[0]
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            ('{"entity_id":"ent-b","version":1,"value":"broken"}',) + params,
        )
        code = d27._expect_snapshot_failure(stream, wc, ctx)
        self.assertEqual(code, "schema_validation_failed")
        self.assertEqual(d27._receiver_counts(rc, ctx), (0, 0))
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            (saved_payload,) + params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_history_ledger_relation_and_checkpoint_tampering_rejected(self) -> None:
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
        params = d27._ctx_params(instance, ctx)
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=2 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a1'",
            params,
        )
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=1 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-b1'",
            params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=1 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a1'",
            params,
        )
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=2 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-b1'",
            params,
        )
        original_hash = wc.execute(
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
        self.assertEqual(
            d27._expect_snapshot_failure(
                stream, wc, ctx, expected_codes=("event_conflict",)
            ),
            "event_conflict",
        )
        wc.execute(
            "UPDATE stream_event_identities SET payload_hash=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a2'",
            (original_hash,) + params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        cp = d27._checkpoint_row(wc, instance, ctx)
        d27._set_checkpoint_digest(wc, instance, ctx, "0" * 64)
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        d27._set_checkpoint_digest(wc, instance, ctx, str(cp[4]))
        wc.execute(
            "DELETE FROM stream_audit_checkpoints WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
            params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        wc.execute(
            "INSERT INTO stream_audit_checkpoints(server_instance_id,owner_id,"
            "character_id,pairing_id,stream_scope,instance_generation,audit_version,"
            "max_sequence_no,deletion_watermark,digest,identity_count,"
            "retained_event_count,entity_count) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            d27._ctx_params(instance, ctx) + cp,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_projection_missing_and_valid_hash_rollback_rejected(self) -> None:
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
        params = d27._ctx_params(instance, ctx)
        saved_a = d27._entity_row(wc, instance, ctx, "ent-a")
        wc.execute(
            "DELETE FROM stream_snapshot_entities WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND entity_id='ent-a'",
            params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        d27._insert_entity_row(wc, instance, ctx, saved_a)
        old_hash = d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"})
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=1,state='active',value='one',"
            "last_event_id='evt-a1',last_sequence_no=1,last_event_type='entity.upsert',"
            "last_payload_hash=? WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            (old_hash,) + params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            saved_a[1:] + params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_multi_round_cleanup_reopen_bounded_evidence_and_incremental_receiver(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "purged-one-marker"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "purged-two-marker"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "mid-three-marker"),
                ("evt-bdel", "entity.deleted", "ent-b", 2, None),
                ("evt-a3", "entity.upsert", "ent-a", 3, "mid-five-marker"),
            ],
        )
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=4, value="kept-six", event_id="evt-a4", sequence_no=6,
        )
        d25.set_deletion_watermark(stream, wc, ctx, 4, purge_events=True)
        d25.set_deletion_watermark(stream, wc, ctx, 5, purge_events=False)
        d25.close_connection(wc)
        wc = d25.open_connection(stream)
        h["wc"] = wc
        instance, _ = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        body = snap["snapshot"]
        self.assertEqual(body["captured_sequence_no"], 6)
        self.assertEqual(body["deletion_watermark"], 5)
        self.assertEqual(
            [(e["entity_id"], e["version"], e["state"], e["value"]) for e in body["entities"]],
            [("ent-a", 4, "active", "kept-six"), ("ent-b", 2, "deleted", "")],
        )
        self.assertEqual(len(body["event_ledger"]), 6)
        rows = wc.execute(
            "SELECT sequence_no FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "ORDER BY sequence_no",
            params,
        ).fetchall()
        self.assertEqual(rows, [(5,), (6,)])
        cp = d27._checkpoint_row(wc, instance, ctx)
        self.assertEqual(cp[2:], (6, 5, cp[4], 6, 2, 2))
        evidence_text = repr(cp) + repr(
            wc.execute(
                "SELECT event_id,event_type,payload_hash,sequence_no FROM "
                "stream_event_identities WHERE server_instance_id=? AND owner_id=? "
                "AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchall()
        )
        for marker in ("purged-one-marker", "purged-two-marker", "mid-three-marker", "mid-five-marker"):
            self.assertNotIn(marker, evidence_text)
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, body)["ok"])
        self.assertEqual(d27._receiver_counts(rc, ctx), (2, 1))
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=5, value="kept-seven", event_id="evt-a7", sequence_no=7,
        )
        page = d25.fetch_page(
            stream, wc, ctx, cursor=body["next_cursor"], page_size=2
        )
        self.assertTrue(page["ok"])
        self.assertEqual([e["sequence_no"] for e in page["events"]], [7])
        applied_page = d25.apply_page(receiver, rc, ctx, page)
        self.assertTrue(applied_page["ok"], applied_page)
        state_a = d25.entity_state(receiver, rc, ctx, "ent-a")
        self.assertEqual((state_a["version"], state_a["state"], state_a["value"]), (5, "active", "kept-seven"))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_truncated_corruption_and_purge_false_prefix_audited(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        instance, _ = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        saved_a = d27._entity_row(wc, instance, ctx, "ent-a")
        old_hash = d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"})
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=1,state='active',value='one',"
            "last_event_id='evt-a1',last_sequence_no=1,last_event_type='entity.upsert',"
            "last_payload_hash=? WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            (old_hash,) + params,
        )
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        wc.execute(
            "UPDATE stream_snapshot_entities SET version=?,state=?,value=?,"
            "last_event_id=?,last_sequence_no=?,last_event_type=?,last_payload_hash=? "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=? AND entity_id='ent-a'",
            saved_a[1:] + params,
        )
        saved_payload = wc.execute(
            "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=3",
            params,
        ).fetchone()[0]
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=3",
            ('{"entity_id":"ent-a","version":9,"value":"bad"}',) + params,
        )
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=3",
            (saved_payload,) + params,
        )
        saved4 = d27._event_row(wc, instance, ctx, 4)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=4",
            params,
        )
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        d27._insert_event_row(wc, instance, ctx, saved4)
        cp = d27._checkpoint_row(wc, instance, ctx)
        d27._set_checkpoint_digest(wc, instance, ctx, "e" * 64)
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        d27._set_checkpoint_digest(wc, instance, ctx, str(cp[4]))
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=2 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a1'",
            params,
        )
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=1 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-b1'",
            params,
        )
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=1 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-a1'",
            params,
        )
        wc.execute(
            "UPDATE stream_event_identities SET sequence_no=2 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND event_id='evt-b1'",
            params,
        )
        # Watermark without purging leaves retained prefix rows; they are audited, not treated as gaps.
        d25.set_deletion_watermark(stream, wc, ctx, 4, purge_events=False)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["snapshot"]["deletion_watermark"], 4)
        self.assertEqual(
            wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone(),
            (2,),
        )
        cp = d27._checkpoint_row(wc, instance, ctx)
        self.assertEqual((cp[2], cp[3], cp[6]), (4, 4, 2))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_corrupt_source_then_watermark_advance_cannot_mask_gap_or_refresh(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        d25.set_deletion_watermark(stream, wc, ctx, 1, purge_events=True)
        instance, _ = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        saved2 = d27._event_row(wc, instance, ctx, 2)
        cp_before = d27._checkpoint_row(wc, instance, ctx)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=2",
            params,
        )
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        with self.assertRaises(d25.PaginationSafetyError):
            d25.set_deletion_watermark(stream, wc, ctx, 3, purge_events=True)
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp_before)
        self.assertEqual(
            wc.execute(
                "SELECT deletion_watermark FROM stream_streams WHERE "
                "server_instance_id=? AND owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchone(),
            (1,),
        )
        self.assertEqual(
            wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=2",
                params,
            ).fetchone(),
            (0,),
        )
        d27._insert_event_row(wc, instance, ctx, saved2)
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_cross_scope_corruption_isolated_and_profile_scope_audited(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        self.seed(
            stream, wc, ctx,
            [
                ("evt-m1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-m2", "entity.upsert", "ent-a", 2, "two"),
            ],
        )
        self.seed(
            stream, wc, profile,
            [
                ("evt-p1", "entity.upsert", "ent-p", 1, "pe-one"),
                ("evt-p2", "entity.upsert", "ent-p", 2, "pe-two"),
            ],
        )
        d25.set_deletion_watermark(stream, wc, profile, 1, purge_events=True)
        profile_snap = d25.fetch_snapshot(stream, wc, profile)
        self.assertTrue(profile_snap["ok"])
        instance, _ = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        saved = d27._event_row(wc, instance, ctx, 2)
        wc.execute(
            "DELETE FROM stream_events WHERE server_instance_id=? AND owner_id=? "
            "AND character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=2",
            params,
        )
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        self.assertEqual(d25.fetch_snapshot(stream, wc, profile), profile_snap)
        self.assertEqual(d27._receiver_counts(rc, ctx), (0, 0))
        d27._insert_event_row(wc, instance, ctx, saved)
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_instance_rotation_keeps_generation_checkpoints_isolated(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "two"),
            ],
        )
        old_instance, _ = d27._stream_instance(wc)
        old_cp = d27._checkpoint_row(wc, old_instance, ctx)
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        new_instance, generation = d27._stream_instance(wc)
        self.assertEqual((new_instance, generation), ("srv-instance-2", 2))
        empty = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(empty["ok"])
        self.assertEqual(empty["snapshot"]["captured_sequence_no"], 0)
        self.assertEqual(empty["snapshot"]["entities"], [])
        self.assertIsNone(d27._checkpoint_row(wc, new_instance, ctx))
        self.assertEqual(d27._checkpoint_row(wc, old_instance, ctx), old_cp)
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=1, value="new-one", event_id="evt-n1", sequence_no=1,
        )
        new_snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(new_snap["ok"])
        self.assertEqual(new_snap["snapshot"]["entities"][0]["value"], "new-one")
        self.assertNotEqual(d27._checkpoint_row(wc, new_instance, ctx)[4], old_cp[4])
        self.assertEqual(d27._checkpoint_row(wc, old_instance, ctx), old_cp)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_write_hook_error_and_interrupt_rollback_checkpoint_atomically(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        cp = d27._checkpoint_row(wc, instance, ctx)

        def abort_hook(stage):
            if stage == "before_commit":
                raise RuntimeError("secret-write-error")

        with self.assertRaises(d25.PaginationSafetyError):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
                version=2, value="three", event_id="evt-a2", sequence_no=3,
                write_hook=abort_hook,
            )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp)
        self.assertEqual(
            wc.execute(
                "SELECT COUNT(*) FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                d27._ctx_params(instance, ctx),
            ).fetchone(),
            (2,),
        )
        def interrupt_hook(stage):
            if stage == "before_commit":
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            d25.set_deletion_watermark(
                stream, wc, ctx, 1, purge_events=True, write_hook=interrupt_hook
            )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp)
        self.assertEqual(
            wc.execute(
                "SELECT deletion_watermark FROM stream_streams WHERE "
                "server_instance_id=? AND owner_id=? AND character_id=? "
                "AND pairing_id=? AND stream_scope=?",
                d27._ctx_params(instance, ctx),
            ).fetchone(),
            (0,),
        )
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=2, value="three", event_id="evt-a2", sequence_no=3,
        )
        d25.set_deletion_watermark(stream, wc, ctx, 1, purge_events=True)
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["snapshot"]["captured_sequence_no"], 3)
        self.assertEqual(snap["snapshot"]["deletion_watermark"], 1)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_read_hook_errors_stale_checkpoint_refusal_and_caller_transaction(self) -> None:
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
        cp = d27._checkpoint_row(wc, instance, ctx)
        digest = d27._file_digest(stream["path"])

        def read_error(stage):
            if stage == "after_event_rows":
                raise RuntimeError("secret-read-marker")

        with self.assertRaises(d25.PaginationSafetyError):
            d25.fetch_snapshot(stream, wc, ctx, read_hook=read_error)
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d27._file_digest(stream["path"]), digest)

        def read_interrupt(stage):
            if stage == "after_ledger":
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            d25.fetch_snapshot(stream, wc, ctx, read_hook=read_interrupt)
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d27._file_digest(stream["path"]), digest)
        d27._set_checkpoint_digest(wc, instance, ctx, "a" * 64)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
                version=3, value="three", event_id="evt-a3", sequence_no=3,
            )
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx)[4], "a" * 64)
        self.assertFalse(wc.in_transaction)
        d27._set_checkpoint_digest(wc, instance, ctx, str(cp[4]))
        caller = d25.open_connection(stream)
        try:
            caller.execute("BEGIN")
            caller.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            with self.assertRaises(d25.PaginationSafetyError):
                d25.fetch_snapshot(stream, caller, ctx)
            self.assertTrue(caller.in_transaction)
        finally:
            if caller.in_transaction:
                caller.execute("ROLLBACK")
            d25.close_connection(caller)
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_failed_audit_readonly_then_restore_resumes_projection(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        snap0 = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap0["ok"])
        saved = wc.execute(
            "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            params,
        ).fetchone()[0]
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            ('{"entity_id":"ent-b","version":1,"value":"damaged"}',) + params,
        )
        corrupt_digest = d27._file_digest(stream["path"])
        receiver_digest = d27._file_digest(receiver["path"])
        self.assertEqual(d27._expect_snapshot_failure(stream, wc, ctx), "schema_validation_failed")
        self.assertEqual(d27._file_digest(stream["path"]), corrupt_digest)
        self.assertEqual(d27._file_digest(receiver["path"]), receiver_digest)
        self.assertEqual(
            wc.execute(
                "SELECT payload_json FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=2",
                params,
            ).fetchone()[0],
            '{"entity_id":"ent-b","version":1,"value":"damaged"}',
        )
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND sequence_no=2",
            (saved,) + params,
        )
        restored = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(restored["ok"])
        self.assertEqual(restored["snapshot"], snap0["snapshot"])
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, restored["snapshot"])["ok"])
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert", entity_id="ent-a",
            version=3, value="four", event_id="evt-a3", sequence_no=4,
        )
        page = d25.fetch_page(stream, wc, ctx, cursor=restored["snapshot"]["next_cursor"], page_size=2)
        self.assertTrue(page["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
        state = d25.entity_state(receiver, rc, ctx, "ent-a")
        self.assertEqual((state["version"], state["value"]), (3, "four"))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_refresh_failure_rolls_back_entity_limit_and_internal_errors(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        for index in range(1, 33):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert",
                entity_id=f"ent-e{index:02d}", version=1, value=f"v{index}",
                event_id=f"evt-e{index:02d}", sequence_no=index,
            )
        instance, _ = d27._stream_instance(wc)
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        before = self.dump_tables(wc)
        cp_before = d27._checkpoint_row(wc, instance, ctx)
        with self.assertRaises(d25.PaginationSafetyError) as ctx_mgr:
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert",
                entity_id="ent-over", version=1, value="too-many",
                event_id="evt-over", sequence_no=33,
            )
        self.assertEqual(str(ctx_mgr.exception), "synthetic stream audit failed")
        self.assertFalse(wc.in_transaction)
        self.assertEqual(self.dump_tables(wc), before)
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp_before)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        other = d25.open_connection(stream)
        try:
            d25.append_event(
                stream, other, ctx, event_type="entity.upsert",
                entity_id="ent-e01", version=2, value="v-two",
                event_id="evt-e01b", sequence_no=33,
            )
            snap = d25.fetch_snapshot(stream, other, ctx)
            self.assertTrue(snap["ok"])
            self.assertEqual(snap["snapshot"]["captured_sequence_no"], 33)
            self.assertEqual(snap["snapshot"]["entities"][0]["version"], 2)
        finally:
            d25.close_connection(other)
        before = self.dump_tables(wc)
        cp_before = d27._checkpoint_row(wc, instance, ctx)
        original_refresh = d25._refresh_stream_audit_checkpoint
        try:
            def fail_request(*args, **kwargs):
                raise d25._RequestError("schema_validation_failed", 400, False)

            d25._refresh_stream_audit_checkpoint = fail_request
            with self.assertRaises(d25.PaginationSafetyError) as request_ctx:
                d25.append_event(
                    stream, wc, ctx, event_type="entity.upsert",
                    entity_id="ent-e02", version=2, value="v-two",
                    event_id="evt-e02b", sequence_no=34,
                )
            self.assertEqual(str(request_ctx.exception), "synthetic stream audit failed")
            self.assertFalse(wc.in_transaction)
            self.assertEqual(self.dump_tables(wc), before)
            self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp_before)
            self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
            self.assertTrue(d27._sidecars_absent(stream["path"]))

            def fail_internal(*args, **kwargs):
                raise RuntimeError("secret-refresh-marker")

            d25._refresh_stream_audit_checkpoint = fail_internal
            with self.assertRaises(d25.PaginationSafetyError) as internal_ctx:
                d25.append_event(
                    stream, wc, ctx, event_type="entity.upsert",
                    entity_id="ent-e02", version=2, value="v-two",
                    event_id="evt-e02b", sequence_no=34,
                )
            self.assertEqual(str(internal_ctx.exception), "synthetic stream write failed")
            self.assertNotIn("secret-refresh-marker", str(internal_ctx.exception))
            self.assertFalse(wc.in_transaction)
            self.assertEqual(self.dump_tables(wc), before)
            self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp_before)
            self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
            self.assertTrue(d27._sidecars_absent(stream["path"]))
            with self.assertRaises(d25.PaginationSafetyError):
                d25.set_deletion_watermark(
                    stream, wc, ctx, 2, purge_events=True
                )
            self.assertFalse(wc.in_transaction)
            self.assertEqual(self.dump_tables(wc), before)
            self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp_before)
            self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
            self.assertTrue(d27._sidecars_absent(stream["path"]))
        finally:
            d25._refresh_stream_audit_checkpoint = original_refresh
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert",
            entity_id="ent-e02", version=2, value="v-two",
            event_id="evt-e02b", sequence_no=34,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_huge_upper_bounds_constant_space_and_limit_vs_corruption(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
            ],
        )
        instance, _ = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        wc.execute(
            "UPDATE stream_streams SET max_sequence_no=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (d25.SQLITE_INT_MAX,) + params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (d25.SQLITE_INT_MAX - 1,) + params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (d25.SQLITE_INT_MAX,) + params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        wc.execute(
            "UPDATE stream_streams SET max_sequence_no=2,deletion_watermark=0 "
            "WHERE server_instance_id=? AND owner_id=? AND character_id=? "
            "AND pairing_id=? AND stream_scope=?",
            params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        # 33rd synthetic entity row is an over-limit classification without huge allocation.
        for index in range(1, 32):
            entity_id = f"ent-x{index:02d}"
            wc.execute(
                "INSERT INTO stream_snapshot_entities(server_instance_id,owner_id,"
                "character_id,pairing_id,stream_scope,entity_id,version,state,value,"
                "last_event_id,last_sequence_no,last_event_type,last_payload_hash) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                params + (
                    entity_id, 1, "active", "x", "evt-a1", 1,
                    "entity.upsert", d25._payload_hash(
                        {"entity_id": entity_id, "version": 1, "value": "x"}
                    ),
                ),
            )
        self.assertEqual(
            d27._expect_snapshot_failure(
                stream, wc, ctx, expected_codes=("payload_too_large",)
            ),
            "payload_too_large",
        )
        wc.execute(
            "DELETE FROM stream_snapshot_entities WHERE server_instance_id=? "
            "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
            "AND entity_id LIKE 'ent-x%'",
            params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        # Direct helper numeric upper-limit classification (no DB value beyond signed int64).
        with self.assertRaises(d25._RequestError) as over:
            d25._audit_stream_rows(
                wc, instance, 1, ctx, d25.SQLITE_INT_MAX + 1, 0,
                [], [], [], verify_checkpoint=False,
            )
        self.assertEqual((over.exception.code, over.exception.http_status), ("payload_too_large", 413))
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=3 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        with self.assertRaises(d25.PaginationSafetyError):
            d25.fetch_snapshot(stream, wc, ctx)
        self.assertFalse(wc.in_transaction)
        wc.execute(
            "UPDATE stream_streams SET deletion_watermark=0 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_stream_generation_and_retained_metadata_digest_guards(self) -> None:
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
        instance, generation = d27._stream_instance(wc)
        params = d27._ctx_params(instance, ctx)
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        original_cp = d27._checkpoint_row(wc, instance, ctx)

        # Stream row generation mismatch must reject reads and writes and never refresh evidence.
        wc.execute(
            "UPDATE stream_streams SET instance_generation=9 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        d27._expect_snapshot_safety_failure(stream, wc, ctx)
        tampered = self.dump_tables(wc)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert",
                entity_id="ent-a", version=3, value="four",
                event_id="evt-a4", sequence_no=4,
            )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(self.dump_tables(wc), tampered)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        with self.assertRaises(d25.PaginationSafetyError):
            d25.set_deletion_watermark(stream, wc, ctx, 1, purge_events=True)
        self.assertFalse(wc.in_transaction)
        self.assertEqual(self.dump_tables(wc), tampered)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        wc.execute(
            "UPDATE stream_streams SET instance_generation=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (generation,) + params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])

        # Checkpoint generation mismatch is rejected and writes refuse without refreshing it.
        wc.execute(
            "UPDATE stream_audit_checkpoints SET instance_generation=9 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        cp_tampered = self.dump_tables(wc)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert",
                entity_id="ent-a", version=3, value="four",
                event_id="evt-a4", sequence_no=4,
            )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(self.dump_tables(wc), cp_tampered)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        wc.execute(
            "UPDATE stream_audit_checkpoints SET instance_generation=? WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=?",
            (generation,) + params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), original_cp)

        # Format-valid metadata fields not affecting payload_hash are covered by the digest.
        metadata_cases = (
            ("source_principal_id", "principal-beta"),
            ("source_instance_id", "source-02"),
            ("permission_version", 7),
            ("occurred_at", "2026-01-02T00:00:00Z"),
            ("received_at", "2026-01-03T00:00:00Z"),
        )
        for column, altered in metadata_cases:
            original = wc.execute(
                f"SELECT {column} FROM stream_events WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=2",
                params,
            ).fetchone()[0]
            wc.execute(
                f"UPDATE stream_events SET {column}=? WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=2",
                (altered,) + params,
            )
            self.assertEqual(
                d27._expect_snapshot_failure(stream, wc, ctx),
                "schema_validation_failed",
            )
            wc.execute(
                f"UPDATE stream_events SET {column}=? WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=? "
                "AND sequence_no=2",
                (original,) + params,
            )
            self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
            self.assertEqual(d27._checkpoint_row(wc, instance, ctx), original_cp)

        d25.set_deletion_watermark(stream, wc, ctx, 1, purge_events=True)
        cp_truncated = d27._checkpoint_row(wc, instance, ctx)
        wc.execute(
            "UPDATE stream_events SET permission_version=9 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=2",
            params,
        )
        self.assertEqual(
            d27._expect_snapshot_failure(stream, wc, ctx),
            "schema_validation_failed",
        )
        tampered = self.dump_tables(wc)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert",
                entity_id="ent-a", version=3, value="four",
                event_id="evt-a4", sequence_no=4,
            )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(self.dump_tables(wc), tampered)
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp_truncated)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        wc.execute(
            "UPDATE stream_events SET permission_version=1 WHERE "
            "server_instance_id=? AND owner_id=? AND character_id=? AND pairing_id=? "
            "AND stream_scope=? AND sequence_no=2",
            params,
        )
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertEqual(d27._checkpoint_row(wc, instance, ctx), cp_truncated)
        evidence_text = repr(d27._checkpoint_row(wc, instance, ctx)) + repr(
            wc.execute(
                "SELECT * FROM stream_audit_checkpoints WHERE server_instance_id=? "
                "AND owner_id=? AND character_id=? AND pairing_id=? AND stream_scope=?",
                params,
            ).fetchall()
        )
        for raw in ("principal-alpha", "source-01", "2026-01-01T00:00:00Z"):
            self.assertNotIn(raw, evidence_text)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_report_validator_strict_types_values_limits_tampering_and_failure_template(self) -> None:
        report = d27.run_snapshot_audit_drill()
        d27.validate_snapshot_audit_report(report)
        self.assertEqual(report["status"], "ok")
        failure = d27._failure_report()
        d27.validate_snapshot_audit_report(failure)
        self.assertEqual(failure["status"], "failed")
        def mutate(func):
            item = copy.deepcopy(report)
            func(item)
            with self.assertRaises(d27.SnapshotAuditError):
                d27.validate_snapshot_audit_report(item)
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
        mutate(lambda r: r.update({"limits": list(d27.FIXED_LIMITS[:-1])}))
        mutate(lambda r: r.update({"limits": ["x"] * len(d27.FIXED_LIMITS)}))
        mutate(lambda r: r["scenarios"].pop(d27.SCENARIO_NAMES[0]))
        mutate(lambda r: r["scenarios"].__setitem__("extra", r["scenarios"][d27.SCENARIO_NAMES[0]]))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]].update({"extra": True}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]].update({"passed": 1}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["checks"].pop("cleanup_ok"))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": 1}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": False}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["summary"].pop("valid_snapshots_accepted"))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["summary"].update({"valid_snapshots_accepted": True}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["summary"].update({"valid_snapshots_accepted": -1}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["summary"].update({"valid_snapshots_accepted": 1.5}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["summary"].update({"valid_snapshots_accepted": 5}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[0]]["summary"].update({"metadata_failures_detected": 0}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[1]]["summary"].update({"generation_mismatches_rejected": 0}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[2]]["summary"].update({"refresh_failures_rolled_back": 0}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[1]]["summary"].update({"cleanup_rounds_verified": 2}))
        mutate(lambda r: r["scenarios"][d27.SCENARIO_NAMES[2]]["summary"].update({"write_aborts_rolled_back": 0}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": False, "cleanup_scope": "current_drill_workspaces_only"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": True, "cleanup_scope": "all"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": 1, "cleanup_scope": "current_drill_workspaces_only"}}))
        copy_report = copy.deepcopy(report)
        copy_report["scenarios"][d27.SCENARIO_NAMES[0]] = d27._scenario_failure(d27.SCENARIO_NAMES[0])
        copy_report["status"] = "failed"
        d27.validate_snapshot_audit_report(copy_report)
        copy_report["status"] = "ok"
        with self.assertRaises(d27.SnapshotAuditError):
            d27.validate_snapshot_audit_report(copy_report)

    def test_cli_drill_json_redaction_invalid_args_and_no_echo(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = d27.main(["drill"])
        self.assertEqual(rc, 0)
        report = json.loads(out.getvalue())
        d27.validate_snapshot_audit_report(report)
        self.assertEqual(report["status"], "ok")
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
                rc = d27.main(argv)
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            d27.validate_snapshot_audit_report(payload)
            self.assertEqual(payload["status"], "failed")
            self.assertNotIn("synthetic-argument", buf.getvalue())

    def test_named_scenarios_exact_checks_summary_sentinel_and_residue_cleanup(self) -> None:
        sentinel = lc.Workspace.create()
        try:
            sentinel_file = sentinel.work_root / "sentinel.txt"
            sentinel_file.write_text("unchanged", encoding="utf-8")
            report = d27.run_snapshot_audit_drill()
            self.assertEqual(report["format"], d27.REPORT_FORMAT)
            self.assertEqual(report["format_version"], d27.REPORT_VERSION)
            self.assertEqual(set(report["scenarios"]), set(d27.SCENARIO_NAMES))
            self.assertEqual(
                report["cleanup"],
                {"workspace_removed": True, "cleanup_scope": "current_drill_workspaces_only"},
            )
            for name in d27.SCENARIO_NAMES:
                item = report["scenarios"][name]
                self.assertTrue(item["passed"])
                self.assertEqual(set(item["checks"]), set(d27.SCENARIO_CHECKS[name]))
                self.assertTrue(all(item["checks"].values()))
                self.assertEqual(set(item["summary"]), set(d27.SCENARIO_SUMMARY_KEYS[name]))
                self.assertTrue(d27._summary_success_valid(name, item["summary"]))
                for value in item["summary"].values():
                    self.assertIs(type(value), int)
                    self.assertGreaterEqual(value, 0)
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(sentinel_file.read_text(encoding="utf-8"), "unchanged")
            d27.validate_snapshot_audit_report(report)
            dumped = json.dumps(report, ensure_ascii=False, sort_keys=True)
            self.assertNotIn("/", dumped)
            self.assertNotIn("\\", dumped)
            for token in (
                "owner-alpha", "character-alpha", "pairing-alpha", "principal-alpha",
                "source-01", "evt-", "ent-", "srv-", "cur.", "secret-", "SELECT ", "sqlite",
            ):
                self.assertNotIn(token, dumped)
        finally:
            sentinel.cleanup()


if __name__ == "__main__":
    unittest.main()
