"""IOS-07 HTTP boundary units and separately identified real SQLite units.

The fake HTTP authority only tests routing/validation. The separate integration
suite launches the real Host/Core and does not skip private socket failures.
"""

from copy import deepcopy
import hashlib
import http.client
import json
from pathlib import Path
import re
import tempfile
import time
from types import SimpleNamespace
import unittest

from aetheria_m0 import history_search
from aetheria_m0.identity import Rejected, Scope
from aetheria_m0.store import Store
from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.bridge import CONVERSATION_ITEM_FIELDS, CONVERSATION_ROUTES, REQUEST_LIMIT


class FakeConversationCore:
    def __init__(self, scope):
        self.scope = dict(scope)
        self.generation = "2" * 32
        self.calls = []
        self.capability = 1
        self.parent = {"owner_id": scope["owner_id"], "character_id": scope["character_id"],
                       "display_name": "IOS-07 synthetic", "state": "active", "permission_version": 1}
        self.targets = {f"chat{index:02d}": {**scope, "conversation_id": f"chat{index:02d}",
                        "number": index + 1, "state": "active", "version": 1, "created_at": 1000 + index,
                        "title": "same title", "metadata_revision": 1, "character_state": "active"}
                        for index in range(18)}
        self.rows = {}
        self.mutate_page = lambda page: page
        self.rotate_generation = False
        self.rotate_permission = False

    def call(self, method, **fields):
        self.calls.append((method, deepcopy(fields)))
        if method == "status":
            return {"host_pid": 2147483647, "core_pid": 2147483646, "adapter": "mock",
                    "runtime": "ready", "generation": self.generation}
        if method == "owner":
            return {"owner_id": self.scope["owner_id"], "conversation_manager": self.capability}
        if method == "character_get":
            return deepcopy(self.parent)
        if method == "conversation_manage_list":
            if fields != {"owner_id": self.scope["owner_id"], "character_id": self.scope["character_id"],
                          "filter_state": "active", "cursor": fields["cursor"], "start_at": None}:
                raise AssertionError("Directory escaped the fixed character or added a write")
            cursor = fields["cursor"]
            after = cursor["after"] if cursor else ""
            items = [{k: v for k, v in row.items() if k in CONVERSATION_ITEM_FIELDS}
                     for identifier, row in sorted(self.targets.items())
                     if identifier > after and row["state"] == "active"]
            page = {"parent": {k: self.parent[k] for k in ("display_name", "state", "permission_version")},
                    "items": items[:16], "next_cursor": None}
            if len(items) > 16:
                page["next_cursor"] = {"owner_id": self.scope["owner_id"], "character_id": self.scope["character_id"],
                                       "permission_version": self.parent["permission_version"],
                                       "filter_state": "active", "after": items[15]["conversation_id"]}
            if self.rotate_generation:
                self.generation = "f" * 32
            return self.mutate_page(deepcopy(page))
        target = self.targets.get(fields.get("conversation_id"))
        if target is None:
            raise BridgeError("not_found", 404)
        if method == "conversation_manage_get":
            if self.rotate_permission:
                self.rotate_permission = False
                self.parent["permission_version"] += 1
            return deepcopy(target)
        operation = fields["operation"]
        if method == "submit":
            self.rows.setdefault(operation, {**self.scope, "conversation_id": fields["conversation_id"],
                                            "id": operation, "turn_id": "turn-" + operation,
                                            "turn_state": "completed", "response": "mock reply", "effect_state": None})
        row = self.rows.get(operation)
        if row is None or row["conversation_id"] != fields["conversation_id"]:
            raise BridgeError("not_found", 404)
        if method == "cancel":
            raise AssertionError("Completed fake operation should not be cancelled")
        return deepcopy(row)


class ConversationHTTPTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios07-http-")
        self.addCleanup(self.directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(self.directory.name), multi_conversation=True)
        self.bridge._scope = {"owner_id": "owner", "character_id": "character", "conversation_id": "chat00"}
        self.bridge._started = time.monotonic()
        self.bridge._proc = SimpleNamespace(pid=2147483647, poll=lambda: None)
        self.fake = FakeConversationCore(self.bridge._scope)
        self.bridge._rpc = self.fake.call
        self.bridge._display_name = self.fake.parent["display_name"]
        self.bridge.resume_http()
        self.addCleanup(self.bridge.pause_http)
        self.config = self.bridge.launch_configuration()
        self.port = int(self.config["base_url"].rsplit(":", 1)[1])
        self.common = {"bridge_id": self.bridge.bridge_id, "core_generation": self.fake.generation,
                       "character_id": "character", "conversation_id": "chat00"}

    def request(self, path, body=None, *, method="POST", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        payload = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        fields = {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json"}
        fields.update(headers or {})
        try:
            connection.request(method, path, payload, fields)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def select(self, conversation="chat17"):
        return {"bridge_id": self.bridge.bridge_id, "character_id": "character", "conversation_id": conversation}

    def catalog(self, cursor=None, **changes):
        return {**self.common, "cursor": cursor, **changes}

    def test_directory_pages_and_explicit_session_never_mutate_default_scope(self):
        original = dict(self.bridge._scope)
        status, first = self.request("/ios07/conversations", self.catalog())
        self.assertEqual(status, 200)
        self.assertEqual(len(first["conversations"]["items"]), 16)
        status, second = self.request("/ios07/conversations", self.catalog(first["conversations"]["next_cursor"]))
        self.assertEqual(status, 200)
        self.assertEqual([r["conversation_id"] for r in second["conversations"]["items"]], ["chat16", "chat17"])
        self.assertIsNone(second["conversations"]["next_cursor"])
        status, selected = self.request("/ios07/session", self.select())
        self.assertEqual((status, selected["conversation_id"]), (200, "chat17"))
        self.assertEqual(set(selected), {"protocol", "bridge_id", "core_generation", *original, "display_name"})
        self.assertEqual(self.request("/ios04/session", method="GET")[1]["conversation_id"], "chat00")
        self.assertEqual(self.bridge._scope, original)
        self.assertFalse(self.bridge._admissions)
        self.assertEqual(len(self.bridge._conversation_reads), 2)
        self.assertEqual([row["route"] for row in self.bridge._selection_reads], ["/ios07/session", "/ios04/session"])

    def test_routes_have_exact_fields_and_cannot_choose_owner_filter_or_limits(self):
        for route, body in (("/ios07/session", self.select()), ("/ios07/conversations", self.catalog())):
            for field in body:
                self.assertEqual(self.request(route, {k: v for k, v in body.items() if k != field})[0], 400)
            for key, value in (("owner_id", "foreign"), ("filter_state", "archived"), ("limit", 1000),
                               ("operation", "anything"), ("start_at", "chat00"), ("method", "stop")):
                self.assertEqual(self.request(route, {**body, key: value})[0], 400)
        self.assertEqual(self.request("/ios07/session", {**self.select(), "core_generation": "old"})[0], 400)
        self.assertEqual(self.fake.calls, [])

    def test_old_single_conversation_fixture_does_not_gain_new_routes_or_scope(self):
        self.bridge._multi_conversation = False
        for route, body in (("/ios07/session", self.select()), ("/ios07/conversations", self.catalog())):
            self.assertEqual(self.request(route, body), (404, {"error": {"code": "not_found"}}))
        for route, extra in (("/ios04/submit", {"operation": "new", "text": "text"}),
                              ("/ios04/snapshot", {"operation": "new"}),
                              ("/ios04/history", {"cursor": None}),
                              ("/ios04/history-search", {"query": "test", "speaker": "all", "cursor": None})):
            self.assertEqual(self.request(route, {**self.common, "conversation_id": "chat17", **extra}),
                             (403, {"error": {"code": "scope_mismatch"}}))
        self.assertEqual(self.fake.calls, [])

    def test_auth_origin_methods_encoding_and_size_precede_any_core_call(self):
        for route, body in (("/ios07/session", self.select()), ("/ios07/conversations", self.catalog())):
            for headers, status in (({"Authorization": "Bearer wrong"}, 401), ({"Origin": "null"}, 403),
                                     ({"Host": "localhost:" + str(self.port)}, 403)):
                self.assertEqual(self.request(route, body, headers=headers)[0], status)
            self.assertEqual(self.request(route, method="GET")[0], 404)
            self.assertEqual(self.request(route, body, method="DELETE")[0], 405)
            self.assertEqual(self.request(route + "?x=1", body)[0], 404)
            for payload in (b'[]', b'null', b'{"cursor":null,"cursor":{}}', b'{"x":NaN}', b'\xff'):
                self.assertEqual(self.request(route, payload)[0], 400)
            self.assertEqual(self.request(route, b"x" * (REQUEST_LIMIT + 1))[0], 413)
            self.assertEqual(self.request(route, body, headers={"Content-Type": "text/plain"})[0], 415)
        self.assertEqual(self.fake.calls, [])

    def test_foreign_character_and_cursor_owner_are_rejected_before_rpc(self):
        cursor = {"owner_id": "owner", "character_id": "character", "permission_version": 1,
                  "filter_state": "active", "after": "chat15"}
        for changed in ({"owner_id": "foreign"}, {"character_id": "foreign"}, {"permission_version": True},
                         {"permission_version": 0}, {"filter_state": "archived"}, {"after": ""},
                         {"after": "x" * 65}, {"after": 5}, {"extra": "value"}):
            self.assertEqual(self.request("/ios07/conversations", self.catalog({**cursor, **changed})),
                             (409, {"error": {"code": "invalid_cursor"}}))
        for route, body in (("/ios07/session", self.select()), ("/ios07/conversations", self.catalog())):
            for field in ("bridge_id", "character_id"):
                self.assertEqual(self.request(route, {**body, field: "foreign"})[0], 403)
        self.assertEqual(self.fake.calls, [])

    def test_stale_generation_and_changed_permission_reject_without_success_receipts(self):
        self.assertEqual(self.request("/ios07/conversations", self.catalog(core_generation="old")),
                         (409, {"error": {"code": "stale_core"}}))
        self.assertEqual({method for method, _ in self.fake.calls}, {"status"})
        self.fake.rotate_permission = True
        self.assertEqual(self.request("/ios07/session", self.select()),
                         (409, {"error": {"code": "invalid_cursor"}}))
        self.fake.rotate_generation = True
        self.assertEqual(self.request("/ios07/conversations", self.catalog()),
                         (409, {"error": {"code": "stale_core"}}))
        self.assertEqual(self.bridge._selection_reads, [])
        self.assertEqual(self.bridge._conversation_reads, [])

    def test_capability_boolean_missing_and_archived_targets_cannot_bind(self):
        for capability in (None, False, True, 0, "1"):
            self.fake.capability = capability
            self.assertEqual(self.request("/ios07/session", self.select()),
                             (409, {"error": {"code": "unsupported_conversation_manager"}}))
        self.fake.capability = 1
        self.fake.targets["chat17"]["state"] = "archived"
        self.assertEqual(self.request("/ios07/session", self.select()), (409, {"error": {"code": "archived"}}))
        self.assertEqual(self.request("/ios07/session", self.select("foreign")), (404, {"error": {"code": "not_found"}}))
        self.fake.parent["state"] = "archived"
        self.assertEqual(self.request("/ios07/conversations", self.catalog()), (409, {"error": {"code": "archived"}}))
        self.assertEqual(self.bridge._selection_reads, [])

    def test_directory_core_shape_order_and_cursor_are_rejected(self):
        def changed_item(**changes):
            return lambda page: {**page, "items": [{**page["items"][0], **changes}, *page["items"][1:]]}
        mutations = [lambda page: {**page, "items": page["items"] * 2},
                     lambda page: {**page, "items": list(reversed(page["items"]))},
                     lambda page: {**page, "parent": {**page["parent"], "permission_version": True}},
                     lambda page: {**page, "next_cursor": {**page["next_cursor"], "after": "wrong"}},
                     changed_item(number=True), changed_item(number=2), changed_item(version=0),
                     changed_item(state="archived"), changed_item(title=" "), changed_item(title="bad\nline"),
                     changed_item(title="界" * 81), changed_item(title="\ud800")]
        for mutate in mutations:
            self.fake.mutate_page = mutate
            self.assertEqual(self.request("/ios07/conversations", self.catalog()),
                             (502, {"error": {"code": "invalid_core_conversation"}}))
        self.assertEqual(self.bridge._conversation_reads, [])

    def test_target_identity_and_metadata_types_are_checked_before_selection_receipt(self):
        original = deepcopy(self.fake.targets["chat17"])
        for changes, code in (({"owner_id": "foreign"}, "core_identity_mismatch"),
                               ({"character_id": "foreign"}, "core_identity_mismatch"),
                               ({"conversation_id": "chat00"}, "core_identity_mismatch"),
                               ({"version": True}, "invalid_core_conversation"),
                               ({"metadata_revision": 0}, "invalid_core_conversation"),
                               ({"number": -1}, "invalid_core_conversation"),
                               ({"character_state": "unknown"}, "invalid_core_conversation")):
            self.fake.targets["chat17"] = {**original, **changes}
            self.assertEqual(self.request("/ios07/session", self.select()), (502, {"error": {"code": code}}))
        self.fake.targets["chat17"] = original
        self.fake.parent["owner_id"] = "foreign"
        self.assertEqual(self.request("/ios07/session", self.select()),
                         (502, {"error": {"code": "core_identity_mismatch"}}))
        self.assertEqual(self.bridge._selection_reads, [])

    def test_second_scope_operation_and_armed_drop_keep_original_identity(self):
        before = dict(self.bridge._scope)
        body = {**self.common, "conversation_id": "chat17", "operation": "b-operation", "text": "B private text"}
        self.bridge.arm_drop_submit_response()
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request("/ios04/submit", body)
        self.assertEqual(self.request("/ios04/snapshot", {**self.common, "operation": "b-operation"}),
                         (404, {"error": {"code": "not_found"}}))
        status, recovered = self.request("/ios04/snapshot", {k: v for k, v in body.items() if k != "text"})
        self.assertEqual((status, recovered["conversation_id"], recovered["operation"]["id"]),
                         (200, "chat17", "b-operation"))
        self.assertEqual(len(self.bridge._admissions), 1)
        self.assertEqual(self.bridge._admissions[0]["conversation_id"], "chat17")
        self.assertEqual(self.bridge._scope, before)
        with self.assertRaisesRegex(BridgeError, "drop_already_used"):
            self.bridge.arm_drop_submit_response()
        self.assertNotIn("B private text", json.dumps(self.bridge.audit()))


class ConversationSQLiteAuditTests(unittest.TestCase):
    """Actual Core domain/SQLite units, explicitly without a Host process."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="ios07-sqlite-")
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)
        self.state = root / "state"
        self.state.mkdir()
        self.store = Store(self.state / "core.sqlite")
        self.addCleanup(self.store.close)
        character = self.store.identity.create({"display_name": "IOS-07 SQLite character"})
        self.a = self.store.conversations.create(character["character_id"])
        self.b = self.store.conversations.create(character["character_id"])
        self.bridge = CoreBridge(output_directory=root / "evidence", multi_conversation=True)
        self.bridge._state = self.state
        self.bridge._scope = {k: self.a[k] for k in Scope._fields}
        self.bridge._display_name = character["display_name"]
        self.bridge._started = time.monotonic()
        self.bridge._generations.add("sqlite-generation")
        self.bridge._status = lambda: {"generation": "sqlite-generation"}
        self.bridge._rpc = self.rpc

    def common(self, target):
        return {"bridge_id": self.bridge.bridge_id, "core_generation": "sqlite-generation",
                "character_id": target["character_id"], "conversation_id": target["conversation_id"]}

    def rpc(self, method, **fields):
        try:
            if method == "owner":
                return {**self.store.identity.owner(), "conversation_manager": 1, "history_search": 1}
            if method == "character_get":
                return self.store.identity.get(fields["character_id"])
            if method == "conversation_manage_list":
                return self.store.conversations.manage_list(fields["character_id"], fields["filter_state"],
                                                             fields["cursor"], fields["start_at"],
                                                             lambda v: isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", v))
            scope = Scope(self.store.identity.owner_id, fields["character_id"], fields["conversation_id"])
            if method == "conversation_manage_get":
                return self.store.conversations.get(scope)
            if method == "conversation_history_window":
                return self.store.conversations.history_window(scope, fields["cursor"])
            if method == "conversation_status":
                return {**self.store.conversations.status(scope), "history_window": 1}
            if method == "conversation_search":
                return history_search.search(self.store.conversations, fields, lambda v: isinstance(v, str))
            if method == "conversation_locate":
                return history_search.locate(self.store.conversations, scope, fields)
            if method == "get":
                row = self.store.get(fields["operation"])
                if row is None or any(row[k] != v for k, v in scope._asdict().items()):
                    raise Rejected("not_found")
                return row
            self.fail("Unexpected SQLite unit write")
        except Rejected as error:
            raise BridgeError(str(error), 409) from None

    def complete(self, target, operation, text):
        scope = Scope(*(target[k] for k in Scope._fields))
        self.store.submit(operation, text, scope=scope)
        session = "session-" + operation
        self.store.record_context(session, {}, scope=scope)
        self.store.claim(session)
        self.store.bound(operation, "input-" + operation)
        self.store.turn(operation, 1)
        self.store.settle(operation, "completed", [{"messageId": "output-" + operation, "text": "reply " + text}])
        self.bridge._admissions.append({**scope._asdict(), "operation": operation,
                                         "text_sha256": hashlib.sha256(text.encode()).hexdigest()})
        self.bridge._record("/ios04/submit", 200, {**self.common(target), "operation": operation, "text": text}, admitted=True)

    def read(self, path, body):
        result, dropped = self.bridge._handle(path, body)
        self.assertFalse(dropped)
        return result

    def test_sqlite_two_scope_directory_history_search_and_location_audits_join(self):
        self.complete(self.a, "operation-a", "needle A")
        self.complete(self.b, "operation-b", "needle B")
        self.read("/ios04/session", None)
        for target, operation in ((self.a, "operation-a"), (self.b, "operation-b")):
            common = self.common(target)
            selected = self.read("/ios07/session", {k: v for k, v in common.items() if k != "core_generation"})
            self.assertEqual(selected["conversation_id"], target["conversation_id"])
            page = self.read("/ios07/conversations", {**common, "cursor": None})["conversations"]
            self.assertEqual(len(page["items"]), 2)
            history = self.read("/ios04/history", {**common, "cursor": None})["history"]
            self.assertEqual({row["operation"] for row in history["items"]}, {operation})
            self.read("/ios04/history-status", common)
            found = self.read("/ios04/history-search", {**common, "query": "needle", "speaker": "user", "cursor": None})["search"]
            self.assertEqual([row["operation"] for row in found["items"]], [operation])
            self.read("/ios04/history-locate", {**common, "target": found["items"][0]["target"], "cursor": None})
            self.read("/ios04/snapshot", {**common, "operation": operation})
        audit = self.bridge.audit()
        for key in ("all_operations_in_scope", "admitted_requests_match_ledger", "successful_posts_match_ledger",
                    "history_reads_match_ledger", "search_reads_match_ledger", "location_reads_match_ledger",
                    "conversation_reads_match_ledger", "selection_reads_match_ledger", "history_matches_operations"):
            self.assertTrue(audit[key], key)
        self.assertEqual(audit["operation_count"], 2)
        self.assertEqual(len(audit["history"]), 6)
        self.assertEqual(len(audit["conversations"]), 2)
        for private in ("needle A", "needle B", "SQLite character", "signature", self.bridge._token):
            self.assertNotIn(private, json.dumps(audit))

    def test_sqlite_directory_paging_and_permission_are_real_domain_results(self):
        for _ in range(16):
            self.store.conversations.create(self.a["character_id"])
        archived = self.store.conversations.create(self.a["character_id"])
        self.store.conversations.set_state(Scope(*(archived[k] for k in Scope._fields)), "archived", self.store.withdraw_queued)
        foreign = self.store.identity.create({"display_name": "same name outside selected character"})
        self.store.conversations.create(foreign["character_id"])
        common = self.common(self.a)
        first = self.read("/ios07/conversations", {**common, "cursor": None})["conversations"]
        second = self.read("/ios07/conversations", {**common, "cursor": first["next_cursor"]})["conversations"]
        self.assertEqual((len(first["items"]), len(second["items"]), second["next_cursor"]), (16, 2, None))
        expected = [row[0] for row in self.store.db.execute("SELECT id FROM conversations WHERE character_id=? AND state='active' ORDER BY id",
                                                           (self.a["character_id"],))]
        self.assertEqual([row["conversation_id"] for row in first["items"] + second["items"]], expected)
        self.assertTrue(self.bridge.audit()["conversation_reads_match_ledger"])
        original_cursor = deepcopy(self.bridge._conversation_reads[0]["next_cursor"])
        self.bridge._conversation_reads[0]["next_cursor"]["after"] = "wrong"
        self.assertFalse(self.bridge.audit()["conversation_reads_match_ledger"])
        self.bridge._conversation_reads[0]["next_cursor"] = original_cursor
        parent = self.store.identity.get(self.a["character_id"])
        changed = self.store.identity.set_state(self.a["character_id"], "archived", parent["version"], self.store.withdraw_queued)
        self.store.identity.set_state(self.a["character_id"], "active", changed["version"], self.store.withdraw_queued)
        with self.assertRaisesRegex(BridgeError, "invalid_cursor"):
            self.read("/ios07/conversations", {**common, "cursor": first["next_cursor"]})
        self.assertGreater(self.read("/ios07/conversations", {**common, "cursor": None})["conversations"]["parent"]["permission_version"],
                           first["parent"]["permission_version"])

    def test_sqlite_audit_rejects_scope_and_metadata_tampering(self):
        self.complete(self.a, "operation-a", "needle A")
        self.complete(self.b, "operation-b", "needle B")
        common = self.common(self.a)
        self.read("/ios07/session", {k: v for k, v in common.items() if k != "core_generation"})
        self.read("/ios07/conversations", {**common, "cursor": None})
        self.read("/ios04/history", {**common, "cursor": None})
        self.assertTrue(self.bridge.audit()["history_reads_match_ledger"])
        self.bridge._history_reads[0]["conversation_id"] = self.b["conversation_id"]
        self.assertFalse(self.bridge.audit()["history_reads_match_ledger"])
        item = self.bridge._conversation_reads[0]["items"][0]
        item["metadata_revision"] += 1
        self.assertFalse(self.bridge.audit()["conversation_reads_match_ledger"])
        self.bridge._selection_reads[0]["conversation_id"] = "foreign"
        self.assertFalse(self.bridge.audit()["selection_reads_match_ledger"])
        self.bridge._admissions[0]["conversation_id"] = self.b["conversation_id"]
        self.assertFalse(self.bridge.audit()["admitted_requests_match_ledger"])


if __name__ == "__main__":
    unittest.main()
