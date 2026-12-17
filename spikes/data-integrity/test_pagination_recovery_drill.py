#!/usr/bin/env python3
"""D25 增量事件分页接收与快照恢复专项测试（仅本地合成夹具）。"""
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

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import idempotent_write_drill as d22  # noqa: E402
import pagination_recovery_drill as d25  # noqa: E402


class PaginationRecoveryTests(unittest.TestCase):
    maxDiff = None

    def make_case(self, ctx=None):
        ws, anchors, stream, receiver = d25.create_d25_workspace([])
        holder: dict[str, sqlite3.Connection | None] = {}
        cleanup: dict[str, object] = {}

        def final_cleanup():
            for key in ("sc", "rc"):
                d25.close_connection(holder.get(key))
            cleanup["receiver"] = d25.cleanup_store(receiver)
            cleanup["stream"] = d25.cleanup_store(stream)
            try:
                ws.cleanup()
            except Exception:
                cleanup["ws"] = False
            else:
                cleanup["ws"] = not os.path.lexists(ws.root)

        self.addCleanup(final_cleanup)
        holder["sc"] = d25.open_connection(stream)
        holder["rc"] = d25.open_connection(receiver)
        if ctx is None:
            ctx = d25.make_context(
                "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
            )
        return ws, anchors, stream, receiver, holder, ctx

    @staticmethod
    def seed(stream, sc, ctx, specs):
        for seq, spec in enumerate(specs, 1):
            event_id, event_type, entity_id, version, value = spec
            d25.append_event(
                stream,
                sc,
                ctx,
                event_type=event_type,
                entity_id=entity_id,
                version=version,
                value=value,
                event_id=event_id,
                sequence_no=seq,
            )

    def test_cursor_binding_opacity_scope_isolation_and_input_validation(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        profile = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha", "profile.events")
        pair2 = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha-2", "memory.events")
        char2 = d25.make_context("owner-alpha", "character-alpha-2", "pairing-char2", "memory.events")
        beta = d25.make_context("owner-beta", "character-beta", "pairing-beta", "memory.events")
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-a1", "entity.upsert", "ent-shared", 1, "main1"),
            ("evt-a2", "entity.upsert", "ent-m2", 1, "main2"),
        ])
        self.seed(stream, sc, profile, [
            ("evt-p1", "entity.upsert", "ent-shared", 1, "profile1"),
        ])
        self.seed(stream, sc, pair2, [
            ("evt-q1", "entity.upsert", "ent-q", 1, "pair2"),
        ])
        self.seed(stream, sc, char2, [
            ("evt-c1", "entity.upsert", "ent-c", 1, "char2"),
        ])
        p_main = d25.fetch_page(stream, sc, ctx, page_size=2)
        p_profile = d25.fetch_page(stream, sc, profile, page_size=2)
        p_pair2 = d25.fetch_page(stream, sc, pair2, page_size=2)
        p_char2 = d25.fetch_page(stream, sc, char2, page_size=2)
        self.assertTrue(p_main["ok"])
        self.assertEqual(len(p_main["events"]), 2)
        self.assertEqual([e["sequence_no"] for e in p_main["events"]], [1, 2])
        cursor = p_main["next_cursor"]
        self.assertTrue(cursor.startswith("cur."))
        self.assertNotIn(cursor, {"evt-a1", "evt-a2", "ent-shared", "1", "2"})
        self.assertNotIn("evt-a1", cursor)
        self.assertNotIn("ent-shared", cursor)
        self.assertNotEqual(cursor, p_profile["next_cursor"])
        self.assertNotEqual(cursor, p_pair2["next_cursor"])
        self.assertNotEqual(cursor, p_char2["next_cursor"])
        self.assertNotEqual(p_main["next_cursor"], p_main["events"][0]["envelope"]["event_id"])
        # Cursor binding rejects cross-scope / cross-pairing / cross-character / cross-owner.
        for other in (profile, pair2, char2, beta):
            rejected = d25.fetch_page(stream, sc, other, cursor=cursor, page_size=2)
            self.assertFalse(rejected["ok"])
            self.assertEqual(rejected["code"], "resync_required")
            self.assertTrue(rejected.get("snapshot_required"))
        tampered = cursor[:-1] + ("0" if cursor[-1] != "0" else "1")
        for bad_cursor in ("cur.unknown.bad", tampered, "", "not-a-cursor", cursor + "x"):
            rejected = d25.fetch_page(stream, sc, ctx, cursor=bad_cursor, page_size=2)
            self.assertEqual(rejected["code"], "resync_required")
            self.assertTrue(rejected.get("snapshot_required"))
        for bad_size in (0, 6, True, False, "2", None):
            bad = d25.fetch_page(stream, sc, ctx, page_size=bad_size)
            self.assertEqual(bad["code"], "invalid_request")
        # Context / permission failures are stable and do not touch state.
        inactive = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events",
            permission_active=False,
        )
        self.assertEqual(d25.fetch_page(stream, sc, inactive, page_size=2)["code"], "permission_denied")
        wrong_char = d25.make_context("owner-alpha", "character-alpha-2", "pairing-alpha", "memory.events")
        self.assertEqual(d25.fetch_page(stream, sc, wrong_char, page_size=2)["code"], "permission_denied")
        wrong_scope = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha-2", "profile.events")
        self.assertEqual(d25.fetch_page(stream, sc, wrong_scope, page_size=2)["code"], "permission_denied")
        self.assertEqual(d25.fetch_page(stream, sc, {"owner_id": "owner-alpha"})["code"], "unauthenticated")
        # Actual projections are independent even with the same entity id.
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p_main)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, profile, p_profile)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, pair2, p_pair2)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, char2, p_char2)["ok"])
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-shared")["value"], "main1")
        self.assertEqual(d25.entity_state(receiver, rc, profile, "ent-shared")["value"], "profile1")
        self.assertEqual(d25.entity_state(receiver, rc, pair2, "ent-q")["value"], "pair2")
        self.assertEqual(d25.entity_state(receiver, rc, char2, "ent-c")["value"], "char2")
        self.assertEqual(d25.receiver_state(receiver, rc, beta)["state_rows"], 0)
        # Cross-scope page application and tampered next_cursor reject without changes.
        profile_before = d25.receiver_state(receiver, rc, profile)
        cross_page = d25.apply_page(receiver, rc, profile, p_main)
        self.assertEqual(cross_page["code"], "resync_required")
        self.assertTrue(cross_page.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, profile), profile_before)
        bad_page = json.loads(json.dumps(p_main))
        bad_page["next_cursor"] = tampered
        bad_res = d25.apply_page(receiver, rc, ctx, bad_page)
        self.assertEqual(bad_res["code"], "resync_required")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 2)
        # Source and anchors remain intact after reads/writes.
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_multi_page_close_reopen_replay_and_tail_page_real_rows(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc = h["sc"]
        self.seed(stream, sc, ctx, [
            ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-a2", "entity.upsert", "ent-b", 1, "two"),
            ("evt-a3", "entity.upsert", "ent-a", 2, "one2"),
            ("evt-a4", "entity.upsert", "ent-b", 2, "two2"),
            ("evt-a5", "entity.upsert", "ent-c", 1, "three"),
        ])
        source_digest = d25._file_digest(stream["path"])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, h["rc"], ctx, p1)["ok"])
        d25.close_connection(h["rc"])
        h["rc"] = d25.open_connection(receiver)
        rc = h["rc"]
        p2 = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        a2 = d25.apply_page(receiver, rc, ctx, p2)
        self.assertTrue(a2["ok"])
        self.assertEqual((a2["applied"], a2["duplicates"], a2["last_sequence_no"]), (2, 0, 4))
        before = d25.receiver_state(receiver, rc, ctx)
        ent_before = d25.entity_state(receiver, rc, ctx, "ent-a")
        replay = d25.apply_page(receiver, rc, ctx, p2)
        self.assertTrue(replay["replayed"])
        self.assertEqual((replay["applied"], replay["duplicates"]), (0, 2))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), before)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a"), ent_before)
        p3 = d25.fetch_page(stream, sc, ctx, cursor=p2["next_cursor"], page_size=2)
        a3 = d25.apply_page(receiver, rc, ctx, p3)
        self.assertEqual((a3["applied"], a3["last_sequence_no"]), (1, 5))
        state = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (state["projection_rows"], state["active_rows"], state["dedup_rows"], state["last_sequence_no"], state["state_rows"]),
            (3, 3, 5, 5, 1),
        )
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "one2")
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-c")["value"], "three")
        tail = d25.fetch_page(stream, sc, ctx, cursor=p3["next_cursor"], page_size=2)
        self.assertEqual(tail["events"], [])
        self.assertFalse(tail["has_more"])
        self.assertEqual(tail["next_cursor"], p3["next_cursor"])
        tail_res = d25.apply_page(receiver, rc, ctx, tail)
        self.assertTrue(tail_res["replayed"])
        self.assertEqual(tail_res["applied"], 0)
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state)
        self.assertEqual(d25._file_digest(stream["path"]), source_digest)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_out_of_order_missing_page_and_sequence_gap_reject_no_skip(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-a2", "entity.upsert", "ent-a", 2, "two"),
            ("evt-a3", "entity.upsert", "ent-a", 3, "three"),
            ("evt-a4", "entity.upsert", "ent-a", 4, "four"),
            ("evt-a5", "entity.upsert", "ent-a", 5, "five"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        p2 = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        p3 = d25.fetch_page(stream, sc, ctx, cursor=p2["next_cursor"], page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        state_before = d25.receiver_state(receiver, rc, ctx)
        ent_before = d25.entity_state(receiver, rc, ctx, "ent-a")
        out_of_order = d25.apply_page(receiver, rc, ctx, p3)
        self.assertEqual(out_of_order["code"], "resync_required")
        self.assertTrue(out_of_order.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state_before)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a"), ent_before)
        # Missing first event of a page leaves a sequence gap.
        missing = json.loads(json.dumps(p2))
        missing["events"] = missing["events"][1:]
        missing_res = d25.apply_page(receiver, rc, ctx, missing)
        self.assertEqual(missing_res["code"], "resync_required")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state_before)
        # Non-contiguous within-page order rejects.
        unordered = json.loads(json.dumps(p2))
        unordered["events"] = [p2["events"][1], p2["events"][0]]
        unordered_res = d25.apply_page(receiver, rc, ctx, unordered)
        self.assertEqual(unordered_res["code"], "resync_required")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state_before)
        # Applying page2 then page3 works in order, no skip.
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p2)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p3)["ok"])
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 5)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "five")
        # Source stream with a missing row (not watermark purge) requires snapshot.
        ws2, anchors2, stream2, receiver2 = d25.create_d25_workspace([])
        self.addCleanup(lambda: (d25.cleanup_store(receiver2), d25.cleanup_store(stream2), ws2.cleanup()))
        sc2 = d25.open_connection(stream2)
        try:
            self.seed(stream2, sc2, ctx, [
                ("evt-b1", "entity.upsert", "ent-b", 1, "one"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "two"),
                ("evt-b3", "entity.upsert", "ent-b", 3, "three"),
            ])
            c1 = d25.fetch_page(stream2, sc2, ctx, page_size=1)
            sc2.execute("BEGIN IMMEDIATE")
            sc2.execute("DELETE FROM stream_events WHERE sequence_no=2")
            sc2.execute("COMMIT")
            gap = d25.fetch_page(stream2, sc2, ctx, cursor=c1["next_cursor"], page_size=1)
            self.assertEqual(gap["code"], "resync_required")
            self.assertTrue(gap.get("snapshot_required"))
        finally:
            d25.close_connection(sc2)

    def test_duplicate_event_no_extra_effect_conflict_and_payload_digest(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-m1", "entity.upsert", "ent-m", 1, "m1"),
            ("evt-m2", "entity.upsert", "ent-m", 2, "m2"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        before = d25.receiver_state(receiver, rc, ctx)
        ent_before = d25.entity_state(receiver, rc, ctx, "ent-m")
        # Same event id + same canonical payload/hash appears again at next stream sequence.
        d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-m", version=2, value="m2", event_id="evt-m2", sequence_no=3)
        dup_page = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertEqual(dup_page["events"][0]["envelope"]["event_id"], "evt-m2")
        dup_res = d25.apply_page(receiver, rc, ctx, dup_page)
        self.assertTrue(dup_res["ok"])
        self.assertEqual((dup_res["applied"], dup_res["duplicates"], dup_res["replayed"]), (0, 1, False))
        after_dup = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(after_dup["last_sequence_no"], 3)
        self.assertEqual(after_dup["projection_rows"], before["projection_rows"])
        self.assertEqual(after_dup["dedup_rows"], before["dedup_rows"])
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-m"), ent_before)
        dup_replay = d25.apply_page(receiver, rc, ctx, dup_page)
        self.assertTrue(dup_replay["replayed"])
        self.assertEqual((dup_replay["applied"], dup_replay["duplicates"]), (0, 1))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), after_dup)
        # New event page, then same event_id with different payload/hash conflicts.
        d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-n", version=1, value="n1", event_id="evt-n1", sequence_no=4)
        p4 = d25.fetch_page(stream, sc, ctx, cursor=dup_page["next_cursor"], page_size=2)
        conflict = json.loads(json.dumps(p4))
        conflict["events"][0]["envelope"]["event_id"] = "evt-m1"
        conflict_res = d25.apply_page(receiver, rc, ctx, conflict)
        self.assertEqual(conflict_res["code"], "event_conflict")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), after_dup)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-n"), None)
        # Actual payload digest mismatch rejects before any write.
        for mutate in ("payload", "hash"):
            bad = json.loads(json.dumps(p4))
            if mutate == "payload":
                bad["events"][0]["envelope"]["payload"]["value"] = "tampered"
            else:
                bad["events"][0]["envelope"]["payload_hash"] = "0" * 64
            bad_res = d25.apply_page(receiver, rc, ctx, bad)
            self.assertEqual(bad_res["code"], "schema_validation_failed")
            self.assertEqual(d25.receiver_state(receiver, rc, ctx), after_dup)
        ok = d25.apply_page(receiver, rc, ctx, p4)
        self.assertTrue(ok["ok"])
        self.assertEqual((ok["applied"], ok["last_sequence_no"]), (1, 4))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["dedup_rows"], 3)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-n")["value"], "n1")

    def test_stale_update_and_tombstone_resurrect_rejected_actual_rows(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        profile = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha", "profile.events")
        pair2 = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha-2", "memory.events")
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, profile, [
            ("evt-u1", "entity.upsert", "ent-shared", 1, "one"),
            ("evt-u2", "entity.upsert", "ent-shared", 2, "two"),
            ("evt-u3", "entity.upsert", "ent-shared", 1, "stale"),
        ])
        self.seed(stream, sc, pair2, [
            ("evt-t1", "entity.upsert", "ent-t", 1, "alive"),
            ("evt-t2", "entity.deleted", "ent-t", 2, None),
            ("evt-t3", "entity.upsert", "ent-t", 3, "resurrect"),
        ])
        pp1 = d25.fetch_page(stream, sc, profile, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, profile, pp1)["ok"])
        pp2 = d25.fetch_page(stream, sc, profile, cursor=pp1["next_cursor"], page_size=2)
        p_before = d25.receiver_state(receiver, rc, profile)
        ent_before = d25.entity_state(receiver, rc, profile, "ent-shared")
        stale = d25.apply_page(receiver, rc, profile, pp2)
        self.assertEqual(stale["code"], "version_conflict")
        self.assertEqual(d25.receiver_state(receiver, rc, profile), p_before)
        self.assertEqual(d25.entity_state(receiver, rc, profile, "ent-shared"), ent_before)
        self.assertEqual(ent_before["version"], 2)
        self.assertEqual(ent_before["value"], "two")
        snap = d25.fetch_snapshot(stream, sc, profile)["snapshot"]
        self.assertEqual(snap["captured_sequence_no"], 3)
        self.assertEqual(snap["entities"][0]["version"], 2)
        self.assertTrue(d25.apply_snapshot(receiver, rc, profile, snap)["ok"])
        after_snap = d25.receiver_state(receiver, rc, profile)
        self.assertEqual(after_snap["last_sequence_no"], 3)
        self.assertEqual(d25.entity_state(receiver, rc, profile, "ent-shared")["value"], "two")
        self.assertEqual(d25.entity_state(receiver, rc, profile, "ent-shared")["version"], 2)
        # Tombstone cannot be resurrected by incremental upsert.
        q1 = d25.fetch_page(stream, sc, pair2, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, pair2, q1)["ok"])
        tomb = d25.entity_state(receiver, rc, pair2, "ent-t")
        self.assertEqual((tomb["version"], tomb["state"], tomb["value"]), (2, "deleted", ""))
        q2 = d25.fetch_page(stream, sc, pair2, cursor=q1["next_cursor"], page_size=2)
        q_before = d25.receiver_state(receiver, rc, pair2)
        resurrect = d25.apply_page(receiver, rc, pair2, q2)
        self.assertEqual(resurrect["code"], "state_conflict")
        self.assertEqual(d25.receiver_state(receiver, rc, pair2), q_before)
        self.assertEqual(d25.entity_state(receiver, rc, pair2, "ent-t"), tomb)
        snap2 = d25.fetch_snapshot(stream, sc, pair2)["snapshot"]
        self.assertEqual(snap2["entities"][0]["state"], "deleted")
        self.assertTrue(d25.apply_snapshot(receiver, rc, pair2, snap2)["ok"])
        final_tomb = d25.entity_state(receiver, rc, pair2, "ent-t")
        self.assertEqual((final_tomb["version"], final_tomb["state"], final_tomb["value"]), (2, "deleted", ""))

    def test_deletion_watermark_gap_resync_page_mismatch_and_snapshot_resume(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-w1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-w2", "entity.upsert", "ent-a", 2, "two"),
            ("evt-w3", "entity.upsert", "ent-b", 1, "three"),
            ("evt-w4", "entity.upsert", "ent-b", 2, "four"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        state2 = d25.receiver_state(receiver, rc, ctx)
        d25.set_deletion_watermark(stream, sc, ctx, 3, purge_events=True)
        gap = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertEqual(gap["code"], "resync_required")
        self.assertTrue(gap.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state2)
        snap = d25.fetch_snapshot(stream, sc, ctx)["snapshot"]
        self.assertEqual((snap["captured_sequence_no"], snap["deletion_watermark"]), (4, 3))
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, snap)["ok"])
        state4 = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (state4["last_sequence_no"], state4["deletion_watermark"], state4["projection_rows"], state4["dedup_rows"]),
            (4, 3, 2, 4),
        )
        d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-a", version=3, value="five", event_id="evt-w5", sequence_no=5)
        p5 = d25.fetch_page(stream, sc, ctx, cursor=snap["next_cursor"], page_size=2)
        self.assertEqual(p5["deletion_watermark"], 3)
        self.assertEqual(p5["events"][0]["sequence_no"], 5)
        # Receiver rejects a page whose deletion watermark jumps without snapshot evidence.
        key = d25._store_meta(sc, "cursor_key")
        instance_id, generation = d25._stream_instance(sc)
        forged_cursor = d25._encode_cursor(key, ctx, instance_id, generation, 5, 4)
        forged = json.loads(json.dumps(p5))
        forged["deletion_watermark"] = 4
        forged["next_cursor"] = forged_cursor
        forged_res = d25.apply_page(receiver, rc, ctx, forged)
        self.assertEqual(forged_res["code"], "resync_required")
        self.assertTrue(forged_res.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state4)
        ok = d25.apply_page(receiver, rc, ctx, p5)
        self.assertTrue(ok["ok"])
        self.assertEqual((ok["applied"], ok["last_sequence_no"], ok["deletion_watermark"]), (1, 5, 3))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["projection_rows"], 2)
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["dedup_rows"], 5)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "five")

    def test_server_instance_rotation_resync_new_generation_snapshot_and_old_rejected(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-i1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-i2", "entity.upsert", "ent-a", 2, "two"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        old_snapshot = d25.fetch_snapshot(stream, sc, ctx)["snapshot"]
        state_old = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(d25.rotate_server_instance(stream, sc, "srv-instance-2"), 2)
        rejected = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        self.assertEqual(rejected["code"], "resync_required")
        self.assertTrue(rejected.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state_old)
        new_snapshot = d25.fetch_snapshot(stream, sc, ctx)["snapshot"]
        self.assertEqual((new_snapshot["instance_generation"], new_snapshot["captured_sequence_no"]), (2, 0))
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, new_snapshot)["ok"])
        new_state = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (new_state["instance_generation"], new_state["projection_rows"], new_state["dedup_rows"], new_state["last_sequence_no"]),
            (2, 0, 0, 0),
        )
        old_rejected = d25.apply_snapshot(receiver, rc, ctx, old_snapshot)
        self.assertEqual(old_rejected["code"], "resync_required")
        self.assertTrue(old_rejected.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), new_state)
        d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-new", version=1, value="fresh", event_id="evt-n1", sequence_no=1)
        pn = d25.fetch_page(stream, sc, ctx, cursor=new_snapshot["next_cursor"], page_size=2)
        self.assertEqual(pn["server_instance_id"], "srv-instance-2")
        self.assertEqual(pn["instance_generation"], 2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, pn)["ok"])
        final_state = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual((final_state["projection_rows"], final_state["last_sequence_no"]), (1, 1))
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-new")["value"], "fresh")
        self.assertIsNone(d25.entity_state(receiver, rc, ctx, "ent-a"))

    def test_trusted_snapshot_restore_duplicate_stale_cross_scope_invalid_and_incremental(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        profile = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha", "profile.events")
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-s1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-s2", "entity.upsert", "ent-a", 2, "two"),
            ("evt-s3", "entity.upsert", "ent-b", 1, "three"),
            ("evt-s4", "entity.deleted", "ent-b", 2, None),
        ])
        self.seed(stream, sc, profile, [
            ("evt-p1", "entity.upsert", "ent-p", 1, "profile"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        snapshot = d25.fetch_snapshot(stream, sc, ctx)["snapshot"]
        snap_before_state = d25.receiver_state(receiver, rc, ctx)
        applied = d25.apply_snapshot(receiver, rc, ctx, snapshot)
        self.assertTrue(applied["ok"])
        self.assertEqual((applied["applied_entities"], applied["captured_sequence_no"]), (2, 4))
        restored = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (restored["projection_rows"], restored["active_rows"], restored["deleted_rows"], restored["dedup_rows"], restored["last_sequence_no"], restored["cursor"]),
            (2, 1, 1, 4, 4, snapshot["next_cursor"]),
        )
        self.assertNotEqual(restored, snap_before_state)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-b")["state"], "deleted")
        dup = d25.apply_snapshot(receiver, rc, ctx, snapshot)
        self.assertTrue(dup["replayed"])
        self.assertEqual(dup["applied_entities"], 0)
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), restored)
        d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-c", version=1, value="four", event_id="evt-s5", sequence_no=5)
        p5 = d25.fetch_page(stream, sc, ctx, cursor=snapshot["next_cursor"], page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p5)["ok"])
        state5 = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual((state5["projection_rows"], state5["dedup_rows"], state5["last_sequence_no"]), (3, 5, 5))
        stale = d25.apply_snapshot(receiver, rc, ctx, snapshot)
        self.assertEqual(stale["code"], "resync_required")
        self.assertTrue(stale.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state5)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-c")["value"], "four")
        profile_snap = d25.fetch_snapshot(stream, sc, profile)["snapshot"]
        cross_a = d25.apply_snapshot(receiver, rc, ctx, profile_snap)
        cross_b = d25.apply_snapshot(receiver, rc, profile, snapshot)
        self.assertEqual(cross_a["code"], "resync_required")
        self.assertEqual(cross_b["code"], "resync_required")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state5)
        tampered_value = json.loads(json.dumps(snapshot))
        tampered_value["entities"][0]["value"] = "tampered"
        tampered_digest = json.loads(json.dumps(snapshot))
        tampered_digest["snapshot_digest"] = "0" * 64
        tampered_hash = json.loads(json.dumps(snapshot))
        tampered_hash["entities"][0]["last_payload_hash"] = "0" * 64
        tampered_version = json.loads(json.dumps(snapshot))
        tampered_version["format_version"] = True
        for bad in (tampered_value, tampered_digest, tampered_hash, tampered_version):
            res = d25.apply_snapshot(receiver, rc, ctx, bad)
            self.assertEqual(res["code"], "schema_validation_failed")
            self.assertEqual(d25.receiver_state(receiver, rc, ctx), state5)
        bad_cursor = json.loads(json.dumps(snapshot))
        bad_cursor["next_cursor"] = "cur.bad"
        self.assertEqual(d25.apply_snapshot(receiver, rc, ctx, bad_cursor)["code"], "resync_required")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state5)

    def test_page_transaction_fault_rollback_and_keyboard_interrupt_preserve_all(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-f1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-f2", "entity.upsert", "ent-b", 1, "two"),
            ("evt-f3", "entity.upsert", "ent-a", 2, "three"),
            ("evt-f4", "entity.upsert", "ent-b", 2, "four"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        p2 = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        before_state = d25.receiver_state(receiver, rc, ctx)
        before_a = d25.entity_state(receiver, rc, ctx, "ent-a")
        before_b = d25.entity_state(receiver, rc, ctx, "ent-b")
        for stage in ("after_begin", "after_event_apply", "before_commit"):
            def hook(current, target=stage):
                if current == target:
                    raise RuntimeError("secret synthetic fault-marker")
            result = d25.apply_page(receiver, rc, ctx, p2, fault_hook=hook)
            self.assertFalse(result["ok"])
            self.assertEqual(result["code"], "synthetic_failure")
            self.assertNotIn("fault-marker", json.dumps(result))
            self.assertFalse(rc.in_transaction)
            self.assertEqual(d25.receiver_state(receiver, rc, ctx), before_state)
            self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a"), before_a)
            self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-b"), before_b)
        def interrupt_hook(stage):
            if stage == "after_event_apply":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            d25.apply_page(receiver, rc, ctx, p2, fault_hook=interrupt_hook)
        self.assertFalse(rc.in_transaction)
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), before_state)
        ok = d25.apply_page(receiver, rc, ctx, p2)
        self.assertTrue(ok["ok"])
        self.assertEqual((ok["applied"], ok["last_sequence_no"]), (2, 4))
        final = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (final["projection_rows"], final["dedup_rows"], final["last_sequence_no"]),
            (2, 4, 4),
        )
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["version"], 2)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-b")["value"], "four")

    def test_after_commit_response_loss_reopen_replay_no_duplicate(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-r1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-r2", "entity.upsert", "ent-b", 1, "two"),
            ("evt-r3", "entity.upsert", "ent-a", 2, "three"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        p2 = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=2)
        def after_commit_hook(stage):
            if stage == "after_commit":
                raise RuntimeError("secret response-lost-marker")
        lost = d25.apply_page(receiver, rc, ctx, p2, fault_hook=after_commit_hook)
        self.assertFalse(lost["ok"])
        self.assertEqual(lost["code"], "synthetic_failure")
        self.assertNotIn("response-lost-marker", json.dumps(lost))
        self.assertFalse(rc.in_transaction)
        committed = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (committed["projection_rows"], committed["dedup_rows"], committed["last_sequence_no"], committed["cursor"]),
            (2, 3, 3, p2["next_cursor"]),
        )
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "three")
        d25.close_connection(rc)
        h["rc"] = d25.open_connection(receiver)
        rc = h["rc"]
        replay = d25.apply_page(receiver, rc, ctx, p2)
        self.assertTrue(replay["replayed"])
        self.assertEqual((replay["applied"], replay["duplicates"]), (0, 1))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), committed)
        again = d25.apply_page(receiver, rc, ctx, p2)
        self.assertTrue(again["replayed"])
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), committed)

    def test_snapshot_transaction_fault_rollback_and_interrupt_preserve_old_state(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-x1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-x2", "entity.upsert", "ent-b", 1, "two"),
            ("evt-x3", "entity.upsert", "ent-a", 2, "three"),
        ])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        snapshot = d25.fetch_snapshot(stream, sc, ctx)["snapshot"]
        before_state = d25.receiver_state(receiver, rc, ctx)
        before_a = d25.entity_state(receiver, rc, ctx, "ent-a")
        before_b = d25.entity_state(receiver, rc, ctx, "ent-b")
        for stage in ("after_begin", "snapshot_after_clear", "snapshot_after_insert", "before_commit"):
            def hook(current, target=stage):
                if current == target:
                    raise RuntimeError("secret snapshot-fault-marker")
            result = d25.apply_snapshot(receiver, rc, ctx, snapshot, fault_hook=hook)
            self.assertFalse(result["ok"])
            self.assertEqual(result["code"], "synthetic_failure")
            self.assertNotIn("snapshot-fault-marker", json.dumps(result))
            self.assertFalse(rc.in_transaction)
            self.assertEqual(d25.receiver_state(receiver, rc, ctx), before_state)
            self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a"), before_a)
            self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-b"), before_b)
        def interrupt_hook(stage):
            if stage == "snapshot_after_clear":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            d25.apply_snapshot(receiver, rc, ctx, snapshot, fault_hook=interrupt_hook)
        self.assertFalse(rc.in_transaction)
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), before_state)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a"), before_a)
        ok = d25.apply_snapshot(receiver, rc, ctx, snapshot)
        self.assertTrue(ok["ok"])
        self.assertFalse(ok["replayed"])
        final = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (final["projection_rows"], final["dedup_rows"], final["last_sequence_no"], final["cursor"]),
            (2, 3, 3, snapshot["next_cursor"]),
        )
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["version"], 2)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-b")["value"], "two")

    def test_guard_boundaries_caller_transaction_links_sidecars_cleanup_and_sentinel(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-g1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-g2", "entity.upsert", "ent-a", 2, "two"),
        ])
        source_digest = d25._file_digest(stream["path"])
        p1 = d25.fetch_page(stream, sc, ctx, page_size=1)
        p2 = d25.fetch_page(stream, sc, ctx, cursor=p1["next_cursor"], page_size=1)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p1)["ok"])
        state1 = d25.receiver_state(receiver, rc, ctx)
        # Live caller transaction is rejected without rollback or mutation.
        rc.execute("BEGIN IMMEDIATE")
        rc.execute("CREATE TABLE caller_sentinel(v TEXT)")
        rc.execute("INSERT INTO caller_sentinel VALUES('keep')")
        with self.assertRaises(d25.PaginationSafetyError):
            d25.apply_page(receiver, rc, ctx, p2)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.apply_snapshot(receiver, rc, ctx, d25.fetch_snapshot(stream, sc, ctx)["snapshot"])
        self.assertTrue(rc.in_transaction)
        self.assertEqual(rc.execute("SELECT v FROM caller_sentinel").fetchone(), ("keep",))
        rc.execute("ROLLBACK")
        self.assertFalse(rc.in_transaction)
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), state1)
        # Role mismatch and raw/foreign handles are rejected without changes.
        with self.assertRaises(d25.PaginationValidationError):
            d25.apply_page(stream, sc, ctx, p2)
        with self.assertRaises(d25.PaginationValidationError):
            d25.apply_snapshot(stream, sc, ctx, d25.fetch_snapshot(stream, sc, ctx)["snapshot"])
        with self.assertRaises(d25.PaginationValidationError):
            d25.open_connection(str(receiver["path"]))
        bad_handle = dict(receiver)
        bad_handle["extra"] = True
        with self.assertRaises(d25.PaginationSafetyError):
            d25.open_connection(bad_handle)
        bad_path = dict(receiver)
        bad_path["path"] = stream["path"]
        with self.assertRaises(d25.PaginationSafetyError):
            d25.open_connection(bad_path)
        bad_token = dict(receiver)
        bad_token["token"] = object()
        with self.assertRaises(d25.PaginationSafetyError):
            d25.open_connection(bad_token)
        self.assertFalse(d25.cleanup_store(str(receiver["path"])))
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p2)["ok"])
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 2)
        self.assertEqual(d25._file_digest(stream["path"]), source_digest)
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        # Close connections then test hardlink/sidecar/symlink protections and cleanup.
        d25.close_connection(rc)
        h["rc"] = None
        d25.close_connection(sc)
        h["sc"] = None
        alias = ws.work_root / "alias-d25.bin"
        os.link(receiver["path"], alias)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.open_connection(receiver)
        self.assertFalse(d25.cleanup_store(receiver))
        self.assertTrue(os.path.lexists(receiver["path"]))
        self.assertTrue(os.path.lexists(alias))
        os.unlink(alias)
        local_sentinel = ws.work_root / "local-sentinel.txt"
        local_sentinel.write_text("keep", encoding="utf-8")
        journal_link = Path(str(receiver["path"]) + "-journal")
        os.symlink(local_sentinel, journal_link)
        with self.assertRaises(d25.PaginationSafetyError):
            d25.open_connection(receiver)
        self.assertFalse(d25.cleanup_store(receiver))
        self.assertEqual(local_sentinel.read_text(encoding="utf-8"), "keep")
        self.assertTrue(os.path.islink(journal_link))
        self.assertTrue(os.path.lexists(receiver["path"]))
        os.unlink(journal_link)
        sidecar = Path(str(receiver["path"]) + "-wal")
        sidecar.write_text("wal", encoding="utf-8")
        with self.assertRaises(d25.PaginationSafetyError):
            d25.open_connection(receiver)
        self.assertFalse(d25.cleanup_store(receiver))
        self.assertTrue(sidecar.exists())
        os.unlink(sidecar)
        self.assertTrue(d25.cleanup_store(receiver))
        self.assertTrue(d25.cleanup_store(stream))
        ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))
        # Unrelated sentinel workspace stays intact across the complete drill.
        sentinel_ws = lc.Workspace.create()
        try:
            sentinel_file = sentinel_ws.work_root / "sentinel.txt"
            sentinel_file.write_text("unchanged", encoding="utf-8")
            report = d25.run_pagination_recovery_drill()
            self.assertEqual(report["status"], "ok")
            self.assertTrue(report["cleanup"]["workspace_removed"])
            self.assertTrue(sentinel_ws.root.exists())
            self.assertEqual(sentinel_file.read_text(encoding="utf-8"), "unchanged")
        finally:
            sentinel_ws.cleanup()

    def test_report_validator_strict_types_values_limits_tampering_and_failure_template(self) -> None:
        report = d25.run_pagination_recovery_drill()
        d25.validate_pagination_recovery_report(report)
        self.assertEqual(report["status"], "ok")
        failure = d25._failure_report()
        d25.validate_pagination_recovery_report(failure)
        self.assertEqual(failure["status"], "failed")
        self.assertFalse(failure["cleanup"]["workspace_removed"])
        def mutate(func):
            copy_report = copy.deepcopy(report)
            func(copy_report)
            with self.assertRaises(d25.PaginationValidationError):
                d25.validate_pagination_recovery_report(copy_report)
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
        mutate(lambda r: r.update({"limits": list(d25.FIXED_LIMITS[:-1])}))
        mutate(lambda r: r.update({"limits": ["other"] * len(d25.FIXED_LIMITS)}))
        mutate(lambda r: r["scenarios"].pop(d25.SCENARIO_NAMES[0]))
        mutate(lambda r: r["scenarios"].__setitem__("extra", r["scenarios"][d25.SCENARIO_NAMES[0]]))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]].update({"extra": True}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]].update({"passed": 1}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["checks"].pop("cleanup_ok"))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": 1}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": False}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["summary"].pop("dedup_rows"))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["summary"].update({"dedup_rows": True}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["summary"].update({"dedup_rows": -1}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["summary"].update({"dedup_rows": 1.5}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[0]]["summary"].update({"dedup_rows": 99}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[1]]["summary"].update({"snapshots_applied": 0}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[1]]["summary"].update({"snapshot_history_identities": 0}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[2]]["summary"].update({"duplicate_event_no_effect": 0}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[2]]["summary"].update({"replay_conflict_rejections": 0}))
        mutate(lambda r: r["scenarios"][d25.SCENARIO_NAMES[2]]["summary"].update({"cross_scope_page_binding_rejections": 0}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": False, "cleanup_scope": "current_drill_workspaces_only"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": True, "cleanup_scope": "all"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": 1, "cleanup_scope": "current_drill_workspaces_only"}}))
        # A failed scenario can have zero/partial summary values but must be failed.
        copy_report = copy.deepcopy(report)
        copy_report["scenarios"][d25.SCENARIO_NAMES[0]] = d25._scenario_failure(d25.SCENARIO_NAMES[0])
        copy_report["status"] = "failed"
        d25.validate_pagination_recovery_report(copy_report)
        copy_report["status"] = "ok"
        with self.assertRaises(d25.PaginationValidationError):
            d25.validate_pagination_recovery_report(copy_report)

    def test_named_scenarios_exact_checks_summary_and_cli_redaction(self) -> None:
        report = d25.run_pagination_recovery_drill()
        self.assertEqual(report["format"], d25.REPORT_FORMAT)
        self.assertEqual(report["format_version"], d25.REPORT_VERSION)
        self.assertEqual(set(report["scenarios"]), set(d25.SCENARIO_NAMES))
        self.assertEqual(report["cleanup"], {
            "workspace_removed": True,
            "cleanup_scope": "current_drill_workspaces_only",
        })
        for name in d25.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertEqual(set(item["checks"]), set(d25.SCENARIO_CHECKS[name]))
            self.assertTrue(all(item["checks"].values()))
            self.assertEqual(set(item["summary"]), set(d25.SCENARIO_SUMMARY_KEYS[name]))
            self.assertTrue(d25._summary_success_valid(name, item["summary"]))
            for value in item["summary"].values():
                self.assertIs(type(value), int)
                self.assertGreaterEqual(value, 0)
        dumped = json.dumps(report, ensure_ascii=False, sort_keys=True)
        self.assertEqual(d25.validate_pagination_recovery_report(report), None)
        self.assertNotIn("/", dumped)
        self.assertNotIn("\\", dumped)
        for token in (
            "owner-alpha", "character-alpha", "pairing-alpha", "principal-alpha",
            "source-01", "evt-", "ent-", "srv-", "cur.", "synthetic_failure",
            "SELECT ", "sqlite", str(d25.lc.RUNTIME_DIR),
        ):
            self.assertNotIn(token, dumped)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = d25.main(["drill"])
        self.assertEqual(rc, 0)
        cli_report = json.loads(out.getvalue())
        d25.validate_pagination_recovery_report(cli_report)
        self.assertEqual(cli_report["status"], "ok")
        self.assertNotIn("/Volumes", out.getvalue())
        self.assertNotIn("cur.", out.getvalue())
        for argv in (
            ["drill", "synthetic-argument"],
            ["test", "synthetic-argument"],
            ["dr", "synthetic-argument"],
            ["unknown", "synthetic-argument"],
            [],
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = d25.main(argv)
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            d25.validate_pagination_recovery_report(payload)
            self.assertEqual(payload["status"], "failed")
            self.assertNotIn("synthetic-argument", buf.getvalue())
            self.assertNotIn("drill", payload["scenarios"][d25.SCENARIO_NAMES[0]]["checks"])


    def test_snapshot_history_ledger_fresh_replay_conflict_and_identity_forget_rewrite(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-h1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-h2", "entity.upsert", "ent-a", 2, "two"),
        ])
        hash1 = d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"})
        hash2 = d25._payload_hash({"entity_id": "ent-a", "version": 2, "value": "two"})
        snap_res = d25.fetch_snapshot(stream, sc, ctx)
        self.assertTrue(snap_res["ok"])
        snapshot = snap_res["snapshot"]
        self.assertEqual(
            snapshot["event_ledger"],
            [
                {"event_id": "evt-h1", "event_type": "entity.upsert", "payload_hash": hash1, "sequence_no": 1},
                {"event_id": "evt-h2", "event_type": "entity.upsert", "payload_hash": hash2, "sequence_no": 2},
            ],
        )
        applied = d25.apply_snapshot(receiver, rc, ctx, snapshot)
        self.assertTrue(applied["ok"])
        fresh = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (fresh["projection_rows"], fresh["dedup_rows"], fresh["last_sequence_no"], fresh["cursor"]),
            (1, 2, 2, snapshot["next_cursor"]),
        )
        dedup_rows = rc.execute(
            "SELECT event_id,event_type,payload_hash,sequence_no FROM event_dedup ORDER BY sequence_no"
        ).fetchall()
        self.assertEqual(dedup_rows, [
            ("evt-h1", "entity.upsert", hash1, 1),
            ("evt-h2", "entity.upsert", hash2, 2),
        ])
        # Fresh receiver from snapshot recognizes historical E1 replay without extra effect.
        d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-a", version=1, value="one", event_id="evt-h1", sequence_no=3)
        p3 = d25.fetch_page(stream, sc, ctx, cursor=snapshot["next_cursor"], page_size=2)
        self.assertTrue(p3["ok"] and p3["events"][0]["envelope"]["event_id"] == "evt-h1")
        dup = d25.apply_page(receiver, rc, ctx, p3)
        self.assertTrue(dup["ok"])
        self.assertEqual((dup["applied"], dup["duplicates"], dup["last_sequence_no"]), (0, 1, 3))
        st3 = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual((st3["projection_rows"], st3["dedup_rows"]), (1, 2))
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "two")
        # New valid event at seq4 gives a valid cursor/page to craft E1 with a different valid hash/version/entity.
        d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-new", version=1, value="new", event_id="evt-new", sequence_no=4)
        p4 = d25.fetch_page(stream, sc, ctx, cursor=p3["next_cursor"], page_size=2)
        self.assertTrue(p4["ok"] and p4["events"][0]["sequence_no"] == 4)
        conflict = json.loads(json.dumps(p4))
        conflict["events"][0]["envelope"]["event_id"] = "evt-h1"
        conflict["events"][0]["envelope"]["payload"] = {
            "entity_id": "ent-b",
            "version": 9,
            "value": "evil",
        }
        conflict["events"][0]["envelope"]["payload_hash"] = d25._payload_hash(
            conflict["events"][0]["envelope"]["payload"]
        )
        st_before_conflict = d25.receiver_state(receiver, rc, ctx)
        ent_before_conflict = d25.entity_state(receiver, rc, ctx, "ent-a")
        conflict_res = d25.apply_page(receiver, rc, ctx, conflict)
        self.assertEqual(conflict_res["code"], "event_conflict")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), st_before_conflict)
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a"), ent_before_conflict)
        self.assertIsNone(d25.entity_state(receiver, rc, ctx, "ent-b"))
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p4)["ok"])
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-new")["value"], "new")
        # Authoritative stream refuses same event_id with different hash/type.
        with self.assertRaises(d25.PaginationValidationError):
            d25.append_event(stream, sc, ctx, event_type="entity.upsert", entity_id="ent-c", version=1, value="other", event_id="evt-h1", sequence_no=5)
        with self.assertRaises(d25.PaginationValidationError):
            d25.append_event(stream, sc, ctx, event_type="entity.deleted", entity_id="ent-c", version=2, event_id="evt-h1", sequence_no=5)
        snap_after = d25.fetch_snapshot(stream, sc, ctx)
        self.assertTrue(snap_after["ok"])
        self.assertEqual(len(snap_after["snapshot"]["event_ledger"]), 3)
        self.assertEqual(snap_after["snapshot"]["event_ledger"][0]["payload_hash"], hash1)
        # Ledger validation is enforced even when proof digest is recomputed.
        key = d25._store_meta(sc, "cursor_key")
        bad_ledger = json.loads(json.dumps(snap_after["snapshot"]))
        reordered = bad_ledger["event_ledger"]
        reordered[1], reordered[2] = reordered[2], reordered[1]
        body = {k: bad_ledger[k] for k in d25.SNAPSHOT_FIELDS if k != "snapshot_digest"}
        bad_ledger["snapshot_digest"] = d25._snapshot_digest(key, body)
        before_bad = d25.receiver_state(receiver, rc, ctx)
        bad_res = d25.apply_snapshot(receiver, rc, ctx, bad_ledger)
        self.assertEqual(bad_res["code"], "schema_validation_failed")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), before_bad)
        # Directly corrupted authoritative stream cannot yield a trusted conflicting snapshot.
        sc.execute("BEGIN IMMEDIATE")
        sc.execute(
            "INSERT INTO stream_events(server_instance_id,owner_id,character_id,pairing_id,stream_scope,sequence_no,event_id,event_type,source_principal_id,source_instance_id,permission_version,occurred_at,received_at,payload_json,payload_hash) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                "srv-instance-1", "owner-alpha", "character-alpha", "pairing-alpha", "memory.events",
                5, "evt-h1", "entity.upsert", "principal-alpha", "source-01", 1,
                d25.SNAPSHOT_FIXED_TIME, d25.SNAPSHOT_FIXED_TIME,
                '{"entity_id":"ent-conflict","value":"bad","version":1}', "f" * 64,
            ),
        )
        sc.execute("UPDATE stream_streams SET max_sequence_no=5")
        sc.execute("COMMIT")
        conflicted_snap = d25.fetch_snapshot(stream, sc, ctx)
        self.assertFalse(conflicted_snap["ok"])
        self.assertEqual(conflicted_snap["code"], "event_conflict")
        self.assertNotIn("snapshot", conflicted_snap)
        # Same-generation snapshot cannot forget or rewrite existing receiver identities.
        ws2, anchors2, stream2, receiver2, h2, ctx2 = self.make_case()
        sc2, rc2 = h2["sc"], h2["rc"]
        self.seed(stream2, sc2, ctx2, [
            ("evt-f1", "entity.upsert", "ent-a", 1, "one"),
            ("evt-f2", "entity.upsert", "ent-a", 2, "two"),
        ])
        p_f = d25.fetch_page(stream2, sc2, ctx2, page_size=2)
        self.assertTrue(d25.apply_page(receiver2, rc2, ctx2, p_f)["ok"])
        snap_f = d25.fetch_snapshot(stream2, sc2, ctx2)["snapshot"]
        state_f = d25.receiver_state(receiver2, rc2, ctx2)
        ent_f = d25.entity_state(receiver2, rc2, ctx2, "ent-a")
        rc2.execute("BEGIN IMMEDIATE")
        rc2.execute(
            "INSERT INTO event_dedup(owner_id,character_id,pairing_id,stream_scope,event_id,event_type,payload_hash,sequence_no,applied_at) VALUES(?,?,?,?,?,?,?,?,?)",
            ("owner-alpha", "character-alpha", "pairing-alpha", "memory.events", "evt-extra", "entity.upsert", "3" * 64, 3, d25.SNAPSHOT_FIXED_TIME),
        )
        rc2.execute("COMMIT")
        in_extra = d25.receiver_state(receiver2, rc2, ctx2)
        forget = d25.apply_snapshot(receiver2, rc2, ctx2, snap_f)
        self.assertEqual(forget["code"], "resync_required")
        self.assertTrue(forget.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver2, rc2, ctx2), in_extra)
        self.assertEqual(d25.entity_state(receiver2, rc2, ctx2, "ent-a"), ent_f)
        self.assertIsNotNone(
            rc2.execute("SELECT 1 FROM event_dedup WHERE event_id='evt-extra'").fetchone()
        )
        rc2.execute("BEGIN IMMEDIATE")
        rc2.execute("DELETE FROM event_dedup WHERE event_id='evt-extra'")
        rc2.execute("COMMIT")
        rc2.execute("BEGIN IMMEDIATE")
        rc2.execute("UPDATE event_dedup SET payload_hash=? WHERE event_id='evt-f1'", ("4" * 64,))
        rc2.execute("COMMIT")
        in_rewrite = d25.receiver_state(receiver2, rc2, ctx2)
        rewrite = d25.apply_snapshot(receiver2, rc2, ctx2, snap_f)
        self.assertEqual(rewrite["code"], "resync_required")
        self.assertTrue(rewrite.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver2, rc2, ctx2), in_rewrite)
        self.assertEqual(
            rc2.execute("SELECT payload_hash FROM event_dedup WHERE event_id='evt-f1'").fetchone(),
            ("4" * 64,),
        )
        rc2.execute("BEGIN IMMEDIATE")
        rc2.execute(
            "UPDATE event_dedup SET payload_hash=? WHERE event_id='evt-f1'",
            (d25._payload_hash({"entity_id": "ent-a", "version": 1, "value": "one"}),),
        )
        rc2.execute("COMMIT")
        restored = d25.apply_snapshot(receiver2, rc2, ctx2, snap_f)
        self.assertTrue(restored["ok"])
        after_restore = d25.receiver_state(receiver2, rc2, ctx2)
        self.assertEqual(after_restore["dedup_rows"], 2)
        self.assertEqual(d25.entity_state(receiver2, rc2, ctx2, "ent-a"), ent_f)
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        self.assertTrue(d22.verify_workspace_anchors(anchors2))

    def test_cursor_canonical_base64_http_status_strict_and_page_scope_binding(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        profile = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha", "profile.events")
        pair2 = d25.make_context("owner-alpha", "character-alpha", "pairing-alpha-2", "memory.events")
        sc, rc = h["sc"], h["rc"]
        self.seed(stream, sc, ctx, [
            ("evt-m1", "entity.upsert", "ent-m", 1, "main1"),
            ("evt-m2", "entity.upsert", "ent-m", 2, "main2"),
        ])
        self.seed(stream, sc, profile, [
            ("evt-s1", "entity.upsert", "ent-s", 1, "profile1"),
            ("evt-s2", "entity.upsert", "ent-s", 2, "profile2"),
        ])
        self.seed(stream, sc, pair2, [
            ("evt-q1", "entity.upsert", "ent-q", 1, "pair1"),
            ("evt-q2", "entity.upsert", "ent-q", 2, "pair2"),
        ])
        p_main = d25.fetch_page(stream, sc, ctx, page_size=2)
        p_profile = d25.fetch_page(stream, sc, profile, page_size=2)
        p_pair2 = d25.fetch_page(stream, sc, pair2, page_size=2)
        self.assertTrue(p_main["ok"] and p_profile["ok"] and p_pair2["ok"])
        cursor = p_main["next_cursor"]
        key = d25._store_meta(sc, "cursor_key")
        self.assertIsNotNone(d25._decode_cursor(cursor, key))
        parts = cursor.split(".")
        enc, sig = parts[1], parts[2]
        bad_tokens = [
            f"cur.{enc}!{'.'}{sig}",
            f"cur.{enc}=={'.'}{sig}",
            f"cur.{enc}={'.'}{sig}",
            f"cur.{enc[:-1]}*.{sig}",
            f"cur.{enc[:5]} {enc[5:]}.{sig}",
            f"cur.{enc}\n.{sig}",
            f"cur.{enc[:5]}+{enc[6:]}.{sig}",
            f"cur.{enc[:5]}/{enc[6:]}.{sig}",
            f"cur.{enc}.{sig.upper()}",
            f"cur.{enc}.{'0' * 31}",
        ]
        unused_bits = {0: 0, 2: 2, 3: 4}.get(len(enc) % 4, 0)
        if unused_bits:
            alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
            idx = alphabet.index(enc[-1])
            low_mask = (1 << unused_bits) - 1
            alt_idx = (idx & ~low_mask) | (((idx & low_mask) + 1) & low_mask)
            if alt_idx == idx:
                alt_idx = idx ^ 1
            alt_enc = enc[:-1] + alphabet[alt_idx]
            self.assertNotEqual(alt_enc, enc)
            bad_tokens.append(f"cur.{alt_enc}.{sig}")
        for bad in bad_tokens:
            with self.subTest(cursor=bad[:16]):
                self.assertNotEqual(bad, cursor)
                self.assertIsNone(d25._decode_cursor(bad, key))
                rejected = d25.fetch_page(stream, sc, ctx, cursor=bad, page_size=2)
                self.assertFalse(rejected["ok"])
                self.assertEqual(rejected["code"], "resync_required")
                self.assertTrue(rejected.get("snapshot_required"))
        # http_status strictly int; 200.0 must not pass.
        bad_http = json.loads(json.dumps(p_main))
        bad_http["http_status"] = 200.0
        http_res = d25.apply_page(receiver, rc, ctx, bad_http)
        self.assertEqual(http_res["code"], "schema_validation_failed")
        empty_state = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual((empty_state["state_rows"], empty_state["projection_rows"], empty_state["dedup_rows"]), (0, 0, 0))
        # Missing/malformed page proof and wrong proof do not apply anything.
        no_proof = json.loads(json.dumps(p_main))
        no_proof.pop("page_binding")
        self.assertEqual(d25.apply_page(receiver, rc, ctx, no_proof)["code"], "schema_validation_failed")
        wrong_proof = json.loads(json.dumps(p_main))
        wrong_proof["page_binding"] = "0" * 64
        wrong_res = d25.apply_page(receiver, rc, ctx, wrong_proof)
        self.assertEqual(wrong_res["code"], "resync_required")
        self.assertTrue(wrong_res.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx), empty_state)
        # Same owner/character but different pairing / query scope cannot accept main page by swapping a same-position valid cursor.
        for other_ctx, other_page in ((profile, p_profile), (pair2, p_pair2)):
            before = d25.receiver_state(receiver, rc, other_ctx)
            attack = json.loads(json.dumps(p_main))
            attack["next_cursor"] = other_page["next_cursor"]
            res = d25.apply_page(receiver, rc, other_ctx, attack)
            self.assertFalse(res["ok"])
            self.assertEqual(res["code"], "resync_required")
            self.assertTrue(res.get("snapshot_required"))
            self.assertEqual(d25.receiver_state(receiver, rc, other_ctx), before)
            self.assertEqual(before["projection_rows"], 0)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p_main)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, profile, p_profile)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, pair2, p_pair2)["ok"])
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-m")["value"], "main2")
        self.assertEqual(d25.entity_state(receiver, rc, profile, "ent-s")["value"], "profile2")
        self.assertEqual(d25.entity_state(receiver, rc, pair2, "ent-q")["value"], "pair2")
        pair_before = d25.receiver_state(receiver, rc, pair2)
        pair_ent = d25.entity_state(receiver, rc, pair2, "ent-q")
        pair_attack = json.loads(json.dumps(p_main))
        pair_attack["next_cursor"] = p_pair2["next_cursor"]
        pair_attack_res = d25.apply_page(receiver, rc, pair2, pair_attack)
        self.assertEqual(pair_attack_res["code"], "resync_required")
        self.assertTrue(pair_attack_res.get("snapshot_required"))
        self.assertEqual(d25.receiver_state(receiver, rc, pair2), pair_before)
        self.assertEqual(d25.entity_state(receiver, rc, pair2, "ent-q"), pair_ent)
        profile_before = d25.receiver_state(receiver, rc, profile)
        profile_attack = json.loads(json.dumps(p_main))
        profile_attack["next_cursor"] = p_profile["next_cursor"]
        profile_attack_res = d25.apply_page(receiver, rc, profile, profile_attack)
        self.assertEqual(profile_attack_res["code"], "resync_required")
        self.assertEqual(d25.receiver_state(receiver, rc, profile), profile_before)
        # Replaying committed current page with same known event_id but different hash or type is event_conflict.
        replay_hash = json.loads(json.dumps(p_pair2))
        replay_hash["events"][0]["envelope"]["payload"]["value"] = "changed"
        replay_hash["events"][0]["envelope"]["payload_hash"] = d25._payload_hash(
            replay_hash["events"][0]["envelope"]["payload"]
        )
        hash_res = d25.apply_page(receiver, rc, pair2, replay_hash)
        self.assertEqual(hash_res["code"], "event_conflict")
        self.assertEqual(d25.receiver_state(receiver, rc, pair2), pair_before)
        self.assertEqual(d25.entity_state(receiver, rc, pair2, "ent-q"), pair_ent)
        replay_type = json.loads(json.dumps(p_pair2))
        replay_type["events"][1]["envelope"]["event_type"] = "entity.deleted"
        replay_type["events"][1]["envelope"]["payload"] = {"entity_id": "ent-q", "version": 2}
        replay_type["events"][1]["envelope"]["payload_hash"] = d25._payload_hash(
            replay_type["events"][1]["envelope"]["payload"]
        )
        type_res = d25.apply_page(receiver, rc, pair2, replay_type)
        self.assertEqual(type_res["code"], "event_conflict")
        self.assertEqual(d25.receiver_state(receiver, rc, pair2), pair_before)
        self.assertEqual(d25.entity_state(receiver, rc, pair2, "ent-q"), pair_ent)
        replay_ok = d25.apply_page(receiver, rc, pair2, p_pair2)
        self.assertTrue(replay_ok["ok"] and replay_ok["replayed"] is True)
        self.assertEqual((replay_ok["applied"], replay_ok["duplicates"]), (0, 2))
        self.assertEqual(d25.receiver_state(receiver, rc, pair2), pair_before)
        self.assertTrue(d22.verify_workspace_anchors(anchors))


if __name__ == "__main__":
    unittest.main()
