#!/usr/bin/env python3
"""D30 有界批量分页专项测试（仅本地合成夹具）。"""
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
import receiver_audit_drill as d29  # noqa: E402
import batch_page_drill as d30  # noqa: E402


class BatchPageTests(unittest.TestCase):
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

    def seed_simple(self, stream, wc, ctx, count=6):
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

    def sequential_pages(self, stream, wc, ctx, *, cursor=None, page_size=2):
        pages = []
        while True:
            page = d25.fetch_page(stream, wc, ctx, cursor=cursor, page_size=page_size)
            self.assertTrue(page["ok"])
            pages.append(page)
            cursor = page["next_cursor"]
            if page["has_more"] is False:
                break
        return pages

    def corrupt_event_payload(self, wc, ctx, sequence_no):
        saved = wc.execute(
            "SELECT payload_json FROM stream_events WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=?",
            d29._scope_params(ctx) + (sequence_no,),
        ).fetchone()
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=?",
            ('{"entity_id":"ent-a"}',) + d29._scope_params(ctx) + (sequence_no,),
        )
        return saved[0]

    def restore_event_payload(self, wc, ctx, sequence_no, payload_json):
        wc.execute(
            "UPDATE stream_events SET payload_json=? WHERE owner_id=? AND "
            "character_id=? AND pairing_id=? AND stream_scope=? AND sequence_no=?",
            (payload_json,) + d29._scope_params(ctx) + (sequence_no,),
        )

    def test_batch_matches_sequential_pages_empty_exact_tail_and_cap(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        empty_batch = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=3)
        self.assertTrue(empty_batch["ok"])
        self.assertEqual(len(empty_batch["pages"]), 1)
        self.assertEqual(empty_batch["pages"][0]["events"], [])
        self.assertFalse(empty_batch["has_more"])
        self.assertEqual(
            empty_batch["pages"][0],
            d25.fetch_page(stream, wc, ctx, page_size=2),
        )
        self.seed_simple(stream, wc, ctx, count=6)
        baseline = self.sequential_pages(stream, wc, ctx, page_size=2)
        exact = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=d25.MAX_BATCH_PAGES
        )
        self.assertTrue(exact["ok"])
        self.assertEqual(exact["pages"], baseline)
        self.assertEqual(
            d30._page_sequences(exact), [[1, 2], [3, 4], [5, 6]]
        )
        self.assertEqual([p["has_more"] for p in exact["pages"]], [True, True, False])
        self.assertFalse(exact["has_more"])
        cursor_key = d25._store_meta(wc, "cursor_key")
        for page in exact["pages"]:
            self.assertEqual(set(page), set(d25.PAGE_FIELDS))
            self.assertEqual(
                page["page_binding"], d25._page_binding(cursor_key, ctx, page)
            )
        one = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=1)
        self.assertEqual(one["pages"][0], d25.fetch_page(stream, wc, ctx, page_size=2))
        self.assertTrue(one["has_more"])
        tail_partial = d25.fetch_page_batch(
            stream, wc, ctx, page_size=4, max_pages=3
        )
        self.assertEqual(d30._page_sequences(tail_partial), [[1, 2, 3, 4], [5, 6]])
        self.assertEqual(
            tail_partial["pages"],
            self.sequential_pages(stream, wc, ctx, page_size=4),
        )
        self.assertFalse(tail_partial["has_more"])
        cap1 = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
        self.assertEqual(d30._page_sequences(cap1), [[1, 2], [3, 4]])
        self.assertTrue(cap1["has_more"])
        self.assertEqual([p["has_more"] for p in cap1["pages"]], [True, True])
        cap2 = d25.fetch_page_batch(
            stream, wc, ctx, cursor=cap1["next_cursor"], page_size=2, max_pages=2
        )
        self.assertEqual(d30._page_sequences(cap2), [[5, 6]])
        self.assertFalse(cap2["has_more"])
        self.assertEqual(cap1["pages"] + cap2["pages"], exact["pages"])
        tail = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=exact["next_cursor"], page_size=2, max_pages=4,
        )
        self.assertEqual(len(tail["pages"]), 1)
        self.assertEqual(tail["pages"][0]["events"], [])
        self.assertFalse(tail["has_more"])
        self.assertEqual(tail["next_cursor"], exact["next_cursor"])
        self.assertEqual(
            tail["pages"][0],
            d25.fetch_page(stream, wc, ctx, cursor=exact["next_cursor"], page_size=2),
        )
        self.assertFalse(wc.in_transaction)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_parameter_and_context_validation_no_side_effects(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed_simple(stream, wc, ctx, count=2)
        digest = d27._file_digest(stream["path"])
        page_cases = (0, -1, 6, True, False, 2.0, "2", None)
        max_cases = (0, -1, d25.MAX_BATCH_PAGES + 1, True, False, 2.0, "2", None)
        for bad in page_cases:
            res = d25.fetch_page_batch(
                stream, wc, ctx, page_size=bad, max_pages=2
            )
            self.assertTrue(d30._error_fields_ok(res, "invalid_request", 400))
            self.assertFalse(wc.in_transaction)
        for bad in max_cases:
            res = d25.fetch_page_batch(
                stream, wc, ctx, page_size=2, max_pages=bad
            )
            self.assertTrue(d30._error_fields_ok(res, "invalid_request", 400))
            self.assertFalse(wc.in_transaction)
        bad_contexts = (
            ({}, "unauthenticated", 401),
            ({**ctx, "permission_active": False}, "permission_denied", 403),
            ({**ctx, "permission_version": 0}, "unauthenticated", 401),
            ({**ctx, "owner_id": "owner-beta"}, "permission_denied", 403),
            ({**ctx, "extra": 1}, "unauthenticated", 401),
        )
        for bad_ctx, code, status in bad_contexts:
            res = d25.fetch_page_batch(stream, wc, bad_ctx, page_size=2, max_pages=2)
            self.assertTrue(d30._error_fields_ok(res, code, status))
            self.assertFalse(wc.in_transaction)
        caller = d25.open_connection(stream)
        try:
            caller.execute("BEGIN")
            caller.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
            with self.assertRaises(d25.PaginationSafetyError):
                d25.fetch_page_batch(stream, caller, ctx, page_size=2, max_pages=2)
            self.assertTrue(caller.in_transaction)
        finally:
            if caller.in_transaction:
                caller.execute("ROLLBACK")
            d25.close_connection(caller)
        self.assertEqual(d27._file_digest(stream["path"]), digest)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        valid = d25.fetch_page_batch(
            stream, wc, ctx, page_size=d25.MAX_PAGE_SIZE, max_pages=d25.MAX_BATCH_PAGES
        )
        self.assertTrue(valid["ok"])
        self.assertEqual(d30._page_sequences(valid), [[1, 2]])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_60_event_benchmark_instrumentation_and_receiver_tables(self) -> None:
        original_audit = d25._audit_stream_rows
        owned = []
        result = d30._scenario_baseline(owned_workspaces=owned)
        self.assertTrue(result["passed"], result["checks"])
        self.assertTrue(all(result["checks"].values()))
        summary = result["summary"]
        self.assertTrue(
            d30._summary_success_valid(
                "batch_matches_sequential_baseline_and_audit_cost", summary
            )
        )
        self.assertGreater(summary["baseline_audit_calls"], 0)
        self.assertGreater(summary["baseline_scanned_event_rows"], 0)
        self.assertLess(summary["batch_audit_calls"], summary["baseline_audit_calls"])
        self.assertLess(
            summary["batch_scanned_event_rows"], summary["baseline_scanned_event_rows"]
        )
        self.assertGreaterEqual(summary["baseline_duration_us"], 0)
        self.assertGreaterEqual(summary["batch_duration_us"], 0)
        self.assertIs(d25._audit_stream_rows, original_audit)
        self.assertTrue(owned)
        self.assertTrue(all(not path.exists() for path in owned))

    def test_batch_corruption_outside_batch_rejects_whole_without_partial_payload(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed_simple(stream, wc, ctx, count=6)
        baseline = self.sequential_pages(stream, wc, ctx, page_size=2)
        saved5 = self.corrupt_event_payload(wc, ctx, 5)
        tampered_rows = wc.execute(
            "SELECT * FROM stream_events ORDER BY sequence_no"
        ).fetchall()
        res = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
        self.assertTrue(d30._error_fields_ok(res, "resync_required", 409))
        self.assertTrue(res.get("snapshot_required"))
        self.assertEqual(
            wc.execute("SELECT * FROM stream_events ORDER BY sequence_no").fetchall(),
            tampered_rows,
        )
        self.assertFalse(wc.in_transaction)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.restore_event_payload(wc, ctx, 5, saved5)
        self.assertEqual(
            d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)["pages"],
            baseline[:2],
        )
        saved3 = self.corrupt_event_payload(wc, ctx, 3)
        res1 = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=1)
        self.assertTrue(d30._error_fields_ok(res1, "resync_required", 409))
        self.assertTrue(res1.get("snapshot_required"))
        self.assertNotIn("pages", res1)
        self.assertNotIn("next_cursor", res1)
        self.restore_event_payload(wc, ctx, 3, saved3)
        full = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=d25.MAX_BATCH_PAGES
        )
        self.assertEqual(full["pages"], baseline)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_each_call_reaudits_new_commit_corruption_and_no_cache(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed_simple(stream, wc, ctx, count=6)
        calls = {"audit": 0, "query": 0}
        original_audit = d25._audit_stream_rows
        original_query = d25._query_stream_audit_rows

        def wrapped_audit(*args, **kwargs):
            calls["audit"] += 1
            return original_audit(*args, **kwargs)

        def wrapped_query(*args, **kwargs):
            calls["query"] += 1
            return original_query(*args, **kwargs)

        d25._audit_stream_rows = wrapped_audit
        d25._query_stream_audit_rows = wrapped_query
        try:
            b1 = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
            self.assertTrue(b1["ok"])
            self.assertEqual((calls["audit"], calls["query"]), (1, 1))
            d25.append_event(
                stream, wc, ctx,
                event_type="entity.upsert", entity_id="ent-a", version=4,
                value="value-a-4", event_id="evt-a4", sequence_no=7,
            )
            base_audit, base_query = calls["audit"], calls["query"]
            saved5 = self.corrupt_event_payload(wc, ctx, 5)
            rejected = d25.fetch_page_batch(
                stream, wc, ctx,
                cursor=b1["next_cursor"], page_size=2, max_pages=2,
            )
            self.assertTrue(d30._error_fields_ok(rejected, "resync_required", 409))
            self.assertEqual(
                (calls["audit"] - base_audit, calls["query"] - base_query), (1, 1)
            )
            self.restore_event_payload(wc, ctx, 5, saved5)
            b2 = d25.fetch_page_batch(
                stream, wc, ctx,
                cursor=b1["next_cursor"], page_size=2, max_pages=2,
            )
            self.assertTrue(b2["ok"])
            self.assertEqual(d30._page_sequences(b2), [[5, 6], [7]])
            self.assertFalse(b2["has_more"])
            self.assertEqual(
                (calls["audit"] - base_audit, calls["query"] - base_query), (2, 2)
            )
            baseline = self.sequential_pages(
                stream, wc, ctx, cursor=b1["next_cursor"], page_size=2
            )
            self.assertEqual(b2["pages"], baseline)
        finally:
            d25._audit_stream_rows = original_audit
            d25._query_stream_audit_rows = original_query
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_cursor_validation_cross_scope_cleanup_and_generation(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        self.seed_simple(stream, wc, ctx, count=6)
        d27._seed(
            stream, wc, profile,
            [("evt-p1", "entity.upsert", "ent-p", 1, "p-one")],
        )
        profile_page = d25.fetch_page(stream, wc, profile, page_size=2)
        for bad_cursor in ("cur.bad", 123, profile_page["next_cursor"]):
            res = d25.fetch_page_batch(
                stream, wc, ctx, cursor=bad_cursor, page_size=2, max_pages=2
            )
            self.assertTrue(d30._error_fields_ok(res, "resync_required", 409))
            self.assertTrue(res.get("snapshot_required"))
            self.assertFalse(wc.in_transaction)
        old = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
        self.assertTrue(old["ok"])
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        for cursor in (old["next_cursor"], None):
            res = d25.fetch_page_batch(
                stream, wc, ctx, cursor=cursor, page_size=2, max_pages=2
            )
            self.assertTrue(d30._error_fields_ok(res, "resync_required", 409))
            self.assertTrue(res.get("snapshot_required"))
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=4,
            value="value-a-4", event_id="evt-a4",
        )
        clean = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=snap["snapshot"]["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertTrue(clean["ok"])
        self.assertEqual(d30._page_sequences(clean), [[7]])
        self.assertFalse(clean["has_more"])
        gen1_cursor = clean["next_cursor"]
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        for cursor in (gen1_cursor, snap["snapshot"]["next_cursor"]):
            res = d25.fetch_page_batch(
                stream, wc, ctx, cursor=cursor, page_size=2, max_pages=2
            )
            self.assertTrue(d30._error_fields_ok(res, "resync_required", 409))
        gen2_empty = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
        self.assertTrue(gen2_empty["ok"])
        self.assertEqual(gen2_empty["server_instance_id"], "srv-instance-2")
        self.assertEqual(gen2_empty["instance_generation"], 2)
        self.assertEqual(gen2_empty["pages"][0]["events"], [])
        self.assertFalse(gen2_empty["has_more"])
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-x", version=1,
            value="gen2", event_id="evt-g1", sequence_no=1,
        )
        gen2_page = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
        self.assertTrue(gen2_page["ok"])
        self.assertEqual(d30._page_sequences(gen2_page), [[1]])
        self.assertFalse(gen2_page["has_more"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_partial_apply_reopen_resume_and_receiver_tables(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        specs = []
        for version in range(1, 7):
            specs.append((f"evt-a{version}", "entity.upsert", "ent-a", version, f"va-{version}"))
            specs.append((f"evt-b{version}", "entity.upsert", "ent-b", version, f"vb-{version}"))
        d27._seed(stream, wc, ctx, specs)
        baseline = self.sequential_pages(stream, wc, ctx, page_size=2)
        b1 = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=3)
        self.assertEqual(b1["pages"], baseline[:3])
        self.assertTrue(b1["has_more"])
        for page in b1["pages"][:2]:
            self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 4)
        d25.close_connection(wc)
        d25.close_connection(rc)
        h["wc"] = d25.open_connection(stream)
        h["rc"] = d25.open_connection(receiver)
        wc, rc = h["wc"], h["rc"]
        resume = b1["pages"][1]["next_cursor"]
        b2 = d25.fetch_page_batch(
            stream, wc, ctx, cursor=resume, page_size=2, max_pages=2
        )
        self.assertEqual(b2["pages"], baseline[2:4])
        for page in b2["pages"]:
            self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
        b3 = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=b2["pages"][-1]["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertEqual(b3["pages"], baseline[4:6])
        self.assertFalse(b3["has_more"])
        for page in b3["pages"]:
            self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
        counts = d29._receiver_counts(rc, ctx)
        self.assertEqual(counts, (1, 2, 12, 1))
        cp = d29._checkpoint_row(rc, ctx)
        self.assertEqual(
            (cp[2], cp[3], cp[7], cp[8], cp[9], cp[10]),
            (1, 12, 2, 2, 0, 12),
        )
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "va-6")
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-b")["value"], "vb-6")
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 12)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_response_loss_commit_replay_and_continuation(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed_simple(stream, wc, ctx, count=6)
        baseline = self.sequential_pages(stream, wc, ctx, page_size=2)
        batch = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=3)
        self.assertEqual(batch["pages"], baseline)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, batch["pages"][0])["ok"])
        def after_commit(stage):
            if stage == "after_commit":
                raise RuntimeError("secret-response-lost")
        lost = d25.apply_page(
            receiver, rc, ctx, batch["pages"][1], fault_hook=after_commit
        )
        self.assertFalse(lost["ok"])
        self.assertEqual(lost["code"], "synthetic_failure")
        self.assertNotIn("secret-response-lost", json.dumps(lost))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 4)
        d25.close_connection(rc)
        h["rc"] = d25.open_connection(receiver)
        rc = h["rc"]
        replay = d25.apply_page(receiver, rc, ctx, batch["pages"][1])
        self.assertTrue(replay["replayed"])
        self.assertEqual((replay["applied"], replay["duplicates"]), (0, 2))
        cont = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=batch["pages"][1]["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertEqual(cont["pages"], baseline[2:])
        self.assertEqual(
            d25.apply_page(receiver, rc, ctx, cont["pages"][0])["ok"], True
        )
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 6, 1))
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 6)
        self.assertTrue(d27._sidecars_absent(receiver["path"]))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_valid_duplicate_across_batches_and_receiver_history(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        d27._seed(
            stream, wc, ctx,
            [
                ("evt-a1", "entity.upsert", "ent-a", 1, "one"),
                ("evt-b1", "entity.upsert", "ent-b", 1, "two"),
                ("evt-a2", "entity.upsert", "ent-a", 2, "three"),
                ("evt-b2", "entity.upsert", "ent-b", 2, "four"),
            ],
        )
        first = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=2)
        self.assertEqual(d30._page_sequences(first), [[1, 2], [3, 4]])
        for page in first["pages"]:
            self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=2,
            value="three", event_id="evt-a2", sequence_no=5,
        )
        dup_batch = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=first["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertEqual(d30._page_sequences(dup_batch), [[5]])
        self.assertEqual(
            dup_batch["pages"][0],
            d25.fetch_page(
                stream, wc, ctx, cursor=first["next_cursor"], page_size=2
            ),
        )
        before_proj = d29._dump_scope(rc, ctx)["projection_entities"]
        dup = d25.apply_page(receiver, rc, ctx, dup_batch["pages"][0])
        self.assertTrue(dup["ok"])
        self.assertEqual((dup["applied"], dup["duplicates"]), (0, 1))
        self.assertEqual(d29._dump_scope(rc, ctx)["projection_entities"], before_proj)
        self.assertEqual(
            rc.execute("SELECT event_id,sequence_no FROM event_dedup ORDER BY sequence_no").fetchall(),
            [("evt-a1", 1), ("evt-b1", 2), ("evt-a2", 3), ("evt-b2", 4)],
        )
        cp = d29._checkpoint_row(rc, ctx)
        self.assertEqual((cp[3], cp[10]), (5, 4))
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 4, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_read_hook_error_and_interrupt_rollback_no_leak(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed_simple(stream, wc, ctx, count=4)
        saved_rows = wc.execute("SELECT * FROM stream_events ORDER BY sequence_no").fetchall()
        def failing_hook(stage):
            if stage == "after_state":
                raise RuntimeError("secret-hook-error")
        with self.assertRaises(d25.PaginationSafetyError) as ctx_err:
            d25.fetch_page_batch(
                stream, wc, ctx, page_size=2, max_pages=2, read_hook=failing_hook
            )
        self.assertNotIn("secret-hook-error", str(ctx_err.exception))
        self.assertFalse(wc.in_transaction)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertEqual(
            wc.execute("SELECT * FROM stream_events ORDER BY sequence_no").fetchall(),
            saved_rows,
        )
        def interrupt(stage):
            if stage == "after_events":
                raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            d25.fetch_page_batch(
                stream, wc, ctx, page_size=2, max_pages=2, read_hook=interrupt
            )
        self.assertFalse(wc.in_transaction)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        stages = []
        ok = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=4,
            read_hook=lambda stage: stages.append(stage),
        )
        self.assertTrue(ok["ok"])
        self.assertEqual(
            stages,
            ["after_cursor_key", "after_instance", "after_state", "after_events", "before_return"],
        )
        self.assertEqual(d30._page_sequences(ok), [[1, 2], [3, 4]])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_dual_connection_handoff_and_writer_busy_bounded(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed_simple(stream, wc, ctx, count=2)
        baseline = d25.fetch_page(stream, wc, ctx, page_size=2)
        thread, paused, release, state = d30.spawn_batch_reader(
            stream, ctx, pause_stage="after_state", page_size=2, max_pages=2
        )
        try:
            self.assertTrue(paused.is_set())
            exc, elapsed, value = d26._busy_attempt(
                lambda: d25.append_event(
                    stream, wc, ctx,
                    event_type="entity.upsert", entity_id="ent-a", version=2,
                    value="value-a-2", event_id="evt-a2", sequence_no=3,
                )
            )
            self.assertTrue(d26._busy_wait_ok(exc, elapsed))
            self.assertIsNone(value)
            self.assertTrue(paused.is_set())
            self.assertFalse(wc.in_transaction)
        finally:
            done = d30.finish_batch_reader(thread, release, state)
        self.assertIsNone(done.get("error"))
        self.assertFalse(done["in_transaction_after"])
        self.assertEqual(done["result"]["pages"], [baseline])
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=2,
            value="value-a-2", event_id="evt-a2", sequence_no=3,
        )
        after = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=done["result"]["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertTrue(after["ok"])
        self.assertEqual(d30._page_sequences(after), [[3]])
        self.assertFalse(after["has_more"])
        self.assertFalse(wc.in_transaction)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_cross_scope_isolation_source_and_receiver(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        profile = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "profile.events"
        )
        self.seed_simple(stream, wc, ctx, count=6)
        d27._seed(
            stream, wc, profile,
            [("evt-p1", "entity.upsert", "ent-p", 1, "p-one")],
        )
        profile_page = d25.fetch_page(stream, wc, profile, page_size=2)
        self.assertTrue(d25.apply_page(receiver, rc, profile, profile_page)["ok"])
        profile_dump = d29._dump_scope(rc, profile)
        main_baseline = self.sequential_pages(stream, wc, ctx, page_size=2)
        saved_profile = self.corrupt_event_payload(wc, profile, 1)
        main_batch = d25.fetch_page_batch(
            stream, wc, ctx, page_size=2, max_pages=d25.MAX_BATCH_PAGES
        )
        self.assertTrue(main_batch["ok"])
        self.assertEqual(main_batch["pages"], main_baseline)
        cross = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=profile_page["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertTrue(d30._error_fields_ok(cross, "resync_required", 409))
        corrupt_profile = d25.fetch_page_batch(
            stream, wc, profile, page_size=2, max_pages=2
        )
        self.assertTrue(d30._error_fields_ok(corrupt_profile, "resync_required", 409))
        self.restore_event_payload(wc, profile, 1, saved_profile)
        self.assertTrue(
            d25.fetch_page_batch(stream, wc, profile, page_size=2, max_pages=2)["ok"]
        )
        for page in main_baseline:
            self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
            self.assertEqual(d29._dump_scope(rc, profile), profile_dump)
        self.assertEqual(d29._receiver_counts(rc, profile), (1, 1, 1, 1))
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 2, 6, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_cleanup_snapshot_and_generation_receiver_apply(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed_simple(stream, wc, ctx, count=6)
        first = d25.fetch_page_batch(stream, wc, ctx, page_size=2, max_pages=3)
        self.assertEqual(d30._page_sequences(first), [[1, 2], [3, 4], [5, 6]])
        for page in first["pages"]:
            self.assertTrue(d25.apply_page(receiver, rc, ctx, page)["ok"])
        old_cursor = first["next_cursor"]
        d25.set_deletion_watermark(stream, wc, ctx, 2, purge_events=True)
        rejected = d25.fetch_page_batch(
            stream, wc, ctx, cursor=old_cursor, page_size=2, max_pages=2
        )
        self.assertTrue(d30._error_fields_ok(rejected, "resync_required", 409))
        snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(snap["ok"])
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, snap["snapshot"])["ok"])
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-a", version=4,
            value="value-a-4", event_id="evt-a4",
        )
        clean = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=snap["snapshot"]["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertTrue(clean["ok"])
        self.assertEqual(d30._page_sequences(clean), [[7]])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, clean["pages"][0])["ok"])
        self.assertEqual(d25.receiver_state(receiver, rc, ctx)["last_sequence_no"], 7)
        gen1_cursor = clean["next_cursor"]
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        stale = d25.fetch_page_batch(
            stream, wc, ctx, cursor=gen1_cursor, page_size=2, max_pages=2
        )
        self.assertTrue(d30._error_fields_ok(stale, "resync_required", 409))
        gen2_snap = d25.fetch_snapshot(stream, wc, ctx)
        self.assertTrue(gen2_snap["ok"])
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, gen2_snap["snapshot"])["ok"])
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 0, 0, 1))
        d25.append_event(
            stream, wc, ctx,
            event_type="entity.upsert", entity_id="ent-x", version=1,
            value="gen2", event_id="evt-g1", sequence_no=1,
        )
        gen2_batch = d25.fetch_page_batch(
            stream, wc, ctx,
            cursor=gen2_snap["snapshot"]["next_cursor"], page_size=2, max_pages=2,
        )
        self.assertTrue(gen2_batch["ok"])
        self.assertEqual(d30._page_sequences(gen2_batch), [[1]])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, gen2_batch["pages"][0])["ok"])
        self.assertEqual(d29._receiver_counts(rc, ctx), (1, 1, 1, 1))
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-x")["value"], "gen2")
        cp = d29._checkpoint_row(rc, ctx)
        self.assertEqual((cp[1], cp[2], cp[3]), ("srv-instance-2", 2, 1))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_mid_page_build_exception_and_interrupt_cleanup(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed_simple(stream, wc, ctx, count=4)
        original_builder = d25._page_from_audited_rows
        calls = {"count": 0}

        def broken_builder(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("secret-builder-failure")
            return original_builder(*args, **kwargs)

        d25._page_from_audited_rows = broken_builder
        try:
            with self.assertRaises(d25.PaginationSafetyError) as err:
                d25.fetch_page_batch(stream, wc, ctx, page_size=1, max_pages=3)
            self.assertNotIn("secret-builder-failure", str(err.exception))
        finally:
            d25._page_from_audited_rows = original_builder
        self.assertEqual(calls["count"], 2)
        self.assertFalse(wc.in_transaction)
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        self.assertTrue(d27._sidecars_absent(stream["path"]))
        repaired = d25.fetch_page_batch(
            stream, wc, ctx, page_size=1, max_pages=4
        )
        self.assertTrue(repaired["ok"])
        self.assertEqual(d30._page_sequences(repaired), [[1], [2], [3], [4]])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_batch_report_validator_cli_redaction_named_scenarios_and_sentinel_cleanup(self) -> None:
        report = d30.run_batch_page_drill()
        d30.validate_batch_page_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(set(report["scenarios"]), set(d30.SCENARIO_NAMES))
        for name in d30.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertEqual(set(item["checks"]), set(d30.SCENARIO_CHECKS[name]))
            self.assertTrue(all(item["checks"].values()))
            self.assertEqual(set(item["summary"]), set(d30.SCENARIO_SUMMARY_KEYS[name]))
            self.assertTrue(d30._summary_success_valid(name, item["summary"]))
            for value in item["summary"].values():
                self.assertIs(type(value), int)
                self.assertGreaterEqual(value, 0)
        failure = d30._failure_report()
        d30.validate_batch_page_report(failure)
        self.assertEqual(failure["status"], "failed")

        def mutate(func):
            item = copy.deepcopy(report)
            func(item)
            with self.assertRaises(d30.BatchPageError):
                d30.validate_batch_page_report(item)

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
        mutate(lambda r: r.update({"limits": list(d30.FIXED_LIMITS[:-1])}))
        mutate(lambda r: r["scenarios"].pop(d30.SCENARIO_NAMES[0]))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]].update({"extra": True}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]].update({"passed": 1}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["checks"].pop("cleanup_ok"))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": 1}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": False}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["summary"].pop("total_events"))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["summary"].update({"total_events": True}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["summary"].update({"total_events": -1}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["summary"].update({"total_events": 1.5}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["summary"].update({"total_events": 59}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["summary"].update({"batch_audit_calls": 30}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[0]]["summary"].update({"batch_scanned_event_rows": 999}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[1]]["summary"].update({"whole_batch_corruptions_rejected": 0}))
        mutate(lambda r: r["scenarios"][d30.SCENARIO_NAMES[2]]["summary"].update({"final_dedup_rows": 0}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": False, "cleanup_scope": "current_drill_workspaces_only"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": True, "cleanup_scope": "all"}}))
        copy_report = copy.deepcopy(report)
        copy_report["scenarios"][d30.SCENARIO_NAMES[0]] = d30._scenario_failure(d30.SCENARIO_NAMES[0])
        copy_report["status"] = "failed"
        d30.validate_batch_page_report(copy_report)
        copy_report["status"] = "ok"
        with self.assertRaises(d30.BatchPageError):
            d30.validate_batch_page_report(copy_report)

        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = d30.main(["drill"])
        self.assertEqual(rc, 0)
        cli_report = json.loads(out.getvalue())
        d30.validate_batch_page_report(cli_report)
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
                rc = d30.main(argv)
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            d30.validate_batch_page_report(payload)
            self.assertEqual(payload["status"], "failed")
            self.assertNotIn("synthetic-argument", buf.getvalue())
        sentinel = lc.Workspace.create()
        try:
            sentinel_file = sentinel.work_root / "sentinel.txt"
            sentinel_file.write_text("unchanged", encoding="utf-8")
            d30.run_batch_page_drill()
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(sentinel_file.read_text(encoding="utf-8"), "unchanged")
        finally:
            sentinel.cleanup()


if __name__ == "__main__":
    unittest.main()
