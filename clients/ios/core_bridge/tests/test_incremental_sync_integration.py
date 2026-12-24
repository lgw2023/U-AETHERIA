"""Live HTTP/Host/Core integration tests for IOS-14 incremental sync & tombstones."""

from __future__ import annotations

import http.client
import json
from pathlib import Path
import tempfile
import time
import unittest
import uuid

from clients.ios.core_bridge import CoreBridge
from clients.ios.core_bridge.incremental_sync import ACK, PAGE, SNAPSHOT
from clients.ios.core_bridge.memory_center import INSPECT, REVIEW, SEARCH, STATUS
from clients.ios.core_bridge.tests.test_incremental_sync_protocol import _ReceiverMirror

ENVELOPE = ("bridge_id", "core_generation", "character_id", "conversation_id")
QUERY = {"keyword": "", "memory_type": None, "subject_actor_id": None}


class IncrementalSyncIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._folder = tempfile.TemporaryDirectory(prefix="ios14-live-")
        self.addCleanup(self._folder.cleanup)
        self.out = Path(self._folder.name) / "evidence"
        self.bridge = CoreBridge(
            output_directory=self.out,
            multi_conversation=True,
            role_selection=True,
            memory_center=True,
            incremental_sync=True,
            drop_sync_response=True,
        )
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        session = self.ok("/ios04/session")
        self.scope = {k: session[k] for k in ENVELOPE}
        self.owner = session["owner_id"]
        self.permission = self.ok(STATUS, self.scope)["permission_version"]

    def request(self, path: str, body: dict | None = None) -> tuple[int, dict]:
        port = int(self.config["base_url"].rsplit(":", 1)[1])
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        try:
            conn.request(
                "POST" if body is not None else "GET",
                path,
                None if body is None else json.dumps(body).encode("utf-8"),
                {
                    "Authorization": "Bearer " + self.config["token"],
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read())
        finally:
            conn.close()

    def ok(self, path: str, body: dict | None = None) -> dict:
        status, result = self.request(path, body)
        self.assertEqual(status, 200, result)
        return result

    def _run_turn_and_extract_memory(self, text: str) -> str:
        op = uuid.uuid4().hex
        self.ok("/ios04/submit", {**self.scope, "operation": op, "text": text})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            snap = self.ok("/ios04/snapshot", {**self.scope, "operation": op})
            if snap["operation"]["turn_state"] == "completed":
                break
            time.sleep(0.03)
        else:
            self.fail("Core did not finish turn")
        history = self.ok("/ios04/history", {**self.scope, "cursor": None})["history"]
        source_event_id = next(
            row["source_event_id"]
            for row in history["items"]
            if row["operation"] == op and row["kind"] == "user"
        )
        cand = self.bridge._rpc(
            "memory_extract",
            owner_id=self.owner,
            character_id=self.scope["character_id"],
            source_event_id=source_event_id,
            allow=True,
        )["candidate_id"]
        detail = self.ok(
            INSPECT,
            {**self.scope, "expected_permission_version": self.permission, "candidate_id": cand},
        )["candidate"]
        self.ok(
            REVIEW,
            {
                **self.scope,
                "expected_permission_version": self.permission,
                "target_id": cand,
                "request_key": "acc-" + uuid.uuid4().hex[:16],
                "change": {"action": "accept", "expected_version": detail["version"]},
            },
        )
        items = self.ok(
            SEARCH,
            {
                **self.scope,
                "expected_permission_version": self.permission,
                "query": QUERY,
                "cursor": None,
            },
        )["items"]
        self.assertTrue(items)
        return str(items[0]["id"])

    def test_live_end_to_end_dialogue_memory_tombstone_and_dropped_ack_recovery(self) -> None:
        receiver = _ReceiverMirror()
        initial = self.ok(
            SNAPSHOT,
            {**self.scope, "pairing_id": "iphone_17_pro", "local_progress": None, "allow_resync": False},
        )
        receiver.apply_snapshot(initial["snapshot"])

        # Seed real turn + accepted memory in live M0 Core.
        memory_id = self._run_turn_and_extract_memory("我喜欢咖啡")

        # Pull incremental delta pages until caught up.
        while True:
            page_env = self.ok(
                PAGE,
                {
                    **self.scope,
                    "pairing_id": "iphone_17_pro",
                    "cursor": receiver.cursor,
                    "limit": 2,
                    "local_progress": receiver.local_progress(),
                },
            )
            receiver.apply_page(page_env["page"])
            if not page_env["page"]["has_more"]:
                break

        self.assertIn(memory_id, receiver.memories)
        self.assertNotIn(memory_id, receiver.tombstones)

        # First /ios14/sync-ack intentionally drops HTTP response after committing on source!
        port = int(self.config["base_url"].rsplit(":", 1)[1])
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
        ack_body = {
            **self.scope,
            "pairing_id": "iphone_17_pro",
            "confirmed_seq": receiver.confirmed_seq,
            "state_digest": receiver.digest(),
        }
        try:
            conn.request(
                "POST",
                ACK,
                json.dumps(ack_body).encode("utf-8"),
                {
                    "Authorization": "Bearer " + self.config["token"],
                    "Content-Type": "application/json",
                },
            )
            with self.assertRaises(http.client.HTTPException):
                conn.getresponse()
        finally:
            conn.close()

        # Retrying the exact same ack after network drop succeeds idempotently with status="confirmed"!
        retry_ack = self.ok(ACK, ack_body)
        self.assertEqual(retry_ack["ack"]["status"], "confirmed")

        # Now forget the memory in Core -> creates a real memory_tombstone!
        self.ok(
            REVIEW,
            {
                **self.scope,
                "expected_permission_version": self.permission,
                "target_id": memory_id,
                "request_key": "fgt-" + uuid.uuid4().hex[:16],
                "change": {"action": "forget", "expected_version": 1},
            },
        )

        # Pull tombstone delta page and verify memory is purged & tombstoned, matching full snapshot digest!
        tomb_page = self.ok(
            PAGE,
            {
                **self.scope,
                "pairing_id": "iphone_17_pro",
                "cursor": receiver.cursor,
                "limit": 8,
                "local_progress": receiver.local_progress(),
            },
        )
        receiver.apply_page(tomb_page["page"])
        self.assertNotIn(memory_id, receiver.memories)
        self.assertIn(memory_id, receiver.tombstones)

        final_ack = self.ok(
            ACK,
            {
                **self.scope,
                "pairing_id": "iphone_17_pro",
                "confirmed_seq": receiver.confirmed_seq,
                "state_digest": receiver.digest(),
            },
        )
        self.assertEqual(final_ack["ack"]["status"], "advanced")

        audit = self.bridge.audit()
        self.assertTrue(audit["incremental_sync"])
        self.assertTrue(audit["sync_response_dropped"])
        self.assertEqual(audit["sync_persisted_pairings"], 1)
        self.assertNotIn("咖啡", json.dumps(audit, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
