"""IOS-05 HTTP units with an explicit fake authority, not Host evidence."""

from copy import deepcopy
import hashlib
import http.client
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.bridge import REQUEST_LIMIT, RESPONSE_LIMIT, HISTORY_ROUTES
from aetheria_m0.identity import Rejected, Scope
from aetheria_m0.store import Store
from aetheria_m0.wire import RequestRejected


class FakeHistoryCore:
    """Only routing, boundaries and response normalization are under test."""

    def __init__(self, scope):
        self.scope = scope
        self.generation = "2" * 32
        self.calls = []
        self.rotate = False
        self.error = None
        self.history = {**scope, "version": 1, "lifecycle": 1, "permission": 1, "as_of": 3,
                        "items": [{"seq": 1, "operation": "synthetic-operation", "turn_id": "7" * 32,
                                   "source_event_id": "8" * 32, "message_id": "9" * 32,
                                   "kind": "user", "state": None, "content": "synthetic history text",
                                   "content_omitted": 0}], "older": None, "newer": None}
        self.status = {**scope, "history_window": 1, "version": 1, "history_seq": 3,
                       "current": None, "context_mode": "test-only-not-public"}

    def call(self, method, **fields):
        self.calls.append((method, deepcopy(fields)))
        if method == "status":
            return {"host_pid": 2147483647, "core_pid": 2147483646, "adapter": "mock",
                    "runtime": "ready", "generation": self.generation}
        if self.error is not None:
            raise self.error
        if self.rotate:
            self.generation = "f" * 32
        if method == "conversation_history_window":
            return deepcopy(self.history)
        if method == "conversation_status":
            return deepcopy(self.status)
        raise AssertionError("History route reached a different Core operation")


class HistoryHTTPTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios05-history-http-")
        self.addCleanup(self.directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.directory.name))
        self.bridge._scope = {"owner_id": "owner", "character_id": "character", "conversation_id": "conversation"}
        self.bridge._started = time.monotonic()
        self.bridge._proc = SimpleNamespace(pid=2147483647, poll=lambda: None)
        self.fake = FakeHistoryCore(self.bridge._scope)
        self.bridge._rpc = self.fake.call
        self.bridge.resume_http()
        self.addCleanup(self.bridge.pause_http)
        self.config = self.bridge.launch_configuration()
        self.port = int(self.config["base_url"].rsplit(":", 1)[1])
        self.common = {"bridge_id": self.bridge.bridge_id, "core_generation": self.fake.generation,
                       "character_id": "character", "conversation_id": "conversation"}

    def request(self, path, body=None, *, method="POST", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        fields = {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json"}
        fields.update(headers or {})
        try:
            connection.request(method, path, data, fields)
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), json.loads(response.read())
        finally:
            connection.close()

    def cursor(self, **changes):
        return {**self.bridge._scope, "version": 1, "lifecycle": 1, "permission": 1,
                "direction": "older", "anchor": 2, "as_of": 3, "signature": "a" * 64, **changes}

    def test_history_and_status_are_exact_read_only_projections(self):
        cursor = self.cursor()
        status, headers, result = self.request("/ios04/history", {**self.common, "cursor": cursor})
        self.assertEqual(status, 200)
        self.assertEqual(result, {**self.bridge._envelope(self.fake.generation), "history": self.fake.history})
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn(("conversation_history_window", {**self.bridge._scope, "cursor": cursor}), self.fake.calls)
        status, _, result = self.request("/ios04/history-status", self.common)
        self.assertEqual(status, 200)
        self.assertEqual(result, {**self.bridge._envelope(self.fake.generation),
                                  "history_status": {"history_seq": 3, "lifecycle": 1}})
        self.assertIn(("conversation_status", self.bridge._scope), self.fake.calls)
        self.assertEqual(self.bridge._admissions, [])
        self.assertEqual({method for method, _ in self.fake.calls},
                         {"status", "conversation_status", "conversation_history_window"})

    def test_history_routes_require_exact_fields_and_do_not_accept_operation_or_owner(self):
        for route in HISTORY_ROUTES:
            correct = {**self.common, **({"cursor": None} if route.endswith("/history") else {})}
            for field, value in (("owner_id", "other"), ("operation", "unwanted"), ("text", "unwanted"),
                                 ("method", "stop"), ("limit", 1000)):
                self.assertEqual(self.request(route, {**correct, field: value})[0], 400)
            for field in correct:
                self.assertEqual(self.request(route, {k: v for k, v in correct.items() if k != field})[0], 400)
        self.assertEqual(self.request("/ios04/history-status", {**self.common, "cursor": None})[0], 400)
        self.assertEqual(self.fake.calls, [])

    def test_history_http_authentication_host_method_and_origin_are_checked_before_rpc(self):
        body = {**self.common, "cursor": None}
        for headers, expected in (({"Authorization": "Bearer wrong"}, 401),
                                  ({"Host": "localhost:" + str(self.port)}, 403),
                                  ({"Origin": "null"}, 403), ({"Referer": self.config["base_url"]}, 403)):
            self.assertEqual(self.request("/ios04/history", body, headers=headers)[0], expected)
        for route in HISTORY_ROUTES:
            self.assertEqual(self.request(route, method="GET")[0], 404)
            self.assertEqual(self.request(route, self.common, method="DELETE")[0], 405)
            self.assertEqual(self.request(route + "?cursor=x", body)[0], 404)
        self.assertEqual(self.fake.calls, [])

    def test_history_request_limits_duplicate_fields_and_content_type(self):
        self.assertEqual(self.request("/ios04/history", b"x" * (REQUEST_LIMIT + 1))[0], 413)
        self.assertEqual(self.request("/ios04/history", b"{}", headers={"Content-Type": "text/plain"})[0], 415)
        for body in (b'{"cursor":null,"cursor":{}}', b'[]', b'{"n":NaN}', b'\xff'):
            self.assertEqual(self.request("/ios04/history", body)[0], 400)
        self.assertEqual(self.fake.calls, [])

    def test_history_cursor_shape_scope_and_integers_are_bounded_before_rpc(self):
        cursors = [True, [], "cursor", {}, self.cursor(owner_id="other"), self.cursor(character_id="other"),
                   self.cursor(conversation_id="other"), self.cursor(version=True), self.cursor(version=2),
                   self.cursor(lifecycle=0), self.cursor(permission=False), self.cursor(anchor=0),
                   self.cursor(anchor=4), self.cursor(as_of=2 ** 63), self.cursor(signature="x" * 65),
                   self.cursor(signature="\u00e9" * 64), self.cursor(direction="sideways")]
        for cursor in cursors:
            with self.subTest(cursor=cursor):
                status, _, result = self.request("/ios04/history", {**self.common, "cursor": cursor})
                self.assertEqual((status, result), (409, {"error": {"code": "invalid_cursor"}}))
        self.assertEqual(self.fake.calls, [])

    def test_history_scope_and_generation_precede_the_authoritative_read(self):
        for key in ("bridge_id", "character_id", "conversation_id"):
            self.assertEqual(self.request("/ios04/history", {**self.common, "cursor": None, key: "other"})[0], 403)
        for route in HISTORY_ROUTES:
            body = {**self.common, "core_generation": "old"}
            if route.endswith("/history"):
                body["cursor"] = None
            status, _, result = self.request(route, body)
            self.assertEqual((status, result), (409, {"error": {"code": "stale_core"}}))
        self.assertTrue(all(method == "status" for method, _ in self.fake.calls))
        self.assertEqual(self.bridge._history_reads, [])

    def test_generation_change_during_history_cannot_deliver_or_audit_old_page(self):
        self.fake.rotate = True
        status, _, result = self.request("/ios04/history", {**self.common, "cursor": None})
        self.assertEqual((status, result), (409, {"error": {"code": "stale_core"}}))
        self.assertEqual(self.bridge._history_reads, [])

    def test_history_core_errors_remain_errors_and_invalid_cursor_mapping_is_stable(self):
        self.fake.error = BridgeError("invalid_cursor", 409)
        status, _, result = self.request("/ios04/history", {**self.common, "cursor": self.cursor()})
        self.assertEqual((status, result), (409, {"error": {"code": "invalid_cursor"}}))
        self.fake.error = BridgeError("core_unavailable")
        self.assertEqual(self.request("/ios04/history-status", self.common)[0], 503)
        self.assertEqual(self.bridge._history_reads, [])
        async def rejected(*args, **kwargs):
            raise RequestRejected("invalid_cursor")
        with patch("clients.ios.core_bridge.bridge.core_request", rejected):
            with self.assertRaises(BridgeError) as raised:
                CoreBridge._rpc(self.bridge, "conversation_history_window", **self.bridge._scope, cursor=self.cursor())
        self.assertEqual((str(raised.exception), raised.exception.status), ("invalid_cursor", 409))

    def test_history_response_identity_shape_and_size_are_checked(self):
        original = deepcopy(self.fake.history)
        for change, code in (({"owner_id": "other"}, "core_identity_mismatch"),
                             ({"as_of": True}, "invalid_core_history"),
                             ({"items": original["items"] * 21}, "invalid_core_history"),
                             ({"older": self.cursor(anchor=2)}, "invalid_core_history")):
            self.fake.history = {**deepcopy(original), **change}
            status, _, result = self.request("/ios04/history", {**self.common, "cursor": None})
            self.assertEqual((status, result), (502, {"error": {"code": code}}))
        self.fake.history = deepcopy(original)
        self.fake.history["items"][0]["content"] = "x" * RESPONSE_LIMIT
        status, _, result = self.request("/ios04/history", {**self.common, "cursor": None})
        self.assertEqual((status, result), (502, {"error": {"code": "response_too_large"}}))
        self.assertEqual(self.bridge._history_reads, [])

    def test_history_status_requires_supported_window_scope_and_exact_integer_types(self):
        original = dict(self.fake.status)
        for changes in ({"history_window": 0}, {"history_window": True}, {"history_seq": True},
                        {"history_seq": -1}, {"history_seq": 2 ** 63}, {"version": 0}):
            self.fake.status = {**original, **changes}
            self.assertEqual(self.request("/ios04/history-status", self.common)[0], 502)
        self.fake.status = {**original, "conversation_id": "other"}
        status, _, result = self.request("/ios04/history-status", self.common)
        self.assertEqual((status, result), (502, {"error": {"code": "core_identity_mismatch"}}))
        self.assertEqual(self.bridge._history_reads, [])

    def test_history_read_audit_preserves_ids_and_hashes_without_content_or_cursor(self):
        self.assertEqual(self.request("/ios04/history", {**self.common, "cursor": self.cursor()})[0], 200)
        self.assertEqual(self.request("/ios04/history-status", self.common)[0], 200)
        page, status = self.bridge._history_reads
        item = page["items"][0]
        self.assertEqual(item["content_sha256"], hashlib.sha256(b"synthetic history text").hexdigest())
        self.assertEqual(item["seq"], 1)
        for field in ("operation", "turn_id", "source_event_id", "message_id", "kind", "state", "content_omitted"):
            self.assertEqual(item[field], self.fake.history["items"][0][field])
        self.assertEqual(status["history_seq"], 3)
        serialized = json.dumps(self.bridge.audit())
        for private in ("synthetic history text", "signature", self.cursor()["signature"], self.config["token"]):
            self.assertNotIn(private, serialized)
        self.assertTrue(self.bridge.audit()["successful_posts_match_ledger"])
        # Fake HTTP rows have no real SQLite counterpart and must not count as evidence.
        self.assertFalse(self.bridge.audit()["history_reads_match_ledger"])


class SQLiteHistoryAuditTests(unittest.TestCase):
    """Real SQLite window/audit units; these do not claim process integration."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios05-history-audit-")
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.state = root / "state"
        self.state.mkdir(mode=0o700)
        self.store = Store(self.state / "core.sqlite")
        self.addCleanup(self.store.close)
        character = self.store.identity.create({"display_name": "IOS-05 SQLite unit"})
        conversation = self.store.conversations.create(character["character_id"])
        self.scope = Scope(*(conversation[k] for k in Scope._fields))
        self.bridge = CoreBridge(output_directory=root / "evidence")
        self.bridge._state = self.state
        self.bridge._scope = dict(self.scope._asdict())
        self.bridge._started = time.monotonic()
        self.bridge._generations.add("unit-generation")
        self.bridge._status = lambda: {"generation": "unit-generation"}
        self.bridge._rpc = self.rpc
        self.common = {"bridge_id": self.bridge.bridge_id, "core_generation": "unit-generation",
                       "character_id": self.scope.character_id, "conversation_id": self.scope.conversation_id}

    def rpc(self, method, **fields):
        self.assertEqual({k: fields[k] for k in Scope._fields}, self.bridge._scope)
        try:
            if method == "conversation_history_window":
                return self.store.conversations.history_window(self.scope, fields["cursor"])
            if method == "conversation_status":
                return {**self.store.conversations.status(self.scope), "history_window": 1}
        except Rejected as error:
            raise BridgeError(str(error), 409) from None
        self.fail("Unexpected SQLite unit read")

    def complete(self, count=9, reply="sqlite unit reply"):
        for index in range(count):
            operation = f"history-unit-{index}"
            text = f"SQLite synthetic input {index}"
            self.store.submit(operation, text, scope=self.scope)
            session = f"sqlite-unit-session-{index}"
            self.store.record_context(session, {}, scope=self.scope)
            self.store.claim(session)
            self.store.bound(operation, f"input-{index}")
            self.store.turn(operation, index + 1)
            self.store.settle(operation, "completed", [{"messageId": f"output-{index}", "text": reply}])
            self.bridge._admissions.append({"operation": operation, "text_sha256": hashlib.sha256(text.encode()).hexdigest()})
            self.bridge._record("/ios04/submit", 200, {"operation": operation, "text": text}, admitted=True)

    def page(self, cursor=None):
        result, dropped = self.bridge._handle("/ios04/history", {**self.common, "cursor": cursor})
        self.assertFalse(dropped)
        return result["history"]

    def test_sqlite_pages_and_read_audit_join_exact_source_message_and_turn(self):
        self.complete()
        latest = self.page()
        older = self.page(latest["older"])
        self.bridge._handle("/ios04/history-status", self.common)
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 9)
        self.assertGreater(len(audit["history"]), 20)
        self.assertEqual([row["seq"] for row in older["items"] + latest["items"]],
                         [row["seq"] for row in audit["history"]])
        self.assertTrue(audit["successful_posts_match_ledger"] and audit["history_reads_match_ledger"]
                        and audit["history_matches_operations"])
        self.assertFalse(audit["history_reads_truncated"])
        durable = {row["seq"]: row for row in audit["history"]}
        for read in audit["history_reads"]:
            for row in read.get("items", []):
                for field in ("operation", "turn_id", "source_event_id", "message_id", "kind", "state", "content_sha256"):
                    self.assertEqual(row[field], durable[row["seq"]][field])
        serialized = json.dumps(audit)
        for private in ("sqlite unit reply", "SQLite synthetic input", "signature", self.bridge._token):
            self.assertNotIn(private, serialized)

    def test_sqlite_audit_rejects_different_history_identity_or_digest(self):
        self.complete(1)
        self.page()
        original = deepcopy(self.bridge._history_reads[0]["items"][0])
        for field, value in (("seq", 999), ("operation", "other"), ("turn_id", "other"),
                             ("source_event_id", "other"), ("message_id", "other"),
                             ("kind", "terminal"), ("state", "failed"), ("content_sha256", "wrong")):
            self.bridge._history_reads[0]["items"][0] = {**original, field: value}
            self.assertFalse(self.bridge.audit()["history_reads_match_ledger"], field)
        self.bridge._history_reads[0]["items"][0] = original
        self.assertTrue(self.bridge.audit()["history_reads_match_ledger"])

    def test_sqlite_oversize_content_preserves_omission_and_identity_without_claiming_a_hash(self):
        self.complete(1, reply="界" * 50_000)
        page = self.page()
        assistant = next(row for row in page["items"] if row["kind"] == "assistant")
        self.assertEqual(assistant["content_omitted"], 1)
        self.assertIsNone(assistant["content"])
        audit = self.bridge.audit()
        observed = next(row for row in audit["history_reads"][0]["items"] if row["kind"] == "assistant")
        persisted = next(row for row in audit["history"] if row["kind"] == "assistant")
        self.assertIsNone(observed["content_sha256"])
        self.assertEqual(persisted["content_sha256"], hashlib.sha256(("界" * 50_000).encode()).hexdigest())
        self.assertEqual(observed["message_id"], persisted["message_id"])
        self.assertTrue(audit["history_reads_match_ledger"])

    def test_sqlite_history_read_truncation_is_exposed_separately_from_operation_posts(self):
        self.complete(1)
        self.page()
        self.bridge._request_counts["/ios04/history:200"] += 4096
        audit = self.bridge.audit()
        self.assertTrue(audit["history_reads_truncated"])
        self.assertTrue(audit["requests_truncated"])
        self.assertTrue(audit["successful_posts_match_ledger"])


if __name__ == "__main__":
    unittest.main()
