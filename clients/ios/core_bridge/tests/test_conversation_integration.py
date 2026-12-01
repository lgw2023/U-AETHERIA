"""Real IOS-07 HTTP -> owned Host/Core -> SQLite multi-conversation checks.

All characters, conversations and messages are created through Core commands or
HTTP submit. A denied private Unix socket is a failure, never a skip.
"""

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


class ConversationIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios07-core-")
        self.addCleanup(self.directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.directory.name), multi_conversation=True)
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        status, session = self.request("/ios04/session")
        self.assertEqual(status, 200, session)
        self.a = {k: session[k] for k in ("bridge_id", "core_generation", "character_id", "conversation_id")}
        row = self.bridge._rpc("conversation_create", character_id=self.a["character_id"])
        self.b = {**self.a, "conversation_id": row["conversation_id"]}

    def request(self, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", int(self.config["base_url"].rsplit(":", 1)[1]), timeout=8)
        try:
            connection.request("GET" if body is None else "POST", path,
                               None if body is None else json.dumps(body).encode(),
                               {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def poll(self, request, predicate):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = request()
            if predicate(result):
                return result
            time.sleep(0.03)
        self.fail("Real Core did not reach the required conversation test state")

    def snapshot(self, common, operation):
        return self.request("/ios04/snapshot", {**common, "operation": operation})

    def submit(self, common, text, *, completed=True):
        operation = uuid.uuid4().hex
        status, result = self.request("/ios04/submit", {**common, "operation": operation, "text": text})
        self.assertEqual(status, 200, result)
        if completed:
            self.poll(lambda: self.snapshot(common, operation),
                      lambda result: result[0] == 200 and result[1]["operation"]["turn_state"] == "completed")
        return operation

    def select(self, common):
        return self.request("/ios07/session", {k: common[k] for k in ("bridge_id", "character_id", "conversation_id")})

    def directory_page(self, common, cursor=None):
        status, result = self.request("/ios07/conversations", {**common, "cursor": cursor})
        self.assertEqual(status, 200, result)
        return result["conversations"]

    def test_real_eighteen_same_name_conversations_page_without_archived_or_foreign_roles(self):
        character = self.bridge._rpc("character_get", character_id=self.a["character_id"])
        conversations = [self.bridge._rpc("conversation_manage_get", **self.bridge._scope),
                         self.bridge._rpc("conversation_manage_get", **{**self.bridge._scope,
                                          "conversation_id": self.b["conversation_id"]})]
        conversations += [self.bridge._rpc("conversation_create", character_id=self.a["character_id"]) for _ in range(16)]
        for row in conversations:
            self.bridge._rpc("conversation_rename_receipted", owner_id=row["owner_id"], character_id=row["character_id"],
                             conversation_id=row["conversation_id"], expected_permission_version=character["permission_version"],
                             expected_metadata_revision=row["metadata_revision"], request_key=uuid.uuid4().hex,
                             title="同名会话 🌱")
        archived = self.bridge._rpc("conversation_create", character_id=self.a["character_id"])
        self.bridge._rpc("conversation_archive", **{k: archived[k] for k in self.bridge._scope})
        other = self.bridge._rpc("character_create", profile={"display_name": character["display_name"]})
        foreign = self.bridge._rpc("conversation_create", character_id=other["character_id"])
        pages, items, cursor = [], [], None
        while True:
            page = self.directory_page(self.a, cursor)
            pages.append(page)
            items.extend(page["items"])
            cursor = page["next_cursor"]
            if cursor is None:
                break
            self.assertLess(len(pages), 3)
        self.assertEqual([len(page["items"]) for page in pages], [16, 2])
        with sqlite3.connect((self.bridge._state / "core.sqlite").as_uri() + "?mode=ro", uri=True) as db:
            expected = db.execute("SELECT id,rowid,title FROM conversations WHERE owner_id=? AND character_id=? "
                                  "AND state='active' ORDER BY id", (self.bridge._scope["owner_id"], self.a["character_id"])).fetchall()
        self.assertEqual([(r["conversation_id"], r["number"], r["title"]) for r in items], expected)
        status, selected = self.select({**self.a, "conversation_id": items[-1]["conversation_id"]})
        self.assertEqual((status, selected["conversation_id"]), (200, items[-1]["conversation_id"]))
        self.assertEqual(self.select({**self.a, "conversation_id": archived["conversation_id"]}),
                         (409, {"error": {"code": "archived"}}))
        self.assertEqual(self.select({**self.a, "conversation_id": foreign["conversation_id"]}),
                         (404, {"error": {"code": "not_found"}}))
        self.assertEqual(self.select({**self.a, "character_id": other["character_id"],
                                     "conversation_id": foreign["conversation_id"]})[0], 403)
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 0)
        self.assertEqual(len(audit["conversations"]), 20)
        self.assertTrue(audit["conversation_reads_match_ledger"] and audit["selection_reads_match_ledger"])
        self.assertFalse(audit["conversation_reads_truncated"] or audit["selection_reads_truncated"])

    def test_real_a_and_b_reads_and_cancellation_keep_the_original_operation_scope(self):
        b_operation = self.submit(self.b, "ios07 B original")
        a_operation = self.submit(self.a, "hold", completed=False)
        _, before = self.poll(lambda: self.snapshot(self.a, a_operation),
                              lambda result: result[0] == 200 and result[1]["prefix"] is not None)
        admissions = self.bridge.audit()["admissions"]
        self.assertEqual(self.select(self.b)[0], 200)
        self.directory_page(self.b)
        status, b_history = self.request("/ios04/history", {**self.b, "cursor": None})
        self.assertEqual(status, 200, b_history)
        self.assertEqual({r["operation"] for r in b_history["history"]["items"]}, {b_operation})
        status, b_search = self.request("/ios04/history-search", {**self.b, "query": "ios07", "speaker": "user", "cursor": None})
        self.assertEqual(status, 200, b_search)
        target = b_search["search"]["items"][0]["target"]
        self.assertEqual(target["operation"], b_operation)
        status, original = self.request("/ios04/history-locate", {**self.b, "target": target, "cursor": None})
        self.assertEqual(status, 200, original)
        self.assertEqual(self.request("/ios04/history-locate", {**self.a, "target": target, "cursor": None}),
                         (409, {"error": {"code": "invalid_cursor"}}))
        self.assertEqual(self.request("/ios04/cancel", {**self.b, "operation": a_operation}),
                         (404, {"error": {"code": "not_found"}}))
        _, after = self.snapshot(self.a, a_operation)
        self.assertEqual(after["operation"], before["operation"])
        self.assertEqual(self.bridge.audit()["admissions"], admissions)
        status, cancel = self.request("/ios04/cancel", {**self.a, "operation": a_operation})
        self.assertEqual(status, 200)
        self.assertTrue(cancel["accepted"])
        self.poll(lambda: self.snapshot(self.a, a_operation),
                  lambda result: result[0] == 200 and result[1]["operation"]["turn_state"] == "cancelled")
        audit = self.bridge.audit()
        for key in ("history_reads_match_ledger", "search_reads_match_ledger", "location_reads_match_ledger",
                    "conversation_reads_match_ledger", "selection_reads_match_ledger", "all_operations_in_scope",
                    "admitted_requests_match_ledger", "successful_posts_match_ledger"):
            self.assertTrue(audit[key], key)
        self.assertEqual(audit["submissions_per_operation"], {a_operation: 1, b_operation: 1})
        self.assertEqual(audit["messages_per_operation"][a_operation], {"user": 1, "assistant": 0})

    def test_real_drop_after_seeding_recovers_b_without_replaying_into_a(self):
        seeded_a = self.submit(self.a, "ios07 seed A")
        seeded_b = self.submit(self.b, "ios07 seed B")
        self.bridge.arm_drop_submit_response()
        operation = uuid.uuid4().hex
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request("/ios04/submit", {**self.b, "operation": operation, "text": "ios07 lost B reply"})
        self.assertEqual(self.snapshot(self.a, operation), (404, {"error": {"code": "not_found"}}))
        self.bridge.pause_http()
        self.bridge.resume_http()
        self.assertEqual(self.select(self.b)[0], 200)
        _, recovered = self.poll(lambda: self.snapshot(self.b, operation),
                                 lambda result: result[0] == 200 and result[1]["operation"]["turn_state"] == "completed")
        self.assertEqual(recovered["operation"]["response"], "mock reply")
        self.assertEqual(self.request("/ios04/session")[1]["conversation_id"], self.a["conversation_id"])
        self.bridge.close()
        audit = self.bridge.audit()
        self.assertEqual(audit["submissions_per_operation"], {seeded_a: 1, seeded_b: 1, operation: 1})
        self.assertEqual(sum(row["response_dropped"] for row in audit["requests"]), 1)
        self.assertTrue(audit["submit_response_dropped"] and all(audit["cleanup"].values()))
        self.assertTrue(audit["admitted_requests_match_ledger"] and audit["selection_reads_match_ledger"])
        self.assertEqual(json.loads((Path(self.directory.name) / "audit.json").read_text()), audit)

    def test_real_permission_change_retires_directory_cursor_and_archived_binding(self):
        for _ in range(16):
            self.bridge._rpc("conversation_create", character_id=self.a["character_id"])
        first = self.directory_page(self.a)
        cursor = first["next_cursor"]
        self.assertIsNotNone(cursor)
        for change in ({"owner_id": "foreign"}, {"character_id": "foreign"},
                        {"permission_version": cursor["permission_version"] + 1}):
            self.assertEqual(self.request("/ios07/conversations", {**self.a, "cursor": {**cursor, **change}}),
                             (409, {"error": {"code": "invalid_cursor"}}))
        parent = self.bridge._rpc("character_get", character_id=self.a["character_id"])
        archived = self.bridge._rpc("character_archive", character_id=self.a["character_id"], expected_version=parent["version"])
        self.assertEqual(self.select(self.a), (409, {"error": {"code": "archived"}}))
        self.bridge._rpc("character_restore", character_id=self.a["character_id"], expected_version=archived["version"])
        self.assertEqual(self.request("/ios07/conversations", {**self.a, "cursor": cursor}),
                         (409, {"error": {"code": "invalid_cursor"}}))
        self.assertGreater(self.directory_page(self.a)["parent"]["permission_version"], cursor["permission_version"])
        self.assertEqual(self.bridge.audit()["operation_count"], 0)

    def test_real_restart_explicit_b_session_admits_new_generation_without_default_rebinding(self):
        operation = self.submit(self.b, "ios07 durable B")
        old_generation = self.b["core_generation"]
        os.kill(self.bridge._status()["core_pid"], signal.SIGKILL)
        _, session = self.poll(lambda: self.select(self.b),
                               lambda result: result[0] == 200 and result[1]["core_generation"] != old_generation)
        self.assertEqual(session["conversation_id"], self.b["conversation_id"])
        self.assertEqual(self.snapshot(self.b, operation), (409, {"error": {"code": "stale_core"}}))
        rebound = {k: session[k] for k in self.b}
        status, result = self.snapshot(rebound, operation)
        self.assertEqual((status, result["operation"]["id"], result["operation"]["turn_state"]),
                         (200, operation, "completed"))
        self.assertEqual(self.bridge._scope["conversation_id"], self.a["conversation_id"])
        self.assertEqual(self.bridge.audit()["submissions_per_operation"], {operation: 1})


if __name__ == "__main__":
    unittest.main()
