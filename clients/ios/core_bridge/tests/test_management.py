"""IOS-08 bridge protocol units and real Host/Core receipt scenarios.

The fake authority checks the adapter only. Real HTTP -> Host/Core -> SQLite
tests below fail rather than skip if private IPC cannot start.
"""
from copy import deepcopy
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
import uuid

from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.management import WRITES, payload_digest


class ManagementProtocolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ios08-unit-")
        self.addCleanup(self.temp.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.temp.name), multi_conversation=True,
                                 conversation_management=True)
        self.bridge._scope = {"owner_id": "owner", "character_id": "character", "conversation_id": "chat-a"}
        self.common = {"bridge_id": self.bridge.bridge_id, "core_generation": "generation",
                       "character_id": "character", "conversation_id": "chat-a"}
        self.management = self.bridge._management

    def write(self, action, **extra):
        return {**self.common, "request_key": "ios08-key", "expected_permission_version": 1, **extra}

    def test_management_requires_separate_opt_in(self):
        self.bridge._management = None
        with self.assertRaises(BridgeError) as error:
            self.bridge._check_body("/ios08/create", self.write("create"))
        self.assertEqual(error.exception.status, 404)

    def test_invalid_fields_types_and_current_archive_rejected_before_rpc(self):
        for path, value in [
            ("/ios08/create", self.write("create", owner_id="other")),
            ("/ios08/create", self.write("create", expected_permission_version=True)),
            ("/ios08/create", self.write("create", request_key="a" * 65)),
            ("/ios08/archive", self.write("archive", target_id="chat-a", expected_version=1)),
            ("/ios08/rename", self.write("rename", target_id="chat-b", expected_metadata_revision=1, title="bad\nline")),
            ("/ios08/rename", self.write("rename", target_id="chat-b", expected_metadata_revision=1, title="a" * 81)),
            ("/ios08/conversations", {**self.common, "filter_state": "all", "cursor": None}),
        ]:
            with self.subTest(path=path, value=value), self.assertRaises(BridgeError):
                self.bridge._check_body(path, value)

    def test_archived_cursor_cannot_be_used_for_active_page(self):
        cursor = {"owner_id": "owner", "character_id": "character", "permission_version": 1,
                  "filter_state": "archived", "after": "chat-b"}
        self.bridge._check_body("/ios08/conversations",
                                {**self.common, "filter_state": "archived", "cursor": cursor})
        with self.assertRaises(BridgeError):
            self.bridge._check_body("/ios08/conversations",
                                    {**self.common, "filter_state": "active", "cursor": cursor})

    def test_response_is_historical_receipt_plus_later_current(self):
        row = {**self.bridge._scope, "conversation_id": "chat-b", "character_state": "active",
               "number": 2, "created_at": 10, "state": "active", "version": 3,
               "metadata_revision": 4, "title": "later"}
        receipt = {"conversation_id": "chat-b", "state": "active", "version": 1,
                   "metadata_revision": 2, "changed": True}
        self.bridge._conversation_capability = lambda: None
        self.bridge._conversation_target = lambda scope: (row, {"permission_version": 1})
        seen = []
        def rpc(method, **fields):
            seen.append((method, fields))
            return {"receipt": deepcopy(receipt), "current": deepcopy(row)}
        self.bridge._rpc = rpc
        value = self.write("rename", target_id="chat-b", expected_metadata_revision=1, title=" old ")
        self.bridge._check_body("/ios08/rename", value)
        result = self.management.dispatch("/ios08/rename", value, self.bridge._scope)
        self.assertEqual(result["receipt"], receipt)
        self.assertEqual(result["current"]["title"], "later")
        self.assertEqual(seen[0][1]["title"], " old ")
        self.assertEqual(seen[0][1]["expected_metadata_revision"], 1)
        self.assertEqual(seen[0][1]["conversation_id"], "chat-b")
        self.assertEqual(seen[0][1]["request_key"], "ios08-key")
        # Neither a mismatched receipt identity nor a boolean masquerading as
        # an integer is allowed to reach native state.
        receipt["conversation_id"] = "foreign"
        with self.assertRaises(BridgeError):
            self.management.dispatch("/ios08/rename", value, self.bridge._scope)
        receipt["conversation_id"] = "chat-b"
        receipt["version"] = True
        with self.assertRaises(BridgeError):
            self.management.dispatch("/ios08/rename", value, self.bridge._scope)

    def test_unreconciled_committed_receipt_is_not_a_successful_empty_audit(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE conversation_receipts(owner_id,request_key,method,digest,character_id,conversation_id,result)")
        attempt = {"owner_id": "owner", "request_key": "key", "method": WRITES["/ios08/create"],
                   "payload_sha256": payload_digest({"owner_id": "owner"})}
        self.management.attempts.append(attempt)
        db.execute("INSERT INTO conversation_receipts VALUES(?,?,?,?,?,?,?)",
                   ("owner", "key", attempt["method"], attempt["payload_sha256"], "character", "new", "{}"))
        report = self.management.audit(db)
        self.assertFalse(report["management_writes_match_ledger"])
        self.assertEqual(report["management_unreconciled_committed_keys"], [["owner", "key"]])


class ManagementIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ios08-core-")
        self.addCleanup(self.temp.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.temp.name), multi_conversation=True,
                                 conversation_management=True, drop_management_response=True)
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        status, session = self.request("/ios04/session")
        self.assertEqual(status, 200)
        self.common = {k: session[k] for k in ("bridge_id", "core_generation", "character_id", "conversation_id")}
        parent = self.bridge._rpc("character_get", character_id=session["character_id"])
        self.permission = parent["permission_version"]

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

    def command(self, **extra):
        return {**self.common, "request_key": uuid.uuid4().hex,
                "expected_permission_version": self.permission, **extra}

    def checked(self, path, body):
        status, result = self.request(path, body)
        self.assertEqual(status, 200, result)
        return result

    def test_real_lost_create_rename_conflict_archive_restore_and_late_replay(self):
        create = self.command()
        # A response is lost only after the real Core write and bridge
        # validation. Reconcile using exactly the same command.
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request("/ios08/create", create)
        pending_audit = self.bridge.audit()
        self.assertFalse(pending_audit["management_writes_match_ledger"])
        self.assertEqual(pending_audit["management_unreconciled_committed_keys"],
                         [[self.bridge._scope["owner_id"], create["request_key"]]])
        first = self.checked("/ios08/create", create)
        target = first["current"]["conversation_id"]
        self.assertNotEqual(target, self.common["conversation_id"])
        self.assertTrue(first["receipt"]["changed"])
        self.assertIsNone(first["current"]["title"])
        self.assertEqual(self.request("/ios08/create", {**create, "expected_permission_version": self.permission + 1})[0], 409)

        preview = self.checked("/ios08/target", {**self.common, "target_id": target})
        self.assertEqual(preview["target"], first["current"])
        rename = self.command(target_id=target, expected_metadata_revision=preview["target"]["metadata_revision"], title="  合成 🌱  ")
        renamed = self.checked("/ios08/rename", rename)
        self.assertEqual(renamed["current"]["title"], "合成 🌱")
        clear = self.command(target_id=target, expected_metadata_revision=renamed["current"]["metadata_revision"], title=" \u3000 ")
        cleared = self.checked("/ios08/rename", clear)
        self.assertIsNone(cleared["current"]["title"])
        replay = self.checked("/ios08/rename", rename)
        self.assertEqual(replay["receipt"], renamed["receipt"])
        self.assertEqual(replay["current"], cleared["current"])
        conflict = self.command(target_id=target, expected_metadata_revision=rename["expected_metadata_revision"], title="stale")
        self.assertEqual(self.request("/ios08/rename", conflict), (409, {"error": {"code": "version_conflict"}}))

        self.assertEqual(self.request("/ios08/archive", self.command(target_id=self.common["conversation_id"], expected_version=1)),
                         (409, {"error": {"code": "current_conversation"}}))
        archive = self.command(target_id=target, expected_version=cleared["current"]["version"])
        archived = self.checked("/ios08/archive", archive)
        self.assertEqual(archived["current"]["state"], "archived")
        active = self.checked("/ios08/conversations", {**self.common, "filter_state": "active", "cursor": None})
        old = self.checked("/ios08/conversations", {**self.common, "filter_state": "archived", "cursor": None})
        self.assertNotIn(target, [x["conversation_id"] for x in active["conversations"]["items"]])
        self.assertIn(target, [x["conversation_id"] for x in old["conversations"]["items"]])
        restore = self.command(target_id=target, expected_version=archived["current"]["version"])
        restored = self.checked("/ios08/restore", restore)
        self.assertEqual(restored["current"]["state"], "active")
        replay = self.checked("/ios08/archive", archive)
        self.assertEqual(replay["receipt"], archived["receipt"])
        self.assertEqual(replay["current"], restored["current"])

        with sqlite3.connect((self.bridge._state / "core.sqlite").as_uri() + "?mode=ro", uri=True) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM conversations").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT count(*) FROM conversation_receipts").fetchone()[0], 5)
            self.assertEqual(db.execute("SELECT count(*) FROM operations").fetchone()[0], 0)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        audit = self.bridge.audit()
        self.assertTrue(audit["management_response_dropped"])
        self.assertTrue(audit["management_writes_match_ledger"])
        self.assertFalse(audit["management_writes_truncated"])
        self.assertEqual(audit["management_distinct_observed_keys"], 5)
        self.assertEqual(audit["operation_count"], 0)
        self.assertEqual(self.bridge._scope["conversation_id"], self.common["conversation_id"])
