"""HTTP boundary units with explicit FakeCore, plus real SQLite audit units.

Neither unit group proves Host integration. The separate integration suite
starts the real private-socket Host/Core.
"""

from copy import deepcopy
import hashlib
import http.client
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest

from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.bridge import ADMISSION_LIMIT, REQUEST_LIMIT, RESPONSE_LIMIT, ROOT
from clients.ios.core_bridge.__main__ import connection_record
from aetheria_m0.identity import Scope
from aetheria_m0.store import Store


FIXTURES = ROOT / "clients/ios/Packages/AetheriaPreview/Tests/AetheriaPreviewTests/Fixtures/core-preview.json"


class FakeCore:
    """Only HTTP routing and normalization are under test in this suite."""

    def __init__(self, scope):
        self.scope = scope
        self.generation = "2" * 32
        self.calls = []
        self.rows = {}
        self.inputs = {}
        self.fail = False
        self.rotate_on_get = False

    def call(self, method, **fields):
        self.calls.append((method, deepcopy(fields)))
        if self.fail:
            raise BridgeError("core_unavailable")
        if method == "status":
            return {"host_pid": 2147483647, "core_pid": 2147483646, "adapter": "mock",
                    "runtime": "ready", "generation": self.generation}
        op = fields["operation"]
        if method == "submit":
            if op in self.inputs and self.inputs[op] != fields["text"]:
                raise BridgeError("id_conflict", 409)
            self.inputs[op] = fields["text"]
            self.rows.setdefault(op, {"id": op, "turn_id": "7" * 32, "turn_state": "running",
                                      "response": None, "effect_state": None, **self.scope})
        if op not in self.rows:
            raise BridgeError("not_found", 404)
        if method == "cancel":
            self.rows[op]["turn_state"] = "cancelled"
            return {"accepted": True}
        if method == "stream_prefix":
            return {"operation": op, "turn_id": self.rows[op]["turn_id"],
                    "generation": self.generation, "attempt": "a", "prefix": {"text": "mock", "cursor": 4}}
        if self.rotate_on_get:
            self.generation = "9" * 32
        return deepcopy(self.rows[op])


class HTTPContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ios04-http-unit-")
        self.addCleanup(self.temp.cleanup)
        self.fixture = json.loads(FIXTURES.read_text())
        self.bridge = CoreBridge(output_directory=Path(self.temp.name))
        self.bridge.bridge_id = self.fixture["session"]["bridge_id"]
        self.bridge._scope = {k: self.fixture["session"][k]
                              for k in ("owner_id", "character_id", "conversation_id")}
        self.bridge._started = time.monotonic()
        self.bridge._proc = SimpleNamespace(pid=2147483647, poll=lambda: None)
        self.fake = FakeCore(self.bridge._scope)
        self.bridge._rpc = self.fake.call
        self.bridge.resume_http()
        self.addCleanup(self.bridge.pause_http)
        self.config = self.bridge.launch_configuration()
        self.port = int(self.config["base_url"].rsplit(":", 1)[1])

    def request(self, path="/ios04/session", *, method="GET", body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        fields = {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json"}
        fields.update(headers or {})
        try:
            connection.request(method, path, data, fields)
            response = connection.getresponse()
            result = response.read()
            return response.status, dict(response.getheaders()), json.loads(result)
        finally:
            connection.close()

    def post(self, path, body):
        return self.request(path, method="POST", body=body)

    def test_http_unit_shared_fixture_shapes_and_private_configuration(self):
        status, headers, value = self.request()
        self.assertEqual(status, 200)
        self.assertEqual(value, self.fixture["session"])
        self.assertEqual(set(self.config), {"base_url", "token", "bridge_id"})
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["X-Content-Type-Options"], "nosniff")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        status, _, value = self.post("/ios04/submit", self.fixture["submit_body"])
        self.assertEqual(status, 200)
        self.assertEqual(value, self.fixture["running"])
        status, _, value = self.post("/ios04/cancel", self.fixture["snapshot_body"])
        self.assertEqual(status, 200)
        self.assertEqual(value, self.fixture["cancelled"])

    def test_http_unit_authentication_host_and_browser_origins_before_rpc(self):
        for header, status in [({"Authorization": "Bearer wrong"}, 401),
                               ({"Authorization": "Bearer \xe9"}, 401),
                               ({"Host": "localhost:" + str(self.port)}, 403),
                               ({"Origin": "null"}, 403),
                               ({"Referer": self.config["base_url"]}, 403),
                               ({"Sec-Fetch-Site": "same-origin"}, 403)]:
            self.assertEqual(self.request(headers=header)[0], status)
        self.assertEqual(self.fake.calls, [])

    def test_http_unit_exact_routes_and_methods_cannot_forward_core_rpc(self):
        for route in ("/", "/ios04/session?x=1", "/ios04/../session", "/ios04/%73ession", "/stop", "/owner"):
            self.assertEqual(self.request(route)[0], 404)
        self.assertEqual(self.request("/ios04/submit")[0], 404)
        for method in ("PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"):
            self.assertEqual(self.request(method=method)[0], 405)
        self.assertEqual(self.post("/ios04/submit", {**self.fixture["submit_body"], "method": "stop"})[0], 400)
        self.assertFalse(any(call[0] in ("submit", "stop") for call in self.fake.calls))

    def test_http_unit_duplicate_keys_invalid_types_and_extra_fields(self):
        invalid = [b'{"operation":"one","operation":"two"}', b'[]', b'null', b'{"n":NaN}', b'\xff']
        for payload in invalid:
            self.assertEqual(self.post("/ios04/submit", payload)[0], 400)
        for patch in ({"operation": 1}, {"core_generation": None}, {"text": True}, {"text": ""},
                      {"text": " "}, {"text": "x" * 4001}, {"text": "\ud800"}, {"operation": "x/y"}):
            self.assertEqual(self.post("/ios04/submit", {**self.fixture["submit_body"], **patch})[0], 400)
        self.assertEqual(self.fake.inputs, {})

    def test_http_unit_request_size_and_content_type(self):
        status, _, body = self.request("/ios04/submit", method="POST", body=b"x" * (REQUEST_LIMIT + 1))
        self.assertEqual((status, body["error"]["code"]), (413, "request_too_large"))
        self.assertEqual(self.request("/ios04/submit", method="POST", body=b"{}",
                                     headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.request("/ios04/submit", method="POST", body=b"{}",
                                     headers={"Transfer-Encoding": "chunked"})[0], 400)
        self.assertEqual(self.fake.calls, [])

    def test_http_unit_scope_and_generation_checked_before_submission(self):
        for field in ("bridge_id", "character_id", "conversation_id"):
            status, _, value = self.post("/ios04/submit", {**self.fixture["submit_body"], field: "foreign"})
            self.assertEqual((status, value["error"]["code"]), (403, "scope_mismatch"))
        status, _, value = self.post("/ios04/submit", {**self.fixture["submit_body"], "core_generation": "old"})
        self.assertEqual((status, value), (409, self.fixture["error"]))
        self.assertEqual(self.fake.inputs, {})

    def test_http_unit_prefix_and_terminal_authority_stay_distinct(self):
        self.post("/ios04/submit", self.fixture["submit_body"])
        op = self.fixture["submit_body"]["operation"]
        status, _, value = self.post("/ios04/snapshot", self.fixture["snapshot_body"])
        self.assertEqual(value["prefix"], {"text": "mock", "cursor": 4})
        self.assertIsNone(value["operation"]["response"])
        self.fake.rows[op].update(turn_state="completed", response="mock reply")
        status, _, value = self.post("/ios04/snapshot", self.fixture["snapshot_body"])
        self.assertEqual((status, value), (200, self.fixture["completed"]))
        self.assertEqual(len([c for c in self.fake.calls if c[0] == "submit"]), 1)

    def test_http_unit_drop_fault_runs_only_after_admission_and_only_once(self):
        self.bridge._drop_submit_response = True
        with self.assertRaises(http.client.RemoteDisconnected):
            self.post("/ios04/submit", self.fixture["submit_body"])
        status, _, value = self.post("/ios04/snapshot", self.fixture["snapshot_body"])
        self.assertEqual(status, 200)
        self.assertEqual(value["operation"]["id"], self.fixture["submit_body"]["operation"])
        self.assertEqual(len([c for c in self.fake.calls if c[0] == "submit"]), 1)
        self.assertEqual(self.post("/ios04/submit", {**self.fixture["submit_body"], "operation": "second"})[0], 200)
        self.assertEqual(sum(r["response_dropped"] for r in self.bridge._requests), 1)

    def test_http_unit_new_generation_during_query_cannot_return_old_result(self):
        self.post("/ios04/submit", self.fixture["submit_body"])
        self.fake.rotate_on_get = True
        status, _, value = self.post("/ios04/snapshot", self.fixture["snapshot_body"])
        self.assertEqual((status, value), (409, self.fixture["error"]))

    def test_http_unit_core_failure_cannot_fall_back_to_mock_success(self):
        self.fake.fail = True
        status, _, value = self.request()
        self.assertEqual((status, value), (503, {"error": {"code": "core_unavailable"}}))
        self.assertNotIn("operation", value)

    def test_http_unit_oversize_core_response_is_not_sent(self):
        self.post("/ios04/submit", self.fixture["submit_body"])
        self.fake.rows[self.fixture["submit_body"]["operation"]].update(
            turn_state="completed", response="x" * RESPONSE_LIMIT)
        status, _, value = self.post("/ios04/snapshot", self.fixture["snapshot_body"])
        self.assertEqual((status, value), (502, {"error": {"code": "response_too_large"}}))

    def test_http_unit_admission_budget_preserves_evidence_and_rejects_before_core(self):
        prior = [{"operation": f"prior-{index}", "text_sha256": "synthetic"}
                 for index in range(ADMISSION_LIMIT - 1)]
        self.bridge._admissions = list(prior)
        self.assertEqual(self.post("/ios04/submit", self.fixture["submit_body"])[0], 200)
        self.assertEqual(len(self.bridge._admissions), ADMISSION_LIMIT)
        calls_before = deepcopy(self.fake.calls)
        status, _, body = self.post("/ios04/submit", {**self.fixture["submit_body"], "operation": "over-budget"})
        self.assertEqual((status, body), (429, {"error": {"code": "admission_limit"}}))
        self.assertEqual(self.fake.calls, calls_before)
        self.assertNotIn("over-budget", self.fake.rows)
        self.assertEqual(len(self.bridge._admissions), ADMISSION_LIMIT)
        self.assertEqual(self.bridge._admissions[:-1], prior)


class SQLiteAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ios04-audit-unit-")
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.state = root / "state"
        self.state.mkdir(mode=0o700)
        self.store = Store(self.state / "core.sqlite")
        self.addCleanup(self.store.close)
        profile = self.store.identity.create({"display_name": "IOS-04 Audit"})
        conversation = self.store.conversations.create(profile["character_id"])
        self.scope = Scope(*(conversation[k] for k in Scope._fields))
        self.bridge = CoreBridge(output_directory=root / "evidence")
        self.bridge._state = self.state
        self.bridge._scope = dict(self.scope._asdict())
        self.store.submit("audit-1", "synthetic audit input", scope=self.scope)
        self.store.record_context("synthetic-session", {}, scope=self.scope)
        self.store.claim("synthetic-session")
        self.store.bound("audit-1", "native-message")
        self.store.turn("audit-1", 1)
        self.store.settle("audit-1", "completed", [{"messageId": "native-reply", "text": "mock reply"}])
        self.bridge._admissions = [{"operation": "audit-1", "text_sha256":
                                    hashlib.sha256(b"synthetic audit input").hexdigest()}]
        self.bridge._record("/ios04/submit", 200, {"operation": "audit-1", "text": "synthetic audit input"}, admitted=True)

    def test_sqlite_audit_matches_actual_persisted_identity_and_history(self):
        audit = self.bridge.audit()
        self.assertFalse(audit["host_started"])
        self.assertEqual(audit["operation_count"], 1)
        self.assertTrue(audit["all_operations_in_scope"] and audit["operation_ids_unique"]
                        and audit["admitted_requests_match_ledger"] and audit["successful_posts_match_ledger"]
                        and audit["history_matches_operations"])
        self.assertEqual(audit["operations"][0]["turn_id"], self.store.get("audit-1")["turn_id"])
        self.assertEqual(audit["messages_per_operation"], {"audit-1": {"user": 1, "assistant": 1}})
        serialized = json.dumps(audit)
        for hidden in ("synthetic audit input", "mock reply", self.bridge._token, str(self.state)):
            self.assertNotIn(hidden, serialized)

    def test_sqlite_audit_detects_request_and_persisted_history_mismatches(self):
        self.bridge._admissions[0]["text_sha256"] = "wrong"
        with self.store.db:
            self.store.db.execute("UPDATE conversation_history SET content='wrong' WHERE kind='user'")
        audit = self.bridge.audit()
        self.assertFalse(audit["admitted_requests_match_ledger"])
        self.assertFalse(audit["history_matches_operations"])

    def test_sqlite_audit_detects_an_operation_outside_fixed_scope(self):
        profile = self.store.identity.create({"display_name": "Another synthetic scope"})
        conv = self.store.conversations.create(profile["character_id"])
        scope = Scope(*(conv[k] for k in Scope._fields))
        self.store.submit("foreign", "other synthetic input", scope=scope)
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 2)
        self.assertFalse(audit["all_operations_in_scope"])

    def test_sqlite_audit_includes_and_rejects_an_unscoped_operation(self):
        self.store.submit("legacy-unscoped", "synthetic legacy input")
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 2)
        legacy = next(row for row in audit["operations"] if row["id"] == "legacy-unscoped")
        self.assertIsNone(legacy["owner_id"])
        self.assertIsNone(legacy["character_id"])
        self.assertIsNone(legacy["conversation_id"])
        self.assertFalse(audit["all_operations_in_scope"])

    def test_sqlite_audit_rejects_history_without_a_ledger_operation(self):
        # Deliberately model a corrupt ledger with FK enforcement disabled;
        # an auditor must not silently discard the orphan during a join.
        self.store.db.execute("PRAGMA foreign_keys=OFF")
        try:
            with self.store.db:
                self.store.db.execute("""
                    INSERT INTO conversation_history(operation,entry_key,kind,source,content)
                    VALUES ('orphan-operation','orphan-entry','user','core','synthetic orphan')
                """)
        finally:
            self.store.db.execute("PRAGMA foreign_keys=ON")
        audit = self.bridge.audit()
        self.assertEqual(audit["operation_count"], 1)
        self.assertTrue(any(row["operation"] == "orphan-operation" for row in audit["history"]))
        self.assertFalse(audit["history_operations_in_ledger"])
        self.assertFalse(audit["history_matches_operations"])


class ConnectionFileOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ios04-file-unit-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / "connection.json"

    def test_connection_file_removes_own_regular_file(self):
        with connection_record(self.path, {"value": "synthetic"}):
            self.assertEqual(json.loads(self.path.read_text()), {"value": "synthetic"})
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.path.exists())

    def test_connection_file_keeps_replacement_after_original_is_moved(self):
        with connection_record(self.path, {"value": "owned"}):
            self.path.rename(self.root / "moved-original.json")
            self.path.write_text("replacement")
        self.assertEqual(self.path.read_text(), "replacement")

    def test_connection_file_keeps_replacement_after_original_is_unlinked(self):
        with connection_record(self.path, {"value": "owned"}):
            self.path.unlink()
            self.path.write_text("replacement after unlink")
        self.assertEqual(self.path.read_text(), "replacement after unlink")

    def test_connection_file_keeps_replacement_symlink_and_target(self):
        target = self.root / "target.json"
        target.write_text("other file")
        with connection_record(self.path, {"value": "owned"}):
            self.path.unlink()
            self.path.symlink_to(target)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_text(), "other file")

    def test_connection_file_existing_path_survives_exclusive_open_failure(self):
        self.path.write_text("existing")
        with self.assertRaises(FileExistsError):
            with connection_record(self.path, {}):
                pass
        self.assertEqual(self.path.read_text(), "existing")

    def test_connection_file_does_not_recreate_an_already_removed_record(self):
        with connection_record(self.path, {}):
            self.path.unlink()
        self.assertFalse(self.path.exists())


