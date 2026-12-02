"""IOS-10 real private HTTP -> owned Host/Core -> SQLite regression."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

from aetheria_m0.store import VERSION
from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.role_selection import CHARACTERS, CONVERSATIONS, SESSION
from clients.ios.core_bridge.context_reset import FIELDS

ENVELOPE = ("bridge_id", "core_generation", "character_id", "conversation_id")


class RoleHTTPBoundaryTests(unittest.TestCase):
    def test_old_bridges_and_unverified_targets_remain_closed(self):
        with tempfile.TemporaryDirectory(prefix="ios10-boundary-") as d:
            with self.assertRaises(BridgeError):
                CoreBridge(output_directory=Path(d), role_selection=True)
            with self.assertRaises(BridgeError):
                CoreBridge(output_directory=Path(d), multi_conversation=True, role_selection=1)
            old = CoreBridge(output_directory=Path(d), multi_conversation=True)
            for route in (CHARACTERS, CONVERSATIONS, SESSION):
                with self.assertRaises(BridgeError) as caught:
                    old._check_body(route, {})
                self.assertEqual(caught.exception.status, 404)
            bridge = CoreBridge(output_directory=Path(d), multi_conversation=True, role_selection=True)
            bridge._scope = {"owner_id": "owner", "character_id": "a", "conversation_id": "chat"}
            scope = {"bridge_id": bridge.bridge_id, "core_generation": "generation",
                     "character_id": "a", "conversation_id": "chat"}
            bridge._check_body(CHARACTERS, {**scope, "cursor": None})
            for patch in ({"character_id": "b"}, {"conversation_id": "other"}, {"bridge_id": "other"}):
                with self.assertRaises(BridgeError) as caught:
                    bridge._check_body(CHARACTERS, {**scope, **patch, "cursor": None})
                self.assertEqual(caught.exception.status, 403)
            with self.assertRaises(BridgeError) as caught:
                bridge._check_body(CHARACTERS, {**scope, "cursor": None, "owner_id": "owner"})
            self.assertEqual(caught.exception.status, 400)
            self.assertEqual(bridge._roles.grants, set())


class RoleSelectionIntegrationTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ios10-core-")
        self.addCleanup(directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(directory.name), multi_conversation=True,
                                 conversation_management=True, context_reset=True, role_selection=True)
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        session = self.ok("/ios04/session")
        self.a = {k: session[k] for k in ENVELOPE}
        self.owner = self.bridge._scope["owner_id"]
        role = self.bridge._rpc("character_create", profile={"display_name": self.bridge._display_name})
        self.b_role = role["character_id"]
        row = self.bridge._rpc("conversation_create", character_id=self.b_role)
        self.b = {**self.a, "character_id": self.b_role, "conversation_id": row["conversation_id"]}
        self.empty_role = self.bridge._rpc("character_create", profile={"display_name": "empty"})["character_id"]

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

    def reject(self, path, body, status, code):
        self.assertEqual(self.request(path, body), (status, {"error": {"code": code}}))

    def counts(self):
        with closing(sqlite3.connect((self.bridge._state / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            return {table: db.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in
                    ("characters", "conversations", "conversation_turns", "conversation_history",
                     "conversation_receipts", "identity_receipts")}

    def complete(self, scope, text):
        operation = uuid.uuid4().hex
        body = {**scope, "operation": operation}
        self.ok("/ios04/submit", {**body, "text": text})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if self.ok("/ios04/snapshot", body)["operation"]["turn_state"] == "completed":
                return operation
            time.sleep(0.03)
        self.fail("Real Core did not complete synthetic role fixture")

    def directory(self, anchor, role):
        return self.ok(CONVERSATIONS, {**anchor, "target_character_id": role["character_id"],
                       "expected_permission_version": role["permission_version"],
                       "expected_profile_version": role["profile_version"], "cursor": None})["conversations"]

    def command(self, anchor, role, conversation):
        return {**anchor, "target_character_id": role["character_id"],
                "expected_permission_version": role["permission_version"],
                "expected_profile_version": role["profile_version"], "target_conversation_id": conversation["conversation_id"],
                "expected_version": conversation["version"], "expected_metadata_revision": conversation["metadata_revision"]}

    def search(self, scope, query):
        return self.ok("/ios04/history-search", {**scope, "query": query, "speaker": "user", "cursor": None})["search"]

    def test_archive_restore_retires_preview_and_same_role_other_conversation_requires_its_own_grant(self):
        roles = self.ok(CHARACTERS, {**self.a, "cursor": None})["characters"]["items"]
        role = next(row for row in roles if row["character_id"] == self.b_role)
        target = self.directory(self.a, role)["items"][0]
        command = self.command(self.a, role, target)
        archived = self.bridge._rpc("character_archive", character_id=self.b_role,
                                    expected_version=role["profile_version"])
        self.reject(SESSION, command, 409, "archived")
        self.bridge._rpc("character_restore", character_id=self.b_role, expected_version=archived["version"])
        self.reject(SESSION, command, 409, "version_conflict")
        self.reject("/ios04/history-status", self.b, 403, "scope_mismatch")
        newer = self.ok(CHARACTERS, {**self.a, "cursor": None})["characters"]["items"]
        new_role = next(row for row in newer if row["character_id"] == self.b_role)
        self.assertGreater(new_role["permission_version"], role["permission_version"])
        self.ok(SESSION, self.command(self.a, new_role, target))
        second = self.bridge._rpc("conversation_create", character_id=self.b_role)["conversation_id"]
        self.directory(self.b, new_role)
        self.reject("/ios07/session", {k: v for k, v in dict(self.b, conversation_id=second).items()
                                       if k != "core_generation"}, 403, "scope_mismatch")
        self.reject("/ios04/history-status", dict(self.b, conversation_id=second), 403, "scope_mismatch")

    def test_generation_change_during_candidate_never_grants_the_target(self):
        roles = self.ok(CHARACTERS, {**self.a, "cursor": None})["characters"]["items"]
        role = next(row for row in roles if row["character_id"] == self.b_role)
        command = self.command(self.a, role, self.directory(self.a, role)["items"][0])
        initial = self.bridge._status()
        with patch.object(self.bridge, "_status", side_effect=[initial, {**initial, "generation": "new"}]):
            self.reject(SESSION, command, 409, "stale_core")
        self.reject("/ios04/history-status", self.b, 403, "scope_mismatch")
        self.assertFalse(any(r["route"] == SESSION for r in self.bridge._roles.observations))

    def test_actual_selection_and_cross_role_operation_history_management_reset(self):
        initial = self.counts()
        initial_scope = dict(self.bridge._scope)
        self.reject("/ios04/history-status", self.b, 403, "scope_mismatch")
        self.reject("/ios07/session", {k: self.b[k] for k in ENVELOPE if k != "core_generation"}, 403, "scope_mismatch")
        page = self.ok(CHARACTERS, {**self.a, "cursor": None})["characters"]
        roles = {row["character_id"]: row for row in page["items"]}
        self.assertEqual(set(roles), {self.a["character_id"], self.b_role, self.empty_role})
        self.assertEqual(roles[self.a["character_id"]]["display_name"], roles[self.b_role]["display_name"])
        self.assertEqual(self.directory(self.a, roles[self.empty_role])["items"], [])
        b_page = self.directory(self.a, roles[self.b_role])
        self.assertEqual([r["conversation_id"] for r in b_page["items"]], [self.b["conversation_id"]])
        self.reject("/ios04/history-status", self.b, 403, "scope_mismatch")
        command = self.command(self.a, roles[self.b_role], b_page["items"][0])
        self.reject(SESSION, {**command, "expected_permission_version": 99}, 409, "version_conflict")
        self.reject(SESSION, {**command, "target_conversation_id": self.a["conversation_id"]}, 404, "not_found")
        result = self.ok(SESSION, command)
        self.assertEqual(result["selection"]["character_id"], self.b_role)
        self.assertEqual(result["selection"]["conversation_id"], self.b["conversation_id"])
        self.assertEqual(self.bridge._scope, initial_scope)
        self.assertEqual(self.counts(), initial)
        bound = self.ok("/ios07/session", {k: self.b[k] for k in ENVELOPE if k != "core_generation"})
        self.assertEqual({k: bound[k] for k in ENVELOPE}, self.b)
        a_op = self.complete(self.a, "ios10 unique A marker")
        b_op = self.complete(self.b, "ios10 unique B marker")
        self.reject("/ios04/snapshot", {**self.b, "operation": a_op}, 404, "not_found")
        self.reject("/ios04/cancel", {**self.a, "operation": b_op}, 404, "not_found")
        a_before = self.ok("/ios04/history", {**self.a, "cursor": None})["history"]
        b_before = self.ok("/ios04/history", {**self.b, "cursor": None})["history"]
        self.assertEqual({r["operation"] for r in a_before["items"]}, {a_op})
        self.assertEqual({r["operation"] for r in b_before["items"]}, {b_op})
        a_target = self.search(self.a, "unique A marker")["items"][0]["target"]
        self.assertEqual(self.search(self.b, "unique A marker")["items"], [])
        self.ok("/ios04/history-locate", {**self.a, "target": a_target, "cursor": None})
        self.reject("/ios04/history-locate", {**self.b, "target": a_target, "cursor": None}, 409, "invalid_cursor")
        self.reject("/ios08/target", {**self.b, "target_id": self.a["conversation_id"]}, 404, "not_found")
        b_target = self.ok("/ios08/target", {**self.b, "target_id": self.b["conversation_id"]})
        self.ok("/ios08/rename", {**self.b, "target_id": self.b["conversation_id"],
                "request_key": uuid.uuid4().hex, "expected_permission_version": b_target["permission_version"],
                "expected_metadata_revision": b_target["target"]["metadata_revision"], "title": "B renamed"})
        preview = self.ok("/ios09/reset-preview", self.b)["preview"]
        command = {**self.b, **{k: preview[k] for k in FIELDS}, "request_key": uuid.uuid4().hex}
        receipt = self.ok("/ios09/reset", command)["receipt"]
        self.assertEqual(receipt["context_generation"], 2)
        self.reject("/ios09/reset", {**command, **self.a}, 409, "id_conflict")
        self.assertEqual(self.ok("/ios04/history", {**self.a, "cursor": None})["history"], a_before)
        report = self.bridge.audit()
        for key in ("role_grants_match_ledger", "all_operations_in_scope", "admitted_requests_match_ledger",
                    "successful_posts_match_ledger", "history_matches_operations", "history_reads_match_ledger",
                    "search_reads_match_ledger", "location_reads_match_ledger",
                    "management_writes_match_ledger", "context_reset_matches_ledger"):
            self.assertTrue(report[key], key)
        self.assertFalse(report["role_observations_truncated"])
        self.assertEqual(report["role_schema"], VERSION)
        for name in ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_use", "social_use"):
            self.assertEqual(report["role_" + name], 0)
        self.assertEqual(report["operation_count"], 2)
        self.assertEqual(set(report["submissions_per_operation"].values()), {1})
