#!/usr/bin/env python3
"""D26 事件同步读取一致性与并发交接专项测试（仅本地合成夹具）。"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import sqlite3
import sys
import time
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
import sync_consistency_drill as d26  # noqa: E402


class SyncConsistencyTests(unittest.TestCase):
    maxDiff = None

    def make_case(self):
        ws, anchors, stream, receiver = d25.create_d25_workspace([])
        holder: dict[str, sqlite3.Connection | None] = {}

        def final_cleanup():
            for key in ("wc", "rc"):
                d25.close_connection(holder.get(key))
            d25.cleanup_store(receiver)
            d25.cleanup_store(stream)
            try:
                ws.cleanup()
            except Exception:
                pass

        self.addCleanup(final_cleanup)
        holder["wc"] = d25.open_connection(stream)
        holder["rc"] = d25.open_connection(receiver)
        ctx = d25.make_context(
            "owner-alpha", "character-alpha", "pairing-alpha", "memory.events"
        )
        return ws, anchors, stream, receiver, holder, ctx

    @staticmethod
    def seed(stream, conn, ctx, count=2):
        d26._seed_basic(stream, conn, ctx, count=count)

    @staticmethod
    def no_sidecars(path):
        return all(
            not os.path.lexists(str(path) + suffix)
            for suffix in cd.SIDECAR_SUFFIXES
        )

    def test_fetch_page_read_transaction_blocks_writer_with_real_busy_wait(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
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
                    entity_id="ent-a", version=2, value="three",
                    event_id="evt-s3", sequence_no=3,
                )
            )
            self.assertIsInstance(exc, d25.PaginationBusyError)
            self.assertIsNone(value)
            self.assertGreaterEqual(elapsed, d26.BUSY_WAIT_MIN_SECONDS)
            self.assertLessEqual(elapsed, d26.BUSY_WAIT_MAX_SECONDS)
            self.assertTrue(paused.is_set())
            self.assertFalse(wc.in_transaction)
            self.assertTrue(self.no_sidecars(stream["path"]))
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
            stream, wc, ctx, event_type="entity.upsert",
            entity_id="ent-a", version=2, value="three",
            event_id="evt-s3", sequence_no=3,
        )
        nxt = d25.fetch_page(stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2)
        self.assertTrue(nxt["ok"])
        self.assertEqual([e["sequence_no"] for e in nxt["events"]], [3])
        self.assertEqual(d25.fetch_snapshot(stream, wc, ctx)["snapshot"]["captured_sequence_no"], 3)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_fetch_page_hides_uncommitted_append_until_commit(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        baseline = d25.fetch_page(stream, wc, ctx, page_size=2)
        tail_before = d25.fetch_page(stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2)
        wthread, _staged, wrelease, wstate = d26._spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.append_event(
                stream, conn, ctx, event_type="entity.upsert",
                entity_id="ent-c", version=1, value="four",
                event_id="evt-s3", sequence_no=3, write_hook=hook,
            ),
        )
        try:
            reader = d25.open_connection(stream)
            try:
                old = d25.fetch_page(
                    stream, reader, ctx, cursor=baseline["next_cursor"], page_size=2
                )
                self.assertFalse(reader.in_transaction)
            finally:
                d25.close_connection(reader)
            self.assertEqual(old, tail_before)
        finally:
            done = d26._finish_writer(wthread, wrelease, wstate)
        self.assertIsNone(done.get("error"))
        self.assertFalse(done["in_transaction_after"])
        nxt = d25.fetch_page(
            stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2
        )
        self.assertTrue(nxt["ok"])
        self.assertEqual([e["sequence_no"] for e in nxt["events"]], [3])
        rc = h["rc"]
        self.assertTrue(d25.apply_page(receiver, rc, ctx, baseline)["ok"])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, nxt)["ok"])
        state = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (state["projection_rows"], state["dedup_rows"], state["last_sequence_no"]),
            (3, 3, 3),
        )
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-c")["value"], "four")
        self.assertTrue(self.no_sidecars(stream["path"]))

    def test_fetch_read_hook_error_and_interrupt_rollback_release_lock(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        for stage in ("after_cursor_key", "after_state", "after_events", "before_return"):
            def hook(current, target=stage):
                if current == target:
                    raise RuntimeError("secret-read-marker")
            exc = None
            try:
                d25.fetch_page(stream, wc, ctx, page_size=2, read_hook=hook)
            except BaseException as caught:
                exc = caught
            self.assertIsInstance(exc, d25.PaginationSafetyError)
            self.assertNotIsInstance(exc, d25.PaginationBusyError)
            self.assertNotIn("secret-read-marker", str(exc))
            self.assertFalse(wc.in_transaction)
            self.assertTrue(self.no_sidecars(stream["path"]))
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert",
            entity_id="ent-x", version=1, value="ok",
            event_id="evt-x1", sequence_no=3,
        )
        # Snapshot read hook error and KeyboardInterrupt also release the read transaction.
        def snap_error(stage):
            if stage == "after_ledger":
                raise RuntimeError("secret-snapshot-marker")
        exc = None
        try:
            d25.fetch_snapshot(stream, wc, ctx, read_hook=snap_error)
        except BaseException as caught:
            exc = caught
        self.assertIsInstance(exc, d25.PaginationSafetyError)
        self.assertNotIn("secret-snapshot-marker", str(exc))
        self.assertFalse(wc.in_transaction)
        self.assertTrue(self.no_sidecars(stream["path"]))
        def snap_interrupt(stage):
            if stage == "after_entities":
                raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):
            d25.fetch_snapshot(stream, wc, ctx, read_hook=snap_interrupt)
        self.assertFalse(wc.in_transaction)
        self.assertTrue(self.no_sidecars(stream["path"]))
        self.assertTrue(d25.fetch_snapshot(stream, wc, ctx)["ok"])
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_fetch_snapshot_read_transaction_blocks_watermark_writer(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=3)
        baseline = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, baseline)["ok"])
        thread, paused, release, state = d26._spawn_reader(
            stream, ctx, "snapshot", pause_stage="after_entities"
        )
        try:
            self.assertTrue(paused.is_set())
            exc, elapsed, value = d26._busy_attempt(
                lambda: d25.set_deletion_watermark(stream, wc, ctx, 2)
            )
            self.assertIsInstance(exc, d25.PaginationBusyError)
            self.assertIsNone(value)
            self.assertGreaterEqual(elapsed, d26.BUSY_WAIT_MIN_SECONDS)
            self.assertLessEqual(elapsed, d26.BUSY_WAIT_MAX_SECONDS)
            self.assertTrue(paused.is_set())
            self.assertFalse(wc.in_transaction)
            self.assertTrue(self.no_sidecars(stream["path"]))
        finally:
            done = d26._finish_reader(thread, release, state)
        self.assertIsNone(done.get("error"))
        self.assertEqual(done["result"]["snapshot"], baseline)
        self.assertFalse(done["in_transaction_after"])
        d25.set_deletion_watermark(stream, wc, ctx, 2)
        old_page = d25.fetch_page(stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2)
        self.assertEqual(old_page["code"], "resync_required")
        self.assertTrue(old_page.get("snapshot_required"))
        new_snap = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual(new_snap["deletion_watermark"], 2)
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, new_snap)["ok"])
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert",
            entity_id="ent-a", version=3, value="four",
            event_id="evt-s4", sequence_no=4,
        )
        p4 = d25.fetch_page(stream, wc, ctx, cursor=new_snap["next_cursor"], page_size=2)
        self.assertTrue(p4["ok"] and [e["sequence_no"] for e in p4["events"]] == [4])
        self.assertTrue(d25.apply_page(receiver, rc, ctx, p4)["ok"])
        state = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (state["projection_rows"], state["dedup_rows"], state["last_sequence_no"], state["deletion_watermark"]),
            (2, 4, 4, 2),
        )
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-a")["value"], "four")

    def test_fetch_snapshot_hides_uncommitted_watermark_until_commit(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=4)
        baseline = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        wthread, _staged, wrelease, wstate = d26._spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.set_deletion_watermark(
                stream, conn, ctx, 2, write_hook=hook
            ),
        )
        try:
            reader = d25.open_connection(stream)
            try:
                old_snapshot = d25.fetch_snapshot(stream, reader, ctx)["snapshot"]
                self.assertFalse(reader.in_transaction)
            finally:
                d25.close_connection(reader)
            self.assertEqual(old_snapshot, baseline)
        finally:
            done = d26._finish_writer(wthread, wrelease, wstate)
        self.assertIsNone(done.get("error"))
        self.assertEqual(done["result"], 2)
        old_page = d25.fetch_page(stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2)
        self.assertEqual(old_page["code"], "resync_required")
        new_snap = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual((new_snap["captured_sequence_no"], new_snap["deletion_watermark"]), (4, 2))
        self.assertEqual(len(new_snap["event_ledger"]), 4)
        self.assertTrue(self.no_sidecars(stream["path"]))

    def test_uncommitted_instance_rotation_hidden_and_new_generation_recovery(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc, rc = h["wc"], h["rc"]
        self.seed(stream, wc, ctx, count=2)
        base_snap = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        base_page = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, base_snap)["ok"])
        wthread, _staged, wrelease, wstate = d26._spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.rotate_server_instance(
                stream, conn, "srv-instance-2", write_hook=hook
            ),
        )
        try:
            reader = d25.open_connection(stream)
            try:
                old_snap = d25.fetch_snapshot(stream, reader, ctx)["snapshot"]
                old_page = d25.fetch_page(stream, reader, ctx, page_size=2)
                self.assertFalse(reader.in_transaction)
            finally:
                d25.close_connection(reader)
            self.assertEqual(old_snap, base_snap)
            self.assertEqual(old_page, base_page)
        finally:
            done = d26._finish_writer(wthread, wrelease, wstate)
        self.assertIsNone(done.get("error"))
        self.assertEqual(done["result"], 2)
        old_cursor = d25.fetch_page(stream, wc, ctx, cursor=base_page["next_cursor"], page_size=2)
        self.assertEqual(old_cursor["code"], "resync_required")
        self.assertTrue(old_cursor.get("snapshot_required"))
        new_snap = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual(
            (new_snap["instance_generation"], new_snap["captured_sequence_no"], new_snap["event_ledger"]),
            (2, 0, []),
        )
        self.assertTrue(d25.apply_snapshot(receiver, rc, ctx, new_snap)["ok"])
        reset = d25.receiver_state(receiver, rc, ctx)
        self.assertEqual(
            (reset["projection_rows"], reset["dedup_rows"], reset["last_sequence_no"], reset["instance_generation"]),
            (0, 0, 0, 2),
        )
        rejected = d25.apply_snapshot(receiver, rc, ctx, base_snap)
        self.assertEqual(rejected["code"], "resync_required")
        self.assertTrue(rejected.get("snapshot_required"))
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert",
            entity_id="ent-new", version=1, value="fresh",
            event_id="evt-n1", sequence_no=1,
        )
        pn = d25.fetch_page(stream, wc, ctx, cursor=new_snap["next_cursor"], page_size=2)
        self.assertTrue(pn["ok"] and pn["instance_generation"] == 2)
        self.assertTrue(d25.apply_page(receiver, rc, ctx, pn)["ok"])
        self.assertEqual(d25.entity_state(receiver, rc, ctx, "ent-new")["value"], "fresh")
        self.assertIsNone(d25.entity_state(receiver, rc, ctx, "ent-a"))

    def test_rotation_writer_busy_wait_while_reader_active_then_gen2(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=3)
        baseline = d25.fetch_page(stream, wc, ctx, page_size=2)
        thread, paused, release, state = d26._spawn_reader(
            stream, ctx, "page", pause_stage="after_cursor_key", page_size=2
        )
        try:
            self.assertTrue(paused.is_set())
            exc, elapsed, value = d26._busy_attempt(
                lambda: d25.rotate_server_instance(stream, wc, "srv-instance-2")
            )
            self.assertIsInstance(exc, d25.PaginationBusyError)
            self.assertIsNone(value)
            self.assertGreaterEqual(elapsed, d26.BUSY_WAIT_MIN_SECONDS)
            self.assertLessEqual(elapsed, d26.BUSY_WAIT_MAX_SECONDS)
            self.assertFalse(wc.in_transaction)
            self.assertTrue(self.no_sidecars(stream["path"]))
        finally:
            done = d26._finish_reader(thread, release, state)
        self.assertIsNone(done.get("error"))
        self.assertEqual(done["result"], baseline)
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        old = d25.fetch_page(stream, wc, ctx, cursor=baseline["next_cursor"], page_size=2)
        self.assertEqual(old["code"], "resync_required")
        self.assertTrue(old.get("snapshot_required"))
        snap = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual(snap["instance_generation"], 2)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_write_hooks_error_and_interrupt_rollback_no_partial_state(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        def write_error(stage):
            if stage == "before_commit":
                raise RuntimeError("secret-write-marker")
        def write_interrupt(stage):
            if stage == "before_commit":
                raise KeyboardInterrupt()
        exc = None
        try:
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert",
                entity_id="ent-a", version=2, value="three",
                event_id="evt-s3", sequence_no=3, write_hook=write_error,
            )
        except BaseException as caught:
            exc = caught
        self.assertIsInstance(exc, d25.PaginationSafetyError)
        self.assertNotIn("secret-write-marker", str(exc))
        self.assertFalse(wc.in_transaction)
        self.assertTrue(self.no_sidecars(stream["path"]))
        self.assertEqual(d25.fetch_snapshot(stream, wc, ctx)["snapshot"]["captured_sequence_no"], 2)
        d25.append_event(
            stream, wc, ctx, event_type="entity.upsert",
            entity_id="ent-a", version=2, value="three",
            event_id="evt-s3", sequence_no=3,
        )
        with self.assertRaises(KeyboardInterrupt):
            d25.set_deletion_watermark(stream, wc, ctx, 2, write_hook=write_interrupt)
        self.assertFalse(wc.in_transaction)
        self.assertTrue(self.no_sidecars(stream["path"]))
        self.assertEqual(d25.fetch_snapshot(stream, wc, ctx)["snapshot"]["deletion_watermark"], 0)
        d25.set_deletion_watermark(stream, wc, ctx, 2)
        exc = None
        try:
            d25.rotate_server_instance(stream, wc, "srv-instance-2", write_hook=write_error)
        except BaseException as caught:
            exc = caught
        self.assertIsInstance(exc, d25.PaginationSafetyError)
        self.assertNotIn("secret-write-marker", str(exc))
        self.assertFalse(wc.in_transaction)
        self.assertEqual(d25.fetch_snapshot(stream, wc, ctx)["snapshot"]["instance_generation"], 1)
        d25.rotate_server_instance(stream, wc, "srv-instance-2")
        snap = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual(snap["instance_generation"], 2)

    def test_exclusive_lock_timeout_bounded_and_unlock_success(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        other = d25.open_connection(stream)
        try:
            wc.execute("BEGIN EXCLUSIVE")
            exc, elapsed, value = d26._busy_attempt(
                lambda: d25.fetch_page(stream, other, ctx, page_size=2)
            )
            self.assertIsInstance(exc, d25.PaginationBusyError)
            self.assertIsNone(value)
            self.assertGreaterEqual(elapsed, d26.BUSY_WAIT_MIN_SECONDS)
            self.assertLessEqual(elapsed, d26.BUSY_WAIT_MAX_SECONDS)
            self.assertFalse(other.in_transaction)
            self.assertTrue(wc.in_transaction)
            wc.execute("ROLLBACK")
            self.assertFalse(wc.in_transaction)
            ok = d25.fetch_page(stream, other, ctx, page_size=2)
            self.assertTrue(ok["ok"] and len(ok["events"]) == 2)
            self.assertFalse(other.in_transaction)
            self.assertTrue(self.no_sidecars(stream["path"]))
            self.assertTrue(d22.verify_workspace_anchors(anchors))
        finally:
            d25.close_connection(other)

    def test_caller_transaction_guard_preserves_sentinel_and_rejects_writes(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        self.seed(stream, h["wc"], ctx, count=2)
        rc = d25.open_connection(stream)
        try:
            rc.execute("BEGIN IMMEDIATE")
            rc.execute("CREATE TABLE caller_sentinel(v TEXT)")
            rc.execute("INSERT INTO caller_sentinel VALUES('keep')")
            for action in (
                lambda: d25.fetch_page(stream, rc, ctx, page_size=2),
                lambda: d25.fetch_snapshot(stream, rc, ctx),
                lambda: d25.append_event(stream, rc, ctx, event_type="entity.upsert", entity_id="ent-x", version=1, value="x", event_id="evt-x", sequence_no=3),
                lambda: d25.set_deletion_watermark(stream, rc, ctx, 1),
            ):
                with self.assertRaises(d25.PaginationSafetyError):
                    action()
                self.assertTrue(rc.in_transaction)
                self.assertEqual(rc.execute("SELECT v FROM caller_sentinel").fetchall(), [("keep",)])
            rc.execute("ROLLBACK")
            self.assertFalse(rc.in_transaction)
            self.assertIsNone(rc.execute("SELECT name FROM sqlite_master WHERE name='caller_sentinel'").fetchone())
            snap = d25.fetch_snapshot(stream, rc, ctx)["snapshot"]
            self.assertEqual((snap["captured_sequence_no"], snap["deletion_watermark"]), (2, 0))
        finally:
            d25.close_connection(rc)

    def test_snapshot_read_hook_stages_and_paused_after_ledger_hide_uncommitted_append(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        baseline = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        wthread, _staged, wrelease, wstate = d26._spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.append_event(
                stream, conn, ctx, event_type="entity.upsert",
                entity_id="ent-c", version=1, value="three",
                event_id="evt-s3", sequence_no=3, write_hook=hook,
            ),
        )
        try:
            thread, paused, release, state = d26._spawn_reader(
                stream, ctx, "snapshot", pause_stage="after_ledger"
            )
            try:
                self.assertTrue(paused.is_set())
            finally:
                done = d26._finish_reader(thread, release, state)
            self.assertIsNone(done.get("error"))
            self.assertEqual(done["result"]["snapshot"], baseline)
            self.assertEqual(
                done["stages"],
                ["after_cursor_key", "after_instance", "after_state", "after_entities", "after_ledger", "after_event_rows", "before_return"],
            )
            self.assertFalse(done["in_transaction_after"])
        finally:
            wdone = d26._finish_writer(wthread, wrelease, wstate)
        self.assertIsNone(wdone.get("error"))
        after = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual(after["captured_sequence_no"], 3)
        self.assertEqual([e["event_id"] for e in after["event_ledger"]], ["evt-s1", "evt-s2", "evt-s3"])
        self.assertEqual(
            [e["entity_id"] for e in after["entities"]],
            ["ent-a", "ent-b", "ent-c"],
        )
        self.assertEqual(after["entities"][2]["last_event_id"], "evt-s3")
        self.assertTrue(self.no_sidecars(stream["path"]))

    def test_writer_read_modify_write_boundary_prevents_stale_sequence_advance(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        wthread, staged, wrelease, wstate = d26._spawn_uncommitted_writer(
            stream,
            lambda conn, hook: d25.append_event(
                stream, conn, ctx, event_type="entity.upsert",
                entity_id="ent-a", version=2, value="three",
                event_id="evt-s3", sequence_no=3, write_hook=hook,
            ),
        )
        try:
            self.assertTrue(staged.is_set())
            exc, elapsed, value = d26._busy_attempt(
                lambda: d25.append_event(
                    stream, wc, ctx, event_type="entity.upsert",
                    entity_id="ent-b", version=2, value="four",
                    event_id="evt-s4",
                )
            )
            self.assertIsInstance(exc, d25.PaginationBusyError)
            self.assertIsNone(value)
            self.assertGreaterEqual(elapsed, 0.25)
            self.assertLessEqual(elapsed, d26.BUSY_WAIT_MAX_SECONDS)
            self.assertFalse(wc.in_transaction)
        finally:
            done = d26._finish_writer(wthread, wrelease, wstate)
        self.assertIsNone(done.get("error"))
        self.assertFalse(done["in_transaction_after"])
        self.assertTrue(self.no_sidecars(stream["path"]))
        snap3 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual(
            [e["sequence_no"] for e in snap3["event_ledger"]],
            [1, 2, 3],
        )
        retried = d25.append_event(
            stream, wc, ctx, event_type="entity.upsert",
            entity_id="ent-b", version=2, value="four",
            event_id="evt-s4",
        )
        self.assertEqual(retried["payload"]["version"], 2)
        snap4 = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
        self.assertEqual(
            [e["sequence_no"] for e in snap4["event_ledger"]],
            [1, 2, 3, 4],
        )
        self.assertEqual(
            [e["event_id"] for e in snap4["event_ledger"]],
            ["evt-s1", "evt-s2", "evt-s3", "evt-s4"],
        )
        self.assertEqual(snap4["entities"][1]["last_event_id"], "evt-s4")
        self.assertEqual(snap4["entities"][1]["value"], "four")
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_unowned_journal_and_alias_sidecars_rejected_without_delete_or_replace(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        journal = Path(str(stream["path"]) + "-journal")
        self.assertFalse(os.path.lexists(journal))
        # A read transaction alone does not own a journal: unrelated plain journal is rejected and preserved.
        reader = d25.open_connection(stream)
        reader.execute("BEGIN")
        reader.execute("SELECT COUNT(*) FROM contract_meta").fetchone()
        fd = os.open(journal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, b"synthetic-unowned-journal")
        finally:
            os.close(fd)
        try:
            st = os.lstat(journal)
            with self.assertRaises(d25.PaginationSafetyError):
                d25.fetch_page(stream, reader, ctx, page_size=2)
            with self.assertRaises(d25.PaginationSafetyError):
                d25.open_connection(stream)
            self.assertTrue(reader.in_transaction)
            self.assertEqual(journal.read_bytes(), b"synthetic-unowned-journal")
            self.assertEqual(
                (os.lstat(journal).st_dev, os.lstat(journal).st_ino),
                (st.st_dev, st.st_ino),
            )
            self.assertFalse(d25.cleanup_store(stream))
            self.assertTrue(journal.exists())
        finally:
            reader.execute("ROLLBACK")
            d25.close_connection(reader)
            journal.unlink()
        # Caller read transaction with symlink / hardlink journal impersonation: reject, no follow/delete.
        sentinel = ws.work_root / "local-sentinel.txt"
        sentinel.write_text("keep", encoding="utf-8")
        caller = d25.open_connection(stream)
        caller.execute("BEGIN")
        caller.execute("SELECT 1").fetchone()
        try:
            os.symlink(sentinel, journal)
            with self.assertRaises(d25.PaginationSafetyError):
                d25.fetch_page(stream, caller, ctx, page_size=2)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")
            self.assertTrue(os.path.islink(journal))
            self.assertFalse(d25.cleanup_store(stream))
            os.unlink(journal)
            other = ws.work_root / "local-sentinel2.txt"
            other.write_text("keep2", encoding="utf-8")
            os.link(other, journal)
            with self.assertRaises(d25.PaginationSafetyError):
                d25.fetch_page(stream, caller, ctx, page_size=2)
            self.assertEqual(other.read_text(encoding="utf-8"), "keep2")
            self.assertEqual(journal.read_text(encoding="utf-8"), "keep2")
            self.assertEqual(os.lstat(journal).st_nlink, 2)
            os.unlink(journal)
            other.unlink()
            self.assertFalse(os.path.lexists(journal))
        finally:
            if os.path.lexists(journal):
                os.unlink(journal)
            caller.execute("ROLLBACK")
            d25.close_connection(caller)
            sentinel.unlink()
        # Caller manual write transaction creates a real SQLite journal not owned by tool write registry:
        # reject without touching/replacing it; SQLite removes it on rollback.
        manual = d25.open_connection(stream)
        try:
            manual.execute("BEGIN IMMEDIATE")
            manual.execute(
                "UPDATE contract_meta SET value='synthetic-unproven' "
                "WHERE key='cursor_key'"
            )
            self.assertTrue(journal.exists())
            st_real = os.lstat(journal)
            with self.assertRaises(d25.PaginationSafetyError):
                d25.open_connection(stream)
            self.assertTrue(journal.exists())
            self.assertEqual(
                (os.lstat(journal).st_dev, os.lstat(journal).st_ino),
                (st_real.st_dev, st_real.st_ino),
            )
            self.assertFalse(d25.cleanup_store(stream))
            self.assertTrue(journal.exists())
        finally:
            if manual.in_transaction:
                manual.execute("ROLLBACK")
            self.assertFalse(journal.exists())
            d25.close_connection(manual)
        # Write hook abort clears active write journal tracking; stale synthetic journal is still rejected.
        def fail_hook(stage):
            if stage == "before_commit":
                raise RuntimeError("secret-journal-marker")
        with self.assertRaises(d25.PaginationSafetyError):
            d25.append_event(
                stream, wc, ctx, event_type="entity.upsert",
                entity_id="ent-a", version=2, value="three",
                event_id="evt-s3", sequence_no=3, write_hook=fail_hook,
            )
        self.assertFalse(wc.in_transaction)
        self.assertFalse(os.path.lexists(journal))
        fd = os.open(journal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, b"stale-record-probe")
        finally:
            os.close(fd)
        try:
            with self.assertRaises(d25.PaginationSafetyError):
                d25.fetch_page(stream, wc, ctx, page_size=2)
            self.assertEqual(journal.read_bytes(), b"stale-record-probe")
        finally:
            journal.unlink()
        self.assertEqual(len(d25._WRITE_TX_REGISTRY), 0)
        ok = d25.fetch_page(stream, wc, ctx, page_size=2)
        self.assertTrue(ok["ok"] and len(ok["events"]) == 2)
        self.assertTrue(self.no_sidecars(stream["path"]))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_open_connection_timeout_values_and_begin_retry_budget(self) -> None:
        ws, anchors, stream, receiver, h, ctx = self.make_case()
        wc = h["wc"]
        self.seed(stream, wc, ctx, count=2)
        short = d25.open_connection(stream, timeout=0.04)
        longr = d25.open_connection(stream, timeout=0.30)
        writer_short = d25.open_connection(stream, timeout=0.05)
        locker = d25.open_connection(stream)
        try:
            self.assertEqual(short.execute("PRAGMA busy_timeout").fetchone(), (40,))
            self.assertEqual(longr.execute("PRAGMA busy_timeout").fetchone(), (300,))
            self.assertEqual(writer_short.execute("PRAGMA busy_timeout").fetchone(), (50,))
            locker.execute("BEGIN EXCLUSIVE")
            exc1, elapsed1, value1 = d26._busy_attempt(
                lambda: d25.fetch_page(stream, short, ctx, page_size=2)
            )
            self.assertIsInstance(exc1, d25.PaginationBusyError)
            self.assertIsNone(value1)
            self.assertGreaterEqual(elapsed1, 0.02)
            self.assertLessEqual(elapsed1, 0.35)
            self.assertFalse(short.in_transaction)
            exc2, elapsed2, value2 = d26._busy_attempt(
                lambda: d25.fetch_page(stream, longr, ctx, page_size=2)
            )
            self.assertIsInstance(exc2, d25.PaginationBusyError)
            self.assertIsNone(value2)
            self.assertGreaterEqual(elapsed2, 0.18)
            self.assertLessEqual(elapsed2, 0.90)
            self.assertGreater(elapsed2, elapsed1)
            self.assertFalse(longr.in_transaction)
            locker.execute("ROLLBACK")
            self.assertFalse(locker.in_transaction)
            self.assertTrue(d25.fetch_page(stream, longr, ctx, page_size=2)["ok"])
            # RESERVED lock (BEGIN IMMEDIATE without writes) lets guard reads pass but blocks BEGIN IMMEDIATE:
            # connection single wait=50ms, upper BEGIN retry total budget=0.5s.
            locker.execute("BEGIN IMMEDIATE")
            exc3, elapsed3, value3 = d26._busy_attempt(
                lambda: d25.append_event(
                    stream, writer_short, ctx, event_type="entity.upsert",
                    entity_id="ent-a", version=2, value="three",
                    event_id="evt-s3",
                )
            )
            self.assertIsInstance(exc3, d25.PaginationBusyError)
            self.assertIsNone(value3)
            self.assertGreaterEqual(elapsed3, 0.35)
            self.assertLessEqual(elapsed3, 1.20)
            self.assertFalse(writer_short.in_transaction)
            self.assertTrue(self.no_sidecars(stream["path"]))
            locker.execute("ROLLBACK")
            self.assertFalse(locker.in_transaction)
            retried = d25.append_event(
                stream, writer_short, ctx, event_type="entity.upsert",
                entity_id="ent-a", version=2, value="three",
                event_id="evt-s3",
            )
            self.assertEqual(retried["payload"]["version"], 2)
            snap = d25.fetch_snapshot(stream, wc, ctx)["snapshot"]
            self.assertEqual(snap["captured_sequence_no"], 3)
            self.assertTrue(self.no_sidecars(stream["path"]))
            self.assertTrue(d22.verify_workspace_anchors(anchors))
        finally:
            for conn in (short, longr, writer_short, locker):
                d25.close_connection(conn)

    def test_report_validator_strict_types_values_limits_tampering_and_failure_template(self) -> None:
        report = d26.run_sync_consistency_drill()
        d26.validate_sync_consistency_report(report)
        self.assertEqual(report["status"], "ok")
        failure = d26._failure_report()
        d26.validate_sync_consistency_report(failure)
        self.assertEqual(failure["status"], "failed")
        def mutate(func):
            item = copy.deepcopy(report)
            func(item)
            with self.assertRaises(d26.SyncConsistencyError):
                d26.validate_sync_consistency_report(item)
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
        mutate(lambda r: r.update({"limits": list(d26.FIXED_LIMITS[:-1])}))
        mutate(lambda r: r.update({"limits": ["x"] * len(d26.FIXED_LIMITS)}))
        mutate(lambda r: r["scenarios"].pop(d26.SCENARIO_NAMES[0]))
        mutate(lambda r: r["scenarios"].__setitem__("extra", r["scenarios"][d26.SCENARIO_NAMES[0]]))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]].update({"extra": True}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]].update({"passed": 1}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["checks"].pop("cleanup_ok"))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": 1}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["checks"].update({"cleanup_ok": False}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["summary"].pop("paused_page_views"))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["summary"].update({"paused_page_views": True}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["summary"].update({"paused_page_views": -1}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["summary"].update({"paused_page_views": 1.5}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[0]]["summary"].update({"paused_page_views": 9}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[1]]["summary"].update({"busy_writers_blocked": 0}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[2]]["summary"].update({"caller_transaction_guards": 0}))
        mutate(lambda r: r["scenarios"][d26.SCENARIO_NAMES[2]]["summary"].update({"unowned_journal_rejections": 0}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": False, "cleanup_scope": "current_drill_workspaces_only"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": True, "cleanup_scope": "all"}}))
        mutate(lambda r: r.update({"cleanup": {"workspace_removed": 1, "cleanup_scope": "current_drill_workspaces_only"}}))
        copy_report = copy.deepcopy(report)
        copy_report["scenarios"][d26.SCENARIO_NAMES[0]] = d26._scenario_failure(d26.SCENARIO_NAMES[0])
        copy_report["status"] = "failed"
        d26.validate_sync_consistency_report(copy_report)
        copy_report["status"] = "ok"
        with self.assertRaises(d26.SyncConsistencyError):
            d26.validate_sync_consistency_report(copy_report)

    def test_cli_drill_json_redaction_invalid_args_and_no_echo(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = d26.main(["drill"])
        self.assertEqual(rc, 0)
        report = json.loads(out.getvalue())
        d26.validate_sync_consistency_report(report)
        self.assertEqual(report["status"], "ok")
        dumped = out.getvalue()
        self.assertNotIn("/", dumped)
        self.assertNotIn("\\", dumped)
        for token in (
            "owner-alpha", "character-alpha", "pairing-alpha", "cur.",
            "secret-", "SELECT ", "sqlite", d25.lc.RUNTIME_DIR.name,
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
                rc = d26.main(argv)
            self.assertEqual(rc, 2)
            payload = json.loads(buf.getvalue())
            d26.validate_sync_consistency_report(payload)
            self.assertEqual(payload["status"], "failed")
            self.assertNotIn("synthetic-argument", buf.getvalue())

    def test_named_scenarios_exact_checks_summary_sentinel_and_residue_cleanup(self) -> None:
        sentinel = lc.Workspace.create()
        try:
            sentinel_file = sentinel.work_root / "sentinel.txt"
            sentinel_file.write_text("unchanged", encoding="utf-8")
            report = d26.run_sync_consistency_drill()
            self.assertEqual(report["format"], d26.REPORT_FORMAT)
            self.assertEqual(report["format_version"], d26.REPORT_VERSION)
            self.assertEqual(set(report["scenarios"]), set(d26.SCENARIO_NAMES))
            self.assertEqual(
                report["cleanup"],
                {"workspace_removed": True, "cleanup_scope": "current_drill_workspaces_only"},
            )
            for name in d26.SCENARIO_NAMES:
                item = report["scenarios"][name]
                self.assertTrue(item["passed"])
                self.assertEqual(set(item["checks"]), set(d26.SCENARIO_CHECKS[name]))
                self.assertTrue(all(item["checks"].values()))
                self.assertEqual(set(item["summary"]), set(d26.SCENARIO_SUMMARY_KEYS[name]))
                self.assertTrue(d26._summary_success_valid(name, item["summary"]))
                for value in item["summary"].values():
                    self.assertIs(type(value), int)
                    self.assertGreaterEqual(value, 0)
            self.assertTrue(sentinel.root.exists())
            self.assertEqual(sentinel_file.read_text(encoding="utf-8"), "unchanged")
            d26.validate_sync_consistency_report(report)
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
