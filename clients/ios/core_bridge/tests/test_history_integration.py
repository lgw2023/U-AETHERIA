"""Real IOS-05 HTTP -> Host/Core -> SQLite history-window acceptance.

These tests launch private-socket processes. A blocked socket is an explicit
failure; no fake authority, direct database seeding or skip replaces the path.
"""

from copy import deepcopy
import hashlib
import http.client
import json
import os
from pathlib import Path
import signal
import tempfile
import time
import unittest
import uuid

from clients.ios.core_bridge import CoreBridge
from clients.ios.core_bridge.bridge import REQUEST_LIMIT, RESPONSE_LIMIT


class HistoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios05-history-core-")
        self.addCleanup(self.directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.directory.name))
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        status, self.session = self.request("/ios04/session")
        self.assertEqual(status, 200)
        self.common = {k: self.session[k] for k in ("bridge_id", "core_generation", "character_id", "conversation_id")}

    def request(self, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", int(self.config["base_url"].rsplit(":", 1)[1]), timeout=8)
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        try:
            connection.request("POST" if body is not None else "GET", path, data,
                               {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def poll(self, request, predicate):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            result = request()
            if predicate(result):
                return result
            time.sleep(0.03)
        self.fail("Real Core did not reach the required history state")

    def complete(self, text):
        operation = uuid.uuid4().hex
        status, _ = self.request("/ios04/submit", {**self.common, "operation": operation, "text": text})
        self.assertEqual(status, 200)
        self.poll(lambda: self.request("/ios04/snapshot", {**self.common, "operation": operation}),
                  lambda r: r[0] == 200 and r[1]["operation"]["turn_state"] == "completed")
        return operation

    def seed(self, count=9, text=None):
        return [self.complete(text or f"IOS-05 synthetic history {index:02d}") for index in range(count)]

    def page(self, cursor=None):
        status, reply = self.request("/ios04/history", {**self.common, "cursor": cursor})
        self.assertEqual(status, 200, reply)
        self.assertEqual({k: reply[k] for k in self.bridge._scope}, self.bridge._scope)
        self.assertEqual(reply["core_generation"], self.common["core_generation"])
        return reply["history"]

    def test_real_empty_history_and_status_do_not_create_an_operation(self):
        page = self.page()
        self.assertEqual(page["as_of"], 0)
        self.assertEqual(page["items"], [])
        self.assertIsNone(page["older"])
        self.assertIsNone(page["newer"])
        status, result = self.request("/ios04/history-status", self.common)
        self.assertEqual((status, result["history_status"]), (200, {"history_seq": 0, "lifecycle": 1}))
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 0)
        self.assertEqual(audit["admissions"], [])
        self.assertTrue(audit["successful_posts_match_ledger"] and audit["history_reads_match_ledger"])
        self.assertFalse(audit["history_reads_truncated"])

    def test_macos_context_reset_keeps_ios_full_history_snapshot(self):
        from aetheria_m0.conversation import CONVERSATION_WRITES, RESET, RESET_PREVIEW

        old = self.complete("重置前仍可读")
        before = self.page()
        scope = self.bridge._scope
        preview = self.bridge._rpc(RESET_PREVIEW, **scope)
        body = {k: preview[k] for k in CONVERSATION_WRITES[RESET] - {"request_key"}}
        self.bridge._rpc(RESET, **body, request_key="from-macos")
        self.assertEqual(self.page(), before)
        current = self.bridge._rpc("conversation_context_window", **scope)
        self.assertEqual(current["items"], [])
        new = self.complete("重置后继续")
        self.assertEqual({row["operation"] for row in self.page()["items"]}, {old, new})

    def test_real_more_than_twenty_rows_page_in_one_snapshot_without_resubmission(self):
        operations = self.seed()
        before = self.bridge.audit()
        self.assertGreater(len(before["history"]), 20)
        latest = self.page()
        self.assertEqual(len(latest["items"]), 20)
        self.assertIsNotNone(latest["older"])
        self.assertIsNone(latest["newer"])
        pages = [latest]
        while pages[-1]["older"] is not None:
            pages.append(self.page(pages[-1]["older"]))
        rows = [row for page in reversed(pages) for row in page["items"]]
        self.assertEqual([row["seq"] for row in rows], [row["seq"] for row in before["history"]])
        self.assertEqual(len({row["seq"] for row in rows}), len(rows))
        self.assertTrue(all(page["as_of"] == latest["as_of"] for page in pages))
        newer = self.page(pages[-1]["newer"])
        self.assertEqual(newer["items"], latest["items"])
        after = self.bridge.audit()
        self.assertEqual(after["operation_count"], len(operations))
        self.assertEqual(after["admissions"], before["admissions"])
        self.assertEqual(after["submissions_per_operation"], {operation: 1 for operation in operations})
        self.assertTrue(after["successful_posts_match_ledger"] and after["history_reads_match_ledger"])
        durable = {row["seq"]: row for row in after["history"]}
        for row in rows:
            for key in ("operation", "turn_id", "source_event_id", "message_id", "kind", "state"):
                self.assertEqual(row[key], durable[row["seq"]][key])
            content_hash = hashlib.sha256(row["content"].encode()).hexdigest() if row["content"] is not None else None
            self.assertEqual(content_hash, durable[row["seq"]]["content_sha256"])
        original_hash = self.bridge._history_reads[0]["items"][0]["content_sha256"]
        self.bridge._history_reads[0]["items"][0]["content_sha256"] = "wrong"
        self.assertFalse(self.bridge.audit()["history_reads_match_ledger"])
        self.bridge._history_reads[0]["items"][0]["content_sha256"] = original_hash
        self.assertTrue(self.bridge.audit()["history_reads_match_ledger"])
        serialized = json.dumps(after)
        for private in ("IOS-05 synthetic history", "mock reply", self.config["token"], "signature"):
            self.assertNotIn(private, serialized)

    def test_real_new_completion_does_not_change_the_existing_read_snapshot(self):
        self.seed()
        latest = self.page()
        older = self.page(latest["older"])
        original_rows = deepcopy(latest["items"])
        new_operation = self.complete("IOS-05 explicit new message after snapshot")
        status, result = self.request("/ios04/history-status", self.common)
        self.assertEqual(status, 200)
        self.assertGreater(result["history_status"]["history_seq"], latest["as_of"])
        newer = self.page(older["newer"])
        self.assertEqual(newer["as_of"], latest["as_of"])
        self.assertEqual(newer["items"], original_rows)
        self.assertNotIn(new_operation, {row["operation"] for row in newer["items"]})
        fresh = self.page()
        self.assertEqual(fresh["as_of"], result["history_status"]["history_seq"])
        self.assertIn(new_operation, {row["operation"] for row in fresh["items"]})
        self.assertTrue(self.bridge.audit()["history_reads_match_ledger"])

    def test_real_tampered_cursor_scope_and_stale_generation_are_rejected(self):
        self.seed()
        cursor = self.page()["older"]
        before = self.bridge.audit()
        for changed in ({**cursor, "signature": "0" * 64}, {**cursor, "permission": cursor["permission"] + 1},
                        {**cursor, "as_of": cursor["as_of"] - 1}, {**cursor, "conversation_id": "other"}):
            status, result = self.request("/ios04/history", {**self.common, "cursor": changed})
            self.assertEqual((status, result), (409, {"error": {"code": "invalid_cursor"}}))
        for field in ("bridge_id", "character_id", "conversation_id"):
            status, result = self.request("/ios04/history", {**self.common, "cursor": None, field: "other"})
            self.assertEqual((status, result), (403, {"error": {"code": "scope_mismatch"}}))
        for route in ("/ios04/history", "/ios04/history-status"):
            body = {**self.common, "core_generation": "old"}
            if route.endswith("/history"):
                body["cursor"] = None
            status, result = self.request(route, body)
            self.assertEqual((status, result), (409, {"error": {"code": "stale_core"}}))
        self.assertEqual(self.bridge.audit()["admissions"], before["admissions"])

    def test_real_permission_and_conversation_lifecycle_invalidate_old_cursors(self):
        self.seed()
        before = self.page()
        character = self.bridge._rpc("character_get", character_id=self.common["character_id"])
        self.bridge._rpc("character_archive", character_id=self.common["character_id"],
                         expected_version=character["version"])
        status, result = self.request("/ios04/history", {**self.common, "cursor": before["older"]})
        self.assertEqual((status, result), (409, {"error": {"code": "invalid_cursor"}}))
        changed = self.page()
        self.assertGreater(changed["permission"], before["permission"])
        self.bridge._rpc("conversation_archive", **self.bridge._scope)
        status, result = self.request("/ios04/history", {**self.common, "cursor": changed["older"]})
        self.assertEqual((status, result), (409, {"error": {"code": "invalid_cursor"}}))
        status, result = self.request("/ios04/history-status", self.common)
        self.assertEqual(status, 200)
        self.assertGreater(result["history_status"]["lifecycle"], changed["lifecycle"])
        self.assertEqual(self.bridge.audit()["operation_count"], 9)

    def test_real_core_restart_requires_new_generation_and_a_fresh_history_cursor(self):
        self.seed()
        before = self.page()
        generation = self.common["core_generation"]
        os.kill(self.bridge._status()["core_pid"], signal.SIGKILL)
        _, session = self.poll(lambda: self.request("/ios04/session"),
                               lambda r: r[0] == 200 and r[1]["core_generation"] != generation)
        status, result = self.request("/ios04/history", {**self.common, "cursor": None})
        self.assertEqual((status, result), (409, {"error": {"code": "stale_core"}}))
        self.common["core_generation"] = session["core_generation"]
        status, result = self.request("/ios04/history", {**self.common, "cursor": before["older"]})
        self.assertEqual((status, result), (409, {"error": {"code": "invalid_cursor"}}))
        fresh = self.page()
        self.assertEqual(fresh["items"], before["items"])
        self.assertEqual(self.bridge.audit()["operation_count"], 9)
        self.assertTrue(self.bridge.audit()["history_reads_match_ledger"])

    def test_real_large_unicode_history_stays_bounded_and_records_cleanup(self):
        self.seed(text="界" * 4_000)
        pages = [self.page()]
        while pages[-1]["older"] is not None:
            pages.append(self.page(pages[-1]["older"]))
        for page in pages:
            self.assertLessEqual(len(page["items"]), 20)
            self.assertLess(len(json.dumps(page, ensure_ascii=True).encode()), RESPONSE_LIMIT)
        self.assertTrue(any(len(page["items"]) < 20 and page["older"] is not None for page in pages))
        self.assertEqual(self.request("/ios04/history", b"x" * (REQUEST_LIMIT + 1))[0], 413)
        self.bridge.close()
        audit = self.bridge.audit()
        self.assertTrue(audit["history_reads_match_ledger"])
        self.assertFalse(audit["history_reads_truncated"])
        self.assertTrue(all(audit["cleanup"].values()))
        self.assertEqual(json.loads((Path(self.directory.name) / "audit.json").read_text()), audit)


if __name__ == "__main__":
    unittest.main()
