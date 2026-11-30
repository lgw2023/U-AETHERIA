"""Real IOS-06 HTTP -> Host/Core -> SQLite search and original-location checks.

Fixtures are admitted through HTTP, never SQL seeded. A private Unix socket
failure is a failed test, not a skip or a replacement with a fake authority.
"""

from copy import deepcopy
import http.client
import json
import os
from pathlib import Path
import signal
import sqlite3
import tempfile
import time
import unittest
import uuid

from clients.ios.core_bridge import CoreBridge


class SearchLiveTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios06-search-core-")
        self.addCleanup(self.directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.directory.name))
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.configuration = self.bridge.launch_configuration()
        status, session = self.request("/ios04/session")
        self.assertEqual(status, 200)
        self.common = {key: session[key] for key in
                       ("bridge_id", "core_generation", "character_id", "conversation_id")}

    def request(self, route, body=None):
        connection = http.client.HTTPConnection(
            "127.0.0.1", int(self.configuration["base_url"].rsplit(":", 1)[1]), timeout=8)
        payload = json.dumps(body).encode() if body is not None else None
        try:
            connection.request("POST" if body is not None else "GET", route, payload,
                               {"Authorization": "Bearer " + self.configuration["token"],
                                "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def poll(self, request, predicate):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            response = request()
            if predicate(response):
                return response
            time.sleep(0.03)
        self.fail("Real Core did not reach the required search test state")

    def snapshot(self, operation):
        return self.request("/ios04/snapshot", {**self.common, "operation": operation})

    def submit(self, text, *, completed=True):
        operation = uuid.uuid4().hex
        status, response = self.request("/ios04/submit", {**self.common, "operation": operation, "text": text})
        self.assertEqual(status, 200, response)
        if completed:
            self.poll(lambda: self.snapshot(operation),
                      lambda result: result[0] == 200 and result[1]["operation"]["turn_state"] == "completed")
        return operation

    def search(self, query, speaker="all", cursor=None):
        status, response = self.request("/ios04/history-search",
                                        {**self.common, "query": query, "speaker": speaker, "cursor": cursor})
        self.assertEqual(status, 200, response)
        self.assertEqual({key: response[key] for key in self.bridge._scope}, self.bridge._scope)
        self.assertEqual(response["core_generation"], self.common["core_generation"])
        self.assertEqual((response["query"], response["speaker"]), (query.strip(), speaker))
        return response["search"]

    def locate(self, target, cursor=None):
        status, response = self.request("/ios04/history-locate", {**self.common, "target": target, "cursor": cursor})
        self.assertEqual(status, 200, response)
        return response["location"]

    def reject(self, route, body, code="invalid_cursor", status=409):
        self.assertEqual(self.request(route, body), (status, {"error": {"code": code}}))

    def expected_messages(self, query, speaker, as_of):
        # A separate, read-only transaction checks complete result membership;
        # this oracle does not invoke Core's search implementation.
        with sqlite3.connect((self.bridge._state / "core.sqlite").as_uri() + "?mode=ro", uri=True) as database:
            database.execute("BEGIN")
            rows = database.execute("""
                SELECT h.seq,e.message_id,h.operation,e.turn_id,h.kind
                FROM conversation_history h JOIN experience_sources e ON e.history_seq=h.seq
                WHERE (e.owner_id,e.character_id,e.conversation_id)=(?,?,?)
                  AND e.message_id IS NOT NULL AND h.seq<=? AND h.kind IN ('user','assistant')
                  AND (?='all' OR h.kind=?)
                  AND instr(CAST(h.content AS BLOB),CAST(? AS BLOB))>0
                ORDER BY h.seq DESC
            """, (*(self.bridge._scope[key] for key in ("owner_id", "character_id", "conversation_id")),
                  as_of, speaker, speaker, query)).fetchall()
        return rows

    def test_real_seventy_results_empty_scanned_batch_and_original_pages_share_one_snapshot(self):
        empty = self.search("needle", "user")
        self.assertEqual(empty, {"items": [], "next_cursor": None, "as_of": 0, "scanned": 0, "scanned_bytes": 0})
        operations = [self.submit(f"IOS-06 needle original {index:02d}" + (" sparse-unique" if index == 0 else ""))
                      for index in range(70)]
        before = self.bridge.audit()
        first = self.search("needle", "user")
        results = list(first["items"])
        cursor = first["next_cursor"]
        pages = 1
        while cursor is not None:
            page = self.search("needle", "user", cursor)
            self.assertEqual(page["as_of"], first["as_of"])
            self.assertLessEqual(len(page["items"]), 20)
            results.extend(page["items"])
            cursor = page["next_cursor"]
            pages += 1
            self.assertLess(pages, 10)
        identities = [tuple(item[key] for key in ("seq", "message_id", "operation", "turn_id", "kind")) for item in results]
        self.assertEqual(identities, self.expected_messages("needle", "user", first["as_of"]))
        self.assertEqual((len(results), pages), (70, 4))
        self.assertEqual(len({row["message_id"] for row in results}), 70)
        target = results[30]["target"]
        location = self.locate(target)
        centered = location["page"]
        original = next(item for item in centered["items"] if item["seq"] == target["seq"])
        self.assertEqual((original["message_id"], original["operation"], original["turn_id"]),
                         (target["message_id"], target["operation"], target["turn_id"]))
        self.assertIn("needle", original["content"])
        self.assertIsNotNone(centered["older"])
        self.assertIsNotNone(centered["newer"])
        for direction in ("older", "newer"):
            context = self.locate(target, centered[direction])["page"]
            self.assertEqual(context["as_of"], centered["as_of"])
            self.assertNotIn(target["seq"], [item["seq"] for item in context["items"]])
        sparse = self.search("sparse-unique")
        self.assertEqual((sparse["items"], sparse["scanned"]), ([], 128))
        self.assertIsNotNone(sparse["next_cursor"])
        remainder = self.search("sparse-unique", cursor=sparse["next_cursor"])
        self.assertEqual([item["operation"] for item in remainder["items"]], operations[:1])
        self.assertIsNone(remainder["next_cursor"])
        self.assertEqual(self.bridge.audit()["admissions"], before["admissions"])
        appended = self.submit("IOS-06 needle explicit new message")
        frozen = self.search("needle", "user", first["next_cursor"])
        self.assertEqual(frozen["as_of"], first["as_of"])
        self.assertNotIn(appended, [item["operation"] for item in frozen["items"]])
        self.assertEqual(self.search("needle", "user")["items"][0]["operation"], appended)
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 71)
        self.assertTrue(audit["search_reads_match_ledger"] and audit["location_reads_match_ledger"])
        self.assertFalse(audit["search_reads_truncated"] or audit["location_reads_truncated"])
        self.assertEqual(audit["submissions_per_operation"], {operation: 1 for operation in [*operations, appended]})

    def test_real_literal_speaker_and_http_recovery_do_not_change_active_operation(self):
        completed = self.submit("IOS-06 Café 内  部 🌱 %_\\")
        user = self.search("　Café\t", "user")
        self.assertEqual([item["operation"] for item in user["items"]], [completed])
        target = user["items"][0]["target"]
        for query in ("Café", "café", "内 部"):
            self.assertEqual(self.search(query)["items"], [])
        for query in ("内  部", "🌱", "%_\\"):
            self.assertEqual([item["operation"] for item in self.search(query)["items"]], [completed])
        self.assertEqual(self.search("mock reply", "user")["items"], [])
        self.assertEqual([item["kind"] for item in self.search("mock reply", "assistant")["items"]], ["assistant"])
        running = self.submit("hold", completed=False)
        _, active = self.poll(lambda: self.snapshot(running), lambda result: result[0] == 200 and result[1]["prefix"] is not None)
        before = deepcopy(active["operation"])
        self.assertNotIn(running, [item["operation"] for item in self.search("mock")["items"]])
        held_target = self.search("hold", "user")["items"][0]["target"]
        self.assertEqual(held_target["operation"], running)
        self.locate(held_target)
        self.bridge.pause_http()
        with self.assertRaises(OSError):
            self.request("/ios04/history-locate", {**self.common, "target": target, "cursor": None})
        self.bridge.resume_http()
        restored = self.locate(target)
        self.assertIn(target["message_id"], [item["message_id"] for item in restored["page"]["items"]])
        _, after = self.snapshot(running)
        self.assertEqual(after["operation"], before)
        self.assertEqual(after["core_generation"], self.common["core_generation"])
        status, cancel = self.request("/ios04/cancel", {**self.common, "operation": running})
        self.assertEqual(status, 200)
        self.assertIs(cancel["accepted"], True)
        self.poll(lambda: self.snapshot(running),
                  lambda result: result[0] == 200 and result[1]["operation"]["turn_state"] == "cancelled")
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 2)
        self.assertEqual(audit["submissions_per_operation"], {completed: 1, running: 1})
        self.assertEqual(audit["messages_per_operation"][running], {"user": 1, "assistant": 0})
        self.assertTrue(audit["search_reads_match_ledger"] and audit["location_reads_match_ledger"])

    def test_real_tampered_scope_permission_and_lifecycle_retire_signed_objects(self):
        for index in range(11):
            self.submit(f"mock IOS-06 fixture {index}")
        first = self.search("mock")
        cursor, target = first["next_cursor"], first["items"][0]["target"]
        self.assertIsNotNone(cursor)
        search_body = {**self.common, "query": "mock", "speaker": "all", "cursor": cursor}
        locate_body = {**self.common, "target": target, "cursor": None}
        before = self.bridge.audit()["admissions"]
        for fields in ({"signature": "0" * 64}, {"offset": cursor["offset"] + 1}, {"permission": cursor["permission"] + 1}):
            self.reject("/ios04/history-search", {**search_body, "cursor": {**cursor, **fields}})
        for fields in ({"signature": "0" * 64}, {"message_id": "other"}, {"query": "other"}):
            self.reject("/ios04/history-locate", {**locate_body, "target": {**target, **fields}})
        self.reject("/ios04/history-search", {**search_body, "query": "changed"})
        for route, body in (("/ios04/history-search", search_body), ("/ios04/history-locate", locate_body)):
            self.reject(route, {**body, "conversation_id": "other"}, "scope_mismatch", 403)
        character = self.bridge._rpc("character_get", character_id=self.common["character_id"])
        self.bridge._rpc("character_archive", character_id=self.common["character_id"], expected_version=character["version"])
        self.reject("/ios04/history-search", search_body)
        self.reject("/ios04/history-locate", locate_body)
        current = self.search("mock")
        current_target = current["items"][0]["target"]
        self.assertGreater(current_target["permission"], target["permission"])
        self.assertEqual(self.locate(current_target)["character_state"], "archived")
        self.bridge._rpc("conversation_archive", **self.bridge._scope)
        self.reject("/ios04/history-locate", {**locate_body, "target": current_target})
        archived = self.search("mock")
        self.assertTrue(all(item["state"] == "archived" for item in archived["items"]))
        self.assertEqual(self.locate(archived["items"][0]["target"])["state"], "archived")
        audit = self.bridge.audit()
        self.assertEqual(audit["admissions"], before)
        self.assertTrue(audit["search_reads_match_ledger"] and audit["location_reads_match_ledger"])

    def test_real_core_restart_requires_new_generation_and_credentials_and_cleans_up(self):
        for index in range(11):
            self.submit(f"mock IOS-06 restart fixture {index}")
        before = self.search("mock")
        target, cursor = before["items"][0]["target"], before["next_cursor"]
        self.assertIsNotNone(cursor)
        self.locate(target)
        generation = self.common["core_generation"]
        os.kill(self.bridge._status()["core_pid"], signal.SIGKILL)
        _, session = self.poll(lambda: self.request("/ios04/session"),
                               lambda result: result[0] == 200 and result[1]["core_generation"] != generation)
        search_body = {**self.common, "query": "mock", "speaker": "all", "cursor": None}
        locate_body = {**self.common, "target": target, "cursor": None}
        self.reject("/ios04/history-search", search_body, "stale_core")
        self.reject("/ios04/history-locate", locate_body, "stale_core")
        self.common["core_generation"] = session["core_generation"]
        self.reject("/ios04/history-search", {**search_body, **self.common, "cursor": cursor})
        self.reject("/ios04/history-locate", {**locate_body, **self.common})
        current = self.search("mock")
        self.assertEqual([item["message_id"] for item in current["items"]], [item["message_id"] for item in before["items"]])
        self.locate(current["items"][0]["target"])
        self.bridge.close()
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 11)
        self.assertTrue(audit["host_started"] and audit["core_ready"])
        self.assertTrue(audit["search_reads_match_ledger"] and audit["location_reads_match_ledger"])
        self.assertFalse(audit["search_reads_truncated"] or audit["location_reads_truncated"])
        self.assertTrue(all(audit["cleanup"].values()))
        self.assertEqual(json.loads((Path(self.directory.name) / "audit.json").read_text()), audit)
        for secret in (self.configuration["token"], '"signature":', '"query":', "mock IOS-06 restart fixture"):
            self.assertNotIn(secret, json.dumps(audit))


if __name__ == "__main__":
    unittest.main()
