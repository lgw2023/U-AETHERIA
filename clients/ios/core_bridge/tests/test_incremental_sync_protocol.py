"""Unit and SQLite fault-boundary tests for IOS-14 incremental sync (D25-D31)."""

from __future__ import annotations

from pathlib import Path
import time
import tempfile
from types import SimpleNamespace
import unittest

from aetheria_m0.store import Store
from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.incremental_sync import (
    ACK,
    PAGE,
    ROUTES,
    SNAPSHOT,
    compute_projection_digest,
    payload_sha256,
)


class _ReceiverMirror:
    """Reference Python mirror of CoreSyncReceiverProjection in Swift."""

    def __init__(self) -> None:
        self.conversations: dict[str, dict] = {}
        self.history: dict[int, dict] = {}
        self.memories: dict[str, dict] = {}
        self.tombstones: dict[str, dict] = {}
        self.seen_events: dict[str, str] = {}
        self.confirmed_seq: int = 0
        self.cursor: dict | None = None

    def digest(self) -> str:
        return compute_projection_digest(
            conversations=list(self.conversations.values()),
            history=list(self.history.values()),
            memories=list(self.memories.values()),
            tombstones=list(self.tombstones.values()),
        )

    def local_progress(self) -> dict:
        return {"confirmed_seq": self.confirmed_seq, "state_digest": self.digest()}

    def apply_snapshot(self, snap: dict) -> None:
        self.conversations = {c["conversation_id"]: dict(c) for c in snap["conversations"]}
        self.history = {int(h["seq"]): dict(h) for h in snap["history"]}
        self.tombstones = {t["memory_id"]: dict(t) for t in snap["tombstones"]}
        self.memories = {
            m["memory_id"]: dict(m)
            for m in snap["memories"]
            if m["memory_id"] not in self.tombstones
        }
        self.seen_events.clear()
        self.confirmed_seq = int(snap["captured_seq"])
        self.cursor = dict(snap["next_cursor"])
        assert self.digest() == snap["state_digest"]

    def apply_page(self, page: dict) -> None:
        for ev in page["items"]:
            assert payload_sha256(ev["payload"]) == ev["payload_hash"]
            ev_id = ev["event_id"]
            if ev_id in self.seen_events:
                assert self.seen_events[ev_id] == ev["payload_hash"]
                continue
            assert ev["sequence_no"] == self.confirmed_seq + 1
            ekind = ev["entity_kind"]
            eid = ev["entity_id"]
            payload = dict(ev["payload"])
            if ekind == "conversation":
                prev = self.conversations.get(eid)
                if prev is None or ev["entity_version"] >= prev["version"]:
                    self.conversations[eid] = payload
            elif ekind == "history":
                self.history[int(eid)] = payload
            elif ekind == "memory":
                if ev["event_type"] == "memory.deleted":
                    self.memories.pop(eid, None)
                    self.tombstones[eid] = payload
                elif eid not in self.tombstones:
                    prev_m = self.memories.get(eid)
                    if prev_m is None or ev["entity_version"] >= prev_m["version"]:
                        self.memories[eid] = payload
            self.seen_events[ev_id] = ev["payload_hash"]
            self.confirmed_seq = ev["sequence_no"]
        self.cursor = dict(page["next_cursor"])


class IncrementalSyncProtocolTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="ios14-proto-")
        self.addCleanup(self._tmp.cleanup)
        self.out = Path(self._tmp.name) / "evidence"
        self.state = Path(self._tmp.name) / "state"
        self.state.mkdir(parents=True, mode=0o700)
        self.store = Store(self.state / "core.sqlite")
        self.addCleanup(self.store.close)

        self.owner_id = self.store.identity.owner_id
        char = self.store.identity.create({"display_name": "Qiguang"})
        self.character_id = char["character_id"]
        conv = self.store.conversations.create(self.character_id)
        self.conversation_id = conv["conversation_id"]
        self.generation = "g" * 32

        self.bridge = CoreBridge(output_directory=self.out, incremental_sync=True)
        self.bridge._state = self.state
        self.bridge._started = time.monotonic()
        self.bridge._proc = SimpleNamespace(pid=99999, poll=lambda: None)
        self.bridge._scope = {
            "owner_id": self.owner_id,
            "character_id": self.character_id,
            "conversation_id": self.conversation_id,
        }
        self.bridge._rpc = lambda method, **kw: (
            {"host_pid": 99999, "core_pid": 99998, "adapter": "mock", "runtime": "ready", "generation": self.generation}
            if method == "status"
            else {}
        )
        self.base_req = {
            "bridge_id": self.bridge.bridge_id,
            "core_generation": self.generation,
            "character_id": self.character_id,
            "conversation_id": self.conversation_id,
        }

    def test_opt_in_gate_returns_404_when_disabled(self) -> None:
        disabled = CoreBridge(output_directory=self.out)
        disabled._scope = dict(self.bridge._scope)
        for route in ROUTES:
            with self.assertRaises(BridgeError) as err:
                disabled._check_body(route, {})
            self.assertEqual(err.exception.status, 404)

        with self.assertRaises(BridgeError):
            CoreBridge(output_directory=self.out, drop_sync_response=True)

    def test_snapshot_incremental_pages_cursor_hmac_and_d31_rollback_breaker(self) -> None:
        mirror = _ReceiverMirror()
        res_snap, _ = self.bridge._handle(
            SNAPSHOT,
            {**self.base_req, "pairing_id": "iphone_a", "local_progress": None, "allow_resync": False},
        )
        mirror.apply_snapshot(res_snap["snapshot"])
        self.assertEqual(mirror.confirmed_seq, 1)

        ack_res, _ = self.bridge._handle(
            ACK,
            {
                **self.base_req,
                "pairing_id": "iphone_a",
                "confirmed_seq": mirror.confirmed_seq,
                "state_digest": mirror.digest(),
            },
        )
        self.assertEqual(ack_res["ack"]["status"], "initialized")

        c2 = self.store.conversations.create(self.character_id)["conversation_id"]
        c3 = self.store.conversations.create(self.character_id)["conversation_id"]
        self.assertNotEqual(c2, c3)

        page1, _ = self.bridge._handle(
            PAGE,
            {
                **self.base_req,
                "pairing_id": "iphone_a",
                "cursor": mirror.cursor,
                "limit": 1,
                "local_progress": mirror.local_progress(),
            },
        )
        self.assertTrue(page1["page"]["has_more"])
        self.assertEqual(len(page1["page"]["items"]), 1)
        mirror.apply_page(page1["page"])

        page2, _ = self.bridge._handle(
            PAGE,
            {
                **self.base_req,
                "pairing_id": "iphone_a",
                "cursor": mirror.cursor,
                "limit": 4,
                "local_progress": mirror.local_progress(),
            },
        )
        self.assertFalse(page2["page"]["has_more"])
        mirror.apply_page(page2["page"])
        self.assertEqual(mirror.confirmed_seq, 3)

        ack2, _ = self.bridge._handle(
            ACK,
            {
                **self.base_req,
                "pairing_id": "iphone_a",
                "confirmed_seq": mirror.confirmed_seq,
                "state_digest": mirror.digest(),
            },
        )
        self.assertEqual(ack2["ack"]["status"], "advanced")

        forged = dict(mirror.cursor, seq=2)
        with self.assertRaises(BridgeError) as bad_cur:
            self.bridge._handle(
                PAGE,
                {
                    **self.base_req,
                    "pairing_id": "iphone_a",
                    "cursor": forged,
                    "limit": 2,
                    "local_progress": {"confirmed_seq": 2, "state_digest": mirror.digest()},
                },
            )
        self.assertEqual(bad_cur.exception.code, "invalid_cursor")

        with self.assertRaises(BridgeError) as wrong_pair:
            self.bridge._handle(
                PAGE,
                {
                    **self.base_req,
                    "pairing_id": "iphone_b",
                    "cursor": mirror.cursor,
                    "limit": 2,
                    "local_progress": mirror.local_progress(),
                },
            )
        self.assertEqual(wrong_pair.exception.code, "invalid_cursor")

        old_cursor = res_snap["snapshot"]["next_cursor"]
        old_digest = res_snap["snapshot"]["state_digest"]
        with self.assertRaises(BridgeError) as rb_page:
            self.bridge._handle(
                PAGE,
                {
                    **self.base_req,
                    "pairing_id": "iphone_a",
                    "cursor": old_cursor,
                    "limit": 2,
                    "local_progress": {"confirmed_seq": 1, "state_digest": old_digest},
                },
            )
        self.assertEqual(rb_page.exception.code, "rollback_detected")

        with self.assertRaises(BridgeError) as rb_snap:
            self.bridge._handle(
                SNAPSHOT,
                {
                    **self.base_req,
                    "pairing_id": "iphone_a",
                    "local_progress": {"confirmed_seq": 1, "state_digest": old_digest},
                    "allow_resync": False,
                },
            )
        self.assertEqual(rb_snap.exception.code, "rollback_detected")

        recovered, _ = self.bridge._handle(
            SNAPSHOT,
            {
                **self.base_req,
                "pairing_id": "iphone_a",
                "local_progress": {"confirmed_seq": 1, "state_digest": old_digest},
                "allow_resync": True,
            },
        )
        mirror.apply_snapshot(recovered["snapshot"])
        self.assertEqual(mirror.confirmed_seq, 3)

    def test_compaction_watermark_and_corrupt_ack_digest_boundaries(self) -> None:
        mirror = _ReceiverMirror()
        snap, _ = self.bridge._handle(
            SNAPSHOT,
            {**self.base_req, "pairing_id": "iphone_c", "local_progress": None, "allow_resync": False},
        )
        mirror.apply_snapshot(snap["snapshot"])
        self.store.conversations.create(self.character_id)
        self.store.conversations.create(self.character_id)

        self.bridge._sync.set_compaction_watermark(self.owner_id, self.character_id, self.generation, 2)
        with self.assertRaises(BridgeError) as resync_err:
            self.bridge._handle(
                PAGE,
                {
                    **self.base_req,
                    "pairing_id": "iphone_c",
                    "cursor": mirror.cursor,
                    "limit": 4,
                    "local_progress": mirror.local_progress(),
                },
            )
        self.assertEqual(resync_err.exception.code, "resync_required")

        fresh, _ = self.bridge._handle(
            SNAPSHOT,
            {**self.base_req, "pairing_id": "iphone_c", "local_progress": None, "allow_resync": True},
        )
        mirror.apply_snapshot(fresh["snapshot"])
        with self.assertRaises(BridgeError) as bad_ack:
            self.bridge._handle(
                ACK,
                {
                    **self.base_req,
                    "pairing_id": "iphone_c",
                    "confirmed_seq": mirror.confirmed_seq,
                    "state_digest": "0" * 64,
                },
            )
        self.assertEqual(bad_ack.exception.code, "state_conflict")


if __name__ == "__main__":
    unittest.main()
