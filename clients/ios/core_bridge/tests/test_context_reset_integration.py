"""IOS-09 real HTTP -> owned Host/Core -> SQLite integration, no skip on IPC failure."""
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import uuid
from contextlib import closing

from aetheria_m0.store import VERSION
from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.context_reset import PREVIEW, RESET, FIELDS, METHOD


class ContextResetHTTPBoundaryTests(unittest.TestCase):
    def test_old_management_bridge_does_not_gain_reset_and_fault_requires_opt_in(self):
        with tempfile.TemporaryDirectory(prefix="ios09-boundary-") as d:
            bridge = CoreBridge(output_directory=Path(d), multi_conversation=True, conversation_management=True)
            with self.assertRaises(BridgeError) as error:
                bridge._check_body(PREVIEW, {})
            self.assertEqual(error.exception.status, 404)
            with self.assertRaises(BridgeError):
                CoreBridge(output_directory=Path(d), multi_conversation=True, drop_reset_response=True)
            with self.assertRaises(BridgeError):
                CoreBridge(output_directory=Path(d), context_reset=True)

    def test_exact_scope_fields_and_invalid_cas_precede_core(self):
        with tempfile.TemporaryDirectory(prefix="ios09-scope-") as d:
            bridge = CoreBridge(output_directory=Path(d), multi_conversation=True, context_reset=True)
            bridge._scope = {"owner_id": "owner", "character_id": "role", "conversation_id": "chat-a"}
            common = {"bridge_id": bridge.bridge_id, "core_generation": "generation",
                      "character_id": "role", "conversation_id": "chat-a"}
            body = {**common, "request_key": "reset-key", "expected_permission_version": 1,
                    "expected_version": 1, "expected_context_generation": 1, "expected_user_seq": 0}
            bridge._check_body(RESET, body)
            bridge._check_body(PREVIEW, common)
            for patch in ({"owner_id": "owner"}, {"method": METHOD}, {"target_id": "chat-b"},
                          {"expected_user_seq": True}, {"character_id": "foreign"}, {"bridge_id": "foreign"}):
                with self.subTest(patch=patch), self.assertRaises(BridgeError):
                    bridge._check_body(RESET, {**body, **patch})
            self.assertEqual(bridge._context_reset.attempts, [])
            self.assertEqual(bridge._context_reset.previews, [])


class ContextResetIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ios09-core-")
        self.addCleanup(self.temp.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.temp.name), multi_conversation=True,
                                 context_reset=True, drop_reset_response=True)
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        session = self.checked("/ios04/session")
        self.a = {k: session[k] for k in ("bridge_id", "core_generation", "character_id", "conversation_id")}
        other = self.bridge._rpc("conversation_create", character_id=self.a["character_id"])
        self.b = {**self.a, "conversation_id": other["conversation_id"]}

    def request(self, path, body=None, headers=None):
        channel = http.client.HTTPConnection("127.0.0.1", int(self.config["base_url"].rsplit(":", 1)[1]), timeout=8)
        try:
            channel.request("GET" if body is None else "POST", path,
                            None if body is None else json.dumps(body).encode(),
                            {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json",
                             **(headers or {})})
            response = channel.getresponse()
            return response.status, json.loads(response.read())
        finally:
            channel.close()

    def checked(self, path, body=None):
        status, result = self.request(path, body)
        self.assertEqual(status, 200, result)
        return result

    def complete(self, scope, text):
        operation = uuid.uuid4().hex
        body = {**scope, "operation": operation}
        self.checked("/ios04/submit", {**body, "text": text})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            result = self.checked("/ios04/snapshot", body)
            if result["operation"]["turn_state"] == "completed":
                return operation
            time.sleep(0.03)
        self.fail("Real Core did not complete synthetic turn")

    def command(self, scope):
        preview = self.checked(PREVIEW, scope)["preview"]
        return {**scope, **{k: preview[k] for k in FIELDS}, "request_key": uuid.uuid4().hex}

    def core_scope(self, scope):
        return {**self.bridge._scope, "conversation_id": scope["conversation_id"]}

    def page(self, scope):
        return self.checked("/ios04/history", {**scope, "cursor": None})["history"]

    def test_real_reset_http_authority_precedes_core_dispatch(self):
        preview = self.checked(PREVIEW, self.a)["preview"]
        body = {**self.a, **{key: preview[key] for key in FIELDS}, "request_key": "never-dispatch"}
        for path, value in ((PREVIEW, self.a), (RESET, body)):
            for headers, status, code in (
                ({"Authorization": "Bearer wrong-token"}, 401, "unauthorized"),
                ({"Origin": "http://127.0.0.1"}, 403, "invalid_origin"),
                ({"Host": "localhost"}, 403, "invalid_origin"),
            ):
                self.assertEqual(self.request(path, value, headers), (status, {"error": {"code": code}}))
            for patch, status, code in (
                ({"owner_id": preview["owner_id"]}, 400, "invalid_request"),
                ({"character_id": "foreign-character"}, 403, "scope_mismatch"),
                ({"bridge_id": "foreign-bridge"}, 403, "scope_mismatch"),
                ({"core_generation": "retired-generation"}, 409, "stale_core"),
                ({"conversation_id": "missing-conversation"}, 404, "not_found"),
            ):
                self.assertEqual(self.request(path, {**value, **patch}), (status, {"error": {"code": code}}))
        other = self.checked(PREVIEW, self.b)["preview"]
        self.assertEqual(other["conversation_id"], self.b["conversation_id"])
        self.assertEqual(self.bridge.audit()["context_reset_receipts"], [])

    def test_real_preview_counts_and_withdraws_another_clients_pending_operation(self):
        old = uuid.uuid4().hex
        stale = self.command(self.a)
        self.checked("/ios04/submit", {**self.a, "operation": old, "text": "hold"})
        deadline = time.monotonic() + 8
        while True:
            snapshot = self.checked("/ios04/snapshot", {**self.a, "operation": old})
            if snapshot["prefix"] is not None:
                break
            self.assertLess(time.monotonic(), deadline, snapshot)
            time.sleep(.025)
        # An obsolete preview must not consume the one-shot post-commit fault.
        self.assertEqual(self.request(RESET, stale), (409, {"error": {"code": "version_conflict"}}))
        self.assertFalse(self.bridge.audit()["context_reset_response_dropped"])
        preview = self.checked(PREVIEW, self.a)["preview"]
        self.assertEqual(sum(preview["pending"].values()), 1)
        body = {**self.a, **{key: preview[key] for key in FIELDS}, "request_key": "withdraw-old-operation"}
        with self.assertRaises(http.client.RemoteDisconnected):
            response = self.request(RESET, body)
            self.fail(f"Expected a dropped post-commit reply, received {response!r}")
        pending = self.bridge.audit()
        self.assertTrue(pending["context_reset_response_dropped"])
        self.assertEqual(pending["context_reset_unreconciled_committed_keys"],
                         [[self.bridge._scope["owner_id"], body["request_key"]]])
        reply = self.checked(RESET, body)
        self.assertEqual(reply["receipt"]["context_boundary"], preview["expected_user_seq"])
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            reply = self.checked("/ios04/snapshot", {**self.a, "operation": old})
            if reply["operation"]["turn_state"] == "cancelled":
                self.assertIsNone(reply["prefix"])
                break
            time.sleep(0.04)
        else:
            self.fail("A20 did not retire the old operation")
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 1)
        self.assertEqual(audit["submissions_per_operation"], {old: 1})
        self.assertTrue(audit["context_reset_matches_ledger"])

    def test_real_stale_preview_lost_reset_and_new_context_preserve_history_and_b(self):
        old = self.complete(self.a, "ios09 old context marker")
        other = self.complete(self.b, "ios09 independent B")
        stale = self.command(self.a)
        second = self.complete(self.a, "ios09 later user watermark")
        self.assertEqual(self.request(RESET, stale), (409, {"error": {"code": "version_conflict"}}))
        before_a, before_b = self.page(self.a), self.page(self.b)
        command = self.command(self.a)
        self.assertEqual(command["expected_context_generation"], 1)
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request(RESET, command)
        pending = self.bridge.audit()
        self.assertFalse(pending["context_reset_matches_ledger"])
        self.assertEqual(pending["context_reset_unreconciled_committed_keys"],
                         [[self.bridge._scope["owner_id"], command["request_key"]]])
        recovered = self.checked(RESET, command)
        self.assertEqual(recovered["receipt"]["context_generation"], 2)
        self.assertEqual(recovered["receipt"]["context_boundary"], command["expected_user_seq"])
        self.assertEqual(self.page(self.a), before_a)
        self.assertEqual(self.page(self.b), before_b)
        self.assertEqual(self.bridge._rpc("conversation_context_window", **self.core_scope(self.a))["items"], [])
        self.assertEqual(self.request(RESET, {**command, "expected_user_seq": command["expected_user_seq"] + 1}),
                         (409, {"error": {"code": "id_conflict"}}))

        new = self.complete(self.a, "ios09 new context marker")
        self.assertEqual({r["operation"] for r in self.bridge._rpc("conversation_context_window", **self.core_scope(self.a))["items"]}, {new})
        self.assertEqual({r["operation"] for r in self.page(self.a)["items"]}, {old, second, new})
        self.assertEqual(self.page(self.b), before_b)

        # A later independent Core reset must not be overwritten by replay.
        external = self.bridge._rpc("conversation_reset_preview", **self.core_scope(self.a))
        self.bridge._rpc(METHOD, **self.core_scope(self.a), **{k: external[k] for k in FIELDS}, request_key="ios09-external")
        later = self.checked(RESET, command)
        self.assertEqual(later["receipt"], recovered["receipt"])
        self.assertEqual(later["current"]["context_generation"], 3)
        self.assertEqual(later["current"]["context_boundary"], external["expected_user_seq"])
        with closing(sqlite3.connect((self.bridge._state / "core.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(dict(db.execute("SELECT operation,context_generation FROM conversation_turns")),
                             {old: 1, second: 1, other: 1, new: 2})
            self.assertEqual(db.execute("SELECT count(*) FROM conversation_receipts WHERE method=?", (METHOD,)).fetchone()[0], 2)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
        report = self.bridge.audit()
        self.assertTrue(report["context_reset_matches_ledger"])
        self.assertTrue(report["context_reset_response_dropped"])
        self.assertFalse(report["context_reset_replies_truncated"] or report["context_reset_previews_truncated"])
        self.assertEqual(len(report["context_reset_receipts"]), 1)
        self.assertEqual(report["context_reset_unreconciled_committed_keys"], [])
        self.assertEqual(report["context_reset_schema"], VERSION)
        for key in ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_uses", "social_uses"):
            self.assertEqual(report["context_reset_" + key], 0)
        self.assertEqual(report["operation_count"], 4)
        self.assertEqual(set(report["submissions_per_operation"].values()), {1})
