"""IOS-11 owned HTTP/Host/Core integration candidate; run on the project Mac."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import uuid

from aetheria_m0.store import VERSION
from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.memory_center import STATUS, QUEUE, INSPECT, SEARCH, EVIDENCE, REVIEW, ROUTES, ZERO
from clients.ios.core_bridge.role_selection import CHARACTERS, CONVERSATIONS, SESSION

ENVELOPE = ("bridge_id", "core_generation", "character_id", "conversation_id")
QUERY = {"keyword": "", "memory_type": None, "subject_actor_id": None}


class MemoryHTTPBoundaryTests(unittest.TestCase):
    def test_separate_opt_in_and_scope_before_rpc(self):
        with tempfile.TemporaryDirectory(prefix="ios11-boundary-") as folder:
            d = Path(folder)
            for kwargs in ({"memory_center": True}, {"multi_conversation": True, "role_selection": True, "memory_center": 1},
                           {"multi_conversation": True, "role_selection": True, "drop_memory_response": True}):
                with self.assertRaises(BridgeError):
                    CoreBridge(output_directory=d, **kwargs)
            old = CoreBridge(output_directory=d, multi_conversation=True, role_selection=True)
            for path in ROUTES:
                with self.assertRaises(BridgeError) as caught:
                    old._check_body(path, {})
                self.assertEqual(caught.exception.status, 404)
            bridge = CoreBridge(output_directory=d, multi_conversation=True, role_selection=True, memory_center=True)
            bridge._scope = {"owner_id": "owner", "character_id": "role", "conversation_id": "chat"}
            scope = {"bridge_id": bridge.bridge_id, "core_generation": "generation", "character_id": "role", "conversation_id": "chat"}
            bridge._check_body(STATUS, scope)
            for patch, status in (({"owner_id": "owner"}, 400), ({"character_id": "other"}, 403),
                                  ({"conversation_id": "other"}, 403), ({"bridge_id": "other"}, 403)):
                with self.assertRaises(BridgeError) as caught:
                    bridge._check_body(STATUS, {**scope, **patch})
                self.assertEqual(caught.exception.status, status)
            self.assertFalse(bridge._memory.attempts)


class MemoryCenterIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="ios11-memory-")
        self.addCleanup(folder.cleanup)
        self.bridge = CoreBridge(output_directory=Path(folder.name), multi_conversation=True,
                                 role_selection=True, memory_center=True, drop_memory_response=True)
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        session = self.ok("/ios04/session")
        self.a = {k: session[k] for k in ENVELOPE}
        self.owner = session["owner_id"]
        self.permission = self.ok(STATUS, self.a)["permission_version"]

    def request(self, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", int(self.config["base_url"].rsplit(":", 1)[1]), timeout=8)
        try:
            connection.request("POST" if body is not None else "GET", path,
                               None if body is None else json.dumps(body).encode(),
                               {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def ok(self, path, body=None):
        status, result = self.request(path, body)
        self.assertEqual(status, 200, result)
        return result

    def scoped(self, scope=None):
        return {**(scope or self.a), "expected_permission_version": self.permission}

    def seed_candidate(self, text):
        operation = uuid.uuid4().hex
        self.ok("/ios04/submit", {**self.a, "operation": operation, "text": text})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.ok("/ios04/snapshot", {**self.a, "operation": operation})["operation"]["turn_state"] == "completed":
                break
            time.sleep(0.03)
        else:
            self.fail("Owned Core did not complete the source turn")
        history = self.ok("/ios04/history", {**self.a, "cursor": None})["history"]
        source = next(row["source_event_id"] for row in history["items"] if row["operation"] == operation and row["kind"] == "user")
        candidate = self.bridge._rpc("memory_extract", owner_id=self.owner, character_id=self.a["character_id"],
                                     source_event_id=source, allow=True)["candidate_id"]
        return candidate, source

    def search(self, scope=None):
        return self.ok(SEARCH, {**self.scoped(scope), "query": QUERY, "cursor": None})["items"]

    def test_review_receipt_recovery_correction_and_local_suppression(self):
        self.assertEqual(self.search(), [])
        candidate, source = self.seed_candidate("我喜欢咖啡")
        queue = self.ok(QUEUE, {**self.scoped(), "cursor": None})["items"]
        self.assertIn(candidate, [row["id"] for row in queue])
        detail = self.ok(INSPECT, {**self.scoped(), "candidate_id": candidate})["candidate"]
        evidence = self.ok(EVIDENCE, {**self.scoped(), "target_kind": "candidate", "target_id": candidate,
                                      "version": detail["version"], "subject_actor_id": None, "cursor": None})["items"]
        self.assertEqual([row["source_event_id"] for row in evidence], [source])
        self.assertEqual(self.search(), [])
        accept = {**self.scoped(), "target_id": candidate, "request_key": "accept-coffee",
                  "change": {"action": "accept", "expected_version": detail["version"]}}
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request(REVIEW, accept)
        interim = self.bridge.audit()
        self.assertFalse(interim["memory_receipts_match_ledger"])
        self.assertEqual(interim["memory_unreconciled_committed_keys"], ["accept-coffee"])
        accepted = self.ok(REVIEW, accept)["receipt"]
        memory = accepted["memory_id"]
        first = self.search()[0]
        self.assertEqual((first["id"], first["version"]), (memory, accepted["memory_version"]))
        original = self.ok(EVIDENCE, {**self.scoped(), "target_kind": "memory", "target_id": memory,
                                      "version": first["version"], "subject_actor_id": first["subject_actor_id"], "cursor": None})["items"]
        self.assertEqual([row["source_event_id"] for row in original], [source])
        correct = {**self.scoped(), "target_id": memory, "request_key": "correct-coffee",
                   "change": {"action": "correct", "expected_version": first["version"], "content": "喜欢：茶"}}
        corrected = self.ok(REVIEW, correct)["receipt"]
        self.assertEqual(corrected["version"], first["version"] + 1)
        self.assertEqual(self.search()[0]["content"], "喜欢：茶")
        self.assertEqual(self.ok(REVIEW, accept)["receipt"], accepted)
        self.assertEqual(self.search()[0]["version"], corrected["version"])

        role = self.bridge._rpc("character_create", profile={"display_name": "IOS11 Synthetic B"})
        chat = self.bridge._rpc("conversation_create", character_id=role["character_id"])
        roles = self.ok(CHARACTERS, {**self.a, "cursor": None})["characters"]["items"]
        selected = next(row for row in roles if row["character_id"] == role["character_id"])
        fields = {"target_character_id": selected["character_id"], "expected_permission_version": selected["permission_version"],
                  "expected_profile_version": selected["profile_version"]}
        target = self.ok(CONVERSATIONS, {**self.a, **fields, "cursor": None})["conversations"]["items"][0]
        self.assertEqual(target["conversation_id"], chat["conversation_id"])
        self.ok(SESSION, {**self.a, **fields, "target_conversation_id": target["conversation_id"],
                          "expected_version": target["version"], "expected_metadata_revision": target["metadata_revision"]})
        b = {**self.a, "character_id": selected["character_id"], "conversation_id": target["conversation_id"]}
        self.assertEqual(self.search(b), [])
        self.assertEqual(self.request(INSPECT, {**self.scoped(b), "candidate_id": candidate}), (404, {"error": {"code": "not_found"}}))
        self.assertEqual(self.request(REVIEW, {**accept, **self.scoped(b)}), (409, {"error": {"code": "id_conflict"}}))

        forget = {**self.scoped(), "target_id": memory, "request_key": "forget-coffee",
                  "change": {"action": "forget", "expected_version": corrected["version"]}}
        self.assertEqual(self.ok(REVIEW, forget)["receipt"]["status"], "suppressed_local")
        self.assertEqual(self.search(), [])
        self.assertEqual(self.request(EVIDENCE, {**self.scoped(), "target_kind": "memory", "target_id": memory,
                                                "version": corrected["version"], "subject_actor_id": first["subject_actor_id"],
                                                "cursor": None}), (409, {"error": {"code": "evidence_unavailable"}}))
        history = self.ok("/ios04/history", {**self.a, "cursor": None})["history"]
        self.assertTrue(any(row["source_event_id"] == source for row in history["items"]))
        report = self.bridge.audit()
        self.assertTrue(report["memory_receipts_match_ledger"])
        self.assertFalse(report["memory_reads_truncated"] or report["memory_replies_truncated"])
        self.assertEqual(report["memory_schema"], VERSION)
        self.assertEqual(report["memory_counts"], dict.fromkeys(ZERO, 0))
        self.assertEqual(report["operation_count"], 1)
        with closing(sqlite3.connect((self.bridge._state / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM memory_reviews WHERE memory_id=?", (memory,)).fetchone()[0], 3)
            self.assertEqual(db.execute("SELECT count(*) FROM memory_tombstones WHERE memory_id=?", (memory,)).fetchone()[0], 1)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())


if __name__ == "__main__":
    unittest.main()