class FailedAuditCleanupTests(unittest.TestCase):
    def test_failed_sqlite_audit_still_removes_private_state_and_records_failure(self):
        with tempfile.TemporaryDirectory(prefix="ios04-cleanup-unit-") as root:
            output = Path(root) / "evidence"
            output.mkdir()
            bridge = CoreBridge(output_directory=output)
            bridge._temporary = tempfile.TemporaryDirectory(prefix="private-", dir=root)
            bridge._state = Path(bridge._temporary.name)
            (bridge._state / "core.sqlite").touch()  # Actual SQLite file with no schema.
            bridge._stderr = (output / "host.log").open("wb")
            with self.assertRaisesRegex(BridgeError, "^audit_failed$"):
                bridge.close()
            self.assertFalse(bridge._state.exists())
            self.assertTrue(bridge._stderr.closed)
            report = bridge.audit()
            self.assertEqual(report["audit_error"], "audit_failed")
            self.assertIsNone(report["operation_count"])
            self.assertFalse(report["history_matches_operations"])
            self.assertTrue(report["cleanup"]["private_state_removed"])
            self.assertEqual(json.loads((output / "audit.json").read_text()), report)
            self.assertNotIn(str(bridge._state), json.dumps(report))
            bridge.close()  # Idempotent cleanup preserves the failed receipt.
            self.assertEqual(bridge.audit(), report)


if __name__ == "__main__":
    unittest.main()
