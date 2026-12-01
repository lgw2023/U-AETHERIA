"""IOS-06 HTTP boundaries and actual SQLite units, not process evidence."""

from copy import deepcopy
import hashlib
import http.client
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest

from aetheria_m0.core import Core
from aetheria_m0.conversation import Conversations
from aetheria_m0.identity import Rejected, Scope
from aetheria_m0.store import Store
from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.bridge import PAGE_LIMIT, SEARCH_ROUTES
from clients.ios.core_bridge.tests.test_history_http import FakeHistoryCore


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


class FakeSearchCore(FakeHistoryCore):
    def __init__(self, scope):
        super().__init__(scope)
        self.capability = 1
        history = self.history["items"][0]
        self.target = {**scope, "protocol": "locate-v1", "permission": 1, "lifecycle": 1,
                       **{key: history[key] for key in ("seq", "message_id", "operation", "turn_id")},
                       "query": "synthetic", "as_of": 3, "signature": "a" * 64}
        self.search = {"items": [{**{key: history[key] for key in ("seq", "message_id", "operation", "turn_id", "kind")},
                                   "conversation_id": scope["conversation_id"], "occurred_at": None,
                                   "title": None, "number": 1, "state": "active", "lifecycle": 1,
                                   "target": self.target, "summary": history["content"]}],
                       "as_of": 3, "scanned": 1, "scanned_bytes": 22, "next_cursor": None}
        self.location = {"page": self.history, "state": "active", "character_state": "active"}

    def call(self, method, **fields):
        if method == "status":
            return super().call(method, **fields)
        self.calls.append((method, deepcopy(fields)))
        if self.error is not None:
            raise self.error
        if self.rotate:
            self.generation = "f" * 32
        if method == "owner":
            return {"owner_id": self.scope["owner_id"], "history_search": self.capability}
        if method == "conversation_search":
            return deepcopy(self.search)
        if method == "conversation_locate":
            return deepcopy(self.location)
        raise AssertionError("Search reached a different Core command")


class SearchHTTPTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ios06-http-")
        self.addCleanup(directory.cleanup)
        self.bridge = CoreBridge(output_directory=Path(directory.name))
        self.bridge._scope = {"owner_id": "owner", "character_id": "character", "conversation_id": "conversation"}
        self.bridge._started = time.monotonic()
        self.bridge._proc = SimpleNamespace(pid=2147483647, poll=lambda: None)
        self.fake = FakeSearchCore(self.bridge._scope)
        self.bridge._rpc = self.fake.call
        self.bridge.resume_http()
        self.addCleanup(self.bridge.pause_http)
        self.configuration = self.bridge.launch_configuration()
        self.port = int(self.configuration["base_url"].rsplit(":", 1)[1])
        self.common = {"bridge_id": self.bridge.bridge_id, "core_generation": self.fake.generation,
                       "character_id": "character", "conversation_id": "conversation"}

    def request(self, route, body=None, *, method="POST", headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        fields = {"Authorization": "Bearer " + self.configuration["token"], "Content-Type": "application/json"}
        fields.update(headers or {})
        data = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        try:
            connection.request(method, route, data, fields)
            reply = connection.getresponse()
            return reply.status, dict(reply.getheaders()), json.loads(reply.read())
        finally:
            connection.close()

    def search_body(self, **changes):
        return {**self.common, "query": "synthetic", "speaker": "all", "cursor": None, **changes}

    def locate_body(self, **changes):
        return {**self.common, "target": deepcopy(self.fake.target), "cursor": None, **changes}

    def search_cursor(self, **changes):
        return {**self.bridge._scope, "protocol": "literal-v1", "permission": 1, "lifecycle": 1,
                "speaker": "all", "query_hash": digest("synthetic"), "order": "seq_desc",
                "as_of": 3, "upper": 2, "offset": 0, "signature": "b" * 64, **changes}

    def test_routes_preserve_signed_objects_and_only_call_read_commands(self):
        cursor = self.search_cursor()
        status, headers, reply = self.request("/ios04/history-search", self.search_body(query="　synthetic\t", cursor=cursor))
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(reply, {**self.bridge._envelope(self.fake.generation), "query": "synthetic", "speaker": "all",
                                 "search": self.fake.search})
        self.assertIn(("conversation_search", {**self.bridge._scope, "query": "synthetic", "speaker": "all", "cursor": cursor}), self.fake.calls)
        status, _, reply = self.request("/ios04/history-locate", self.locate_body())
        self.assertEqual(status, 200)
        self.assertEqual(reply["location"], self.fake.location)
        self.assertIn(("conversation_locate", {**self.bridge._scope, "target": self.fake.target, "cursor": None}), self.fake.calls)
        self.assertEqual(self.bridge._admissions, [])
        self.assertEqual({name for name, _ in self.fake.calls}, {"status", "owner", "conversation_search", "conversation_locate"})

    def test_empty_batch_can_continue_at_same_sequence_with_larger_byte_offset(self):
        cursor = self.search_cursor()
        self.fake.search.update(items=[], scanned=1, scanned_bytes=262144,
                                next_cursor=self.search_cursor(offset=262136))
        status, _, reply = self.request("/ios04/history-search", self.search_body(cursor=cursor))
        self.assertEqual(status, 200)
        self.assertEqual(reply["search"]["items"], [])
        self.assertEqual(reply["search"]["next_cursor"]["upper"], cursor["upper"])
        self.fake.search["next_cursor"] = cursor
        self.assertEqual(self.request("/ios04/history-search", self.search_body(cursor=cursor))[0], 502)

    def test_exact_fields_and_fixed_scope_reject_before_core(self):
        for route, body in (("/ios04/history-search", self.search_body()), ("/ios04/history-locate", self.locate_body())):
            for key, value in (("owner_id", "other"), ("operation", "unwanted"), ("text", "unwanted"), ("limit", 999)):
                self.assertEqual(self.request(route, {**body, key: value})[0], 400)
            for key in body:
                self.assertEqual(self.request(route, {k: v for k, v in body.items() if k != key})[0], 400)
            for key in ("bridge_id", "character_id", "conversation_id"):
                self.assertEqual(self.request(route, {**body, key: "other"})[0], 403)
        self.assertEqual(self.fake.calls, [])

    def test_auth_origin_host_and_unlisted_methods_do_not_reach_core(self):
        for route in SEARCH_ROUTES:
            for headers, status in (({"Authorization": "Bearer wrong"}, 401), ({"Origin": "null"}, 403),
                                    ({"Referer": self.configuration["base_url"]}, 403), ({"Host": "localhost"}, 403)):
                self.assertEqual(self.request(route, self.search_body(), headers=headers)[0], status)
            self.assertEqual(self.request(route, method="GET")[0], 404)
            self.assertEqual(self.request(route, {}, method="DELETE")[0], 405)
            self.assertEqual(self.request(route + "?query=synthetic", self.search_body())[0], 404)
        self.assertEqual(self.fake.calls, [])

    def test_query_bounds_match_core_code_points_and_reject_surrogates(self):
        for query in (None, [], "", "　 \t\n", "🌱" * 129, "\ud800"):
            self.assertEqual(self.request("/ios04/history-search", self.search_body(query=query))[0], 400)
        for speaker in (None, "tool", [], True):
            self.assertEqual(self.request("/ios04/history-search", self.search_body(speaker=speaker))[0], 400)
        self.assertEqual(self.fake.calls, [])
        self.fake.search.update(items=[], next_cursor=None, as_of=0, scanned=0, scanned_bytes=0)
        query = "🌱" * 128
        status, _, result = self.request("/ios04/history-search", self.search_body(query="\x1c" + query + "　"))
        self.assertEqual(status, 200)
        self.assertEqual(result["query"], query)

    def test_cursor_and_target_shape_scope_binding_and_integer_types_are_strict(self):
        for changes in ({"as_of": True}, {"offset": -1}, {"offset": 2**63}, {"upper": 4}, {"lifecycle": 0},
                        {"query_hash": digest("other")}, {"speaker": "user"}, {"order": "seq_asc"},
                        {"conversation_id": "other"}, {"signature": "bad"}, {"extra": 1}):
            self.assertEqual(self.request("/ios04/history-search", self.search_body(cursor=self.search_cursor(**changes)))[0], 409)
        for changes in ({"seq": True}, {"seq": 4}, {"as_of": -1}, {"permission": 0}, {"query": " synthetic "},
                        {"conversation_id": "other"}, {"turn_id": ""}, {"signature": "bad"}, {"extra": 1}):
            self.assertEqual(self.request("/ios04/history-locate", self.locate_body(target={**self.fake.target, **changes}))[0], 409)
        self.assertEqual(self.fake.calls, [])

    def test_missing_or_boolean_capability_is_an_explicit_unsupported_error(self):
        for capability in (None, 0, True, "1"):
            self.fake.capability = capability
            status, _, body = self.request("/ios04/history-search", self.search_body())
            self.assertEqual((status, body), (409, {"error": {"code": "unsupported_history_search"}}))
        self.assertNotIn("conversation_search", [name for name, _ in self.fake.calls])

    def test_generation_is_checked_before_and_after_search_and_locate(self):
        for route, body in (("/ios04/history-search", self.search_body()), ("/ios04/history-locate", self.locate_body())):
            self.fake.generation = self.common["core_generation"]
            self.fake.rotate = False
            self.assertEqual(self.request(route, {**body, "core_generation": "retired"})[0], 409)
            self.fake.rotate = True
            status, _, result = self.request(route, body)
            self.assertEqual((status, result), (409, {"error": {"code": "stale_core"}}))
        self.assertEqual(self.bridge._search_reads, [])
        self.assertEqual(self.bridge._location_reads, [])

    def test_invalid_core_search_shape_order_and_identity_never_produce_a_receipt(self):
        original = deepcopy(self.fake.search)
        bad_pages = [{**original, **change} for change in ({"as_of": True}, {"as_of": 0}, {"scanned": 129},
                                                        {"scanned_bytes": 0}, {"scanned_bytes": 262145},
                                                        {"items": [original["items"][0]] * 21}, {"extra": 1})]
        for changes in ({"seq": 4}, {"kind": "tool_result"}, {"conversation_id": "other"},
                        {"occurred_at": True}, {"lifecycle": 2}, {"title": "x" * 81},
                        {"summary": "unrelated text"}, {"summary": "synthetic" + "x" * 103},
                        {"message_id": "different"}):
            bad_pages.append({**original, "items": [{**original["items"][0], **changes}]})
        for page in bad_pages:
            self.fake.search = deepcopy(page)
            self.assertEqual(self.request("/ios04/history-search", self.search_body())[0], 502)
        self.assertEqual(self.bridge._search_reads, [])

    def test_locate_first_page_requires_exact_target_but_continuations_need_not_contain_it(self):
        original = deepcopy(self.fake.location)
        for changes in ({"items": []}, {"as_of": 0}, {"permission": 2}):
            self.fake.location = {**original, "page": {**original["page"], **changes}}
            self.assertEqual(self.request("/ios04/history-locate", self.locate_body())[0], 502)
        self.fake.location = deepcopy(original)
        self.fake.location["page"]["items"][0]["message_id"] = "other"
        self.assertEqual(self.request("/ios04/history-locate", self.locate_body())[0], 502)
        self.fake.location = deepcopy(original)
        self.fake.location["page"]["items"][0]["content"] = "no match"
        self.assertEqual(self.request("/ios04/history-locate", self.locate_body())[0], 502)
        self.fake.location = deepcopy(original)
        self.fake.location["page"]["items"][0]["seq"] = 2
        self.fake.location["page"]["items"][0]["message_id"] = "new-message"
        cursor = {**self.bridge._scope, "version": 1, "lifecycle": 1, "permission": 1, "as_of": 3,
                  "direction": "newer", "anchor": 1, "signature": "c" * 64}
        self.assertEqual(self.request("/ios04/history-locate", self.locate_body(cursor=cursor))[0], 200)

    def test_response_page_budgets_are_bounded_before_public_response(self):
        self.fake.search["items"][0]["summary"] = "synthetic " + "x" * PAGE_LIMIT
        status, _, reply = self.request("/ios04/history-search", self.search_body())
        self.assertEqual((status, reply), (502, {"error": {"code": "response_too_large"}}))
        self.fake.location["page"]["items"][0]["content"] = "x" * PAGE_LIMIT
        self.assertEqual(self.request("/ios04/history-locate", self.locate_body())[0], 502)
        self.assertEqual(self.bridge._search_reads + self.bridge._location_reads, [])

    def test_audit_is_redacted_and_does_not_claim_fake_rows_match_sqlite(self):
        self.assertEqual(self.request("/ios04/history-search", self.search_body())[0], 200)
        self.assertEqual(self.request("/ios04/history-locate", self.locate_body())[0], 200)
        audit = self.bridge.audit()
        self.assertFalse(audit["search_reads_match_ledger"])
        self.assertFalse(audit["location_reads_match_ledger"])
        self.assertFalse(audit["search_reads_truncated"] or audit["location_reads_truncated"])
        item = audit["search_reads"][0]["items"][0]
        self.assertEqual(item["summary_sha256"], digest("synthetic history text"))
        self.assertEqual(item["target"]["query_sha256"], digest("synthetic"))
        serialized = json.dumps(audit)
        for secret in ("synthetic history text", '"query":', '"signature":', "a" * 64, self.configuration["token"]):
            self.assertNotIn(secret, serialized)


class SQLiteSearchAuditTests(unittest.TestCase):
    """Real Core methods and SQLite; no claim that a Host process was started."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ios06-sqlite-")
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.state = root / "state"
        self.state.mkdir(mode=0o700)
        self.store = Store(self.state / "core.sqlite")
        self.addCleanup(self.store.close)
        self.core = Core(SimpleNamespace(adapter="mock"), self.store)
        card = self.store.identity.create({"display_name": "IOS-06 SQLite unit"})
        conversation = self.store.conversations.create(card["character_id"])
        self.scope = Scope(*(conversation[key] for key in Scope._fields))
        self.bridge = CoreBridge(output_directory=root / "evidence")
        self.bridge._state = self.state
        self.bridge._scope = dict(self.scope._asdict())
        self.bridge._started = time.monotonic()
        self.bridge._generations.add("sqlite-generation")
        self.bridge._status = lambda: {"generation": "sqlite-generation"}
        self.bridge._rpc = self.rpc
        self.common = {"bridge_id": self.bridge.bridge_id, "core_generation": "sqlite-generation",
                       "character_id": self.scope.character_id, "conversation_id": self.scope.conversation_id}

    def rpc(self, method, **fields):
        try:
            return self.core.domain_command(method, fields)
        except Rejected as error:
            raise BridgeError(str(error), 409) from None

    def complete(self, text, reply="mock reply"):
        index = len(self.bridge._admissions)
        operation = f"search-unit-{index}"
        self.store.submit(operation, text, scope=self.scope)
        session = f"search-session-{index}"
        self.store.record_context(session, {}, scope=self.scope)
        self.store.claim(session)
        self.store.bound(operation, f"input-{index}")
        self.store.turn(operation, index + 1)
        self.store.settle(operation, "completed", [{"messageId": f"output-{index}", "text": reply}])
        self.bridge._admissions.append({"operation": operation, "text_sha256": digest(text)})
        self.bridge._record("/ios04/submit", 200, {"operation": operation, "text": text}, admitted=True)
        return operation

    def search(self, query="needle", speaker="all", cursor=None):
        reply, dropped = self.bridge._handle("/ios04/history-search", {**self.common, "query": query, "speaker": speaker, "cursor": cursor})
        self.assertFalse(dropped)
        return reply["search"]

    def locate(self, target, cursor=None):
        reply, dropped = self.bridge._handle("/ios04/history-locate", {**self.common, "target": target, "cursor": cursor})
        self.assertFalse(dropped)
        return reply["location"]["page"]

    def test_complete_result_traversal_frozen_snapshot_and_centered_original_pages(self):
        for index in range(70):
            self.complete(f"needle original {index:02d} 合成")
        before = self.bridge.audit()
        first = self.search(speaker="user")
        result, cursor = list(first["items"]), first["next_cursor"]
        while cursor:
            page = self.search(speaker="user", cursor=cursor)
            self.assertEqual(page["as_of"], first["as_of"])
            result.extend(page["items"])
            cursor = page["next_cursor"]
        expected = [row[0] for row in self.store.db.execute("SELECT message_id FROM experience_sources e JOIN conversation_history h ON h.seq=e.history_seq WHERE h.kind='user' ORDER BY e.history_seq DESC")]
        self.assertEqual([item["message_id"] for item in result], expected)
        self.assertEqual(len(result), 70)
        target = result[30]["target"]
        centered = self.locate(target)
        self.assertIsNotNone(centered["older"])
        self.assertIsNotNone(centered["newer"])
        self.assertEqual(next(item for item in centered["items"] if item["seq"] == target["seq"])["message_id"], target["message_id"])
        older = self.locate(target, centered["older"])
        self.assertEqual(older["as_of"], centered["as_of"])
        self.assertTrue(all(item["seq"] < centered["items"][0]["seq"] for item in older["items"]))
        self.assertEqual(before["operation_count"], self.bridge.audit()["operation_count"])
        self.assertEqual(before["admissions"], self.bridge.audit()["admissions"])
        added = self.complete("needle new explicit completion")
        frozen = self.search(speaker="user", cursor=first["next_cursor"])
        self.assertEqual(frozen["as_of"], first["as_of"])
        self.assertNotIn(added, {item["operation"] for item in frozen["items"]})
        self.assertEqual(self.search(speaker="user")["items"][0]["operation"], added)
        audit = self.bridge.audit()
        self.assertTrue(audit["search_reads_match_ledger"] and audit["location_reads_match_ledger"])

    def test_budget_limited_empty_batch_is_not_a_final_empty_result(self):
        wanted = self.complete("needle original")
        for index in range(65):
            self.complete(f"nonmatching recent {index}")
        page = self.search()
        self.assertEqual(page["items"], [])
        self.assertEqual(page["scanned"], 128)
        self.assertIsNotNone(page["next_cursor"])
        following = self.search(cursor=page["next_cursor"])
        self.assertEqual([item["operation"] for item in following["items"]], [wanted])
        self.assertTrue(self.bridge.audit()["search_reads_match_ledger"])

    def test_literal_unicode_speaker_title_and_tool_boundaries(self):
        operation = self.complete("Café 内  部 🌱", reply="Café %_\\")
        self.store.record(operation, "tool", "tool_result", "core", content="tool-only")
        self.store.db.execute("UPDATE conversations SET title='title-only'")
        self.store.db.commit()
        self.assertEqual([row["kind"] for row in self.search("Café")["items"]], ["user"])
        self.assertEqual([row["kind"] for row in self.search("Café")["items"]], ["assistant"])
        self.assertEqual(self.search("Café", speaker="user")["items"], [])
        self.assertEqual(len(self.search("　🌱\t")["items"]), 1)
        self.assertEqual(len(self.search("内  部")["items"]), 1)
        for query in ("café", "内 部", "title-only", "tool-only"):
            self.assertEqual(self.search(query)["items"], [])
        self.assertTrue(self.bridge.audit()["search_reads_match_ledger"])

    def test_signed_target_query_cursor_lifecycle_and_restart_are_not_reusable(self):
        for index in range(23):
            self.complete(f"needle {index}")
        page = self.search()
        target, cursor = page["items"][0]["target"], page["next_cursor"]
        for changes in ({"message_id": "other"}, {"query": "different"}, {"signature": "0" * 64}):
            with self.assertRaisesRegex(BridgeError, "invalid_cursor"):
                self.locate({**target, **changes})
        with self.assertRaisesRegex(BridgeError, "invalid_cursor"):
            self.search("different", cursor=cursor)
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        with self.assertRaisesRegex(BridgeError, "invalid_cursor"):
            self.locate(target)
        current = self.search()
        self.assertEqual(current["items"][0]["state"], "archived")
        self.store.conversations = Conversations(self.store.db, self.store.identity)
        with self.assertRaisesRegex(BridgeError, "invalid_cursor"):
            self.search(cursor=current["next_cursor"])

    def test_audit_detects_changed_identity_digest_and_truncated_read_records(self):
        self.complete("needle private synthetic body")
        target = self.search()["items"][0]["target"]
        self.locate(target)
        original = deepcopy(self.bridge._search_reads[0]["items"][0])
        for field, value in (("seq", 999), ("message_id", "other"), ("turn_id", "other"),
                             ("summary_sha256", "wrong"), ("conversation_id", "other")):
            self.bridge._search_reads[0]["items"][0] = {**original, field: value}
            self.assertFalse(self.bridge.audit()["search_reads_match_ledger"], field)
        self.bridge._search_reads[0]["items"][0] = original
        self.assertTrue(self.bridge.audit()["search_reads_match_ledger"])
        location = self.bridge._location_reads[0]["page"]["items"][0]
        expected = location["content_sha256"]
        location["content_sha256"] = "wrong"
        self.assertFalse(self.bridge.audit()["location_reads_match_ledger"])
        location["content_sha256"] = expected
        self.assertTrue(self.bridge.audit()["location_reads_match_ledger"])
        self.bridge._request_counts["/ios04/history-search:200"] += 4096
        self.bridge._request_counts["/ios04/history-locate:200"] += 4096
        audit = self.bridge.audit()
        self.assertTrue(audit["search_reads_truncated"] and audit["location_reads_truncated"])
        for private in ("needle private synthetic body", '"signature":', self.bridge._token):
            self.assertNotIn(private, json.dumps(audit))

    def test_locate_omitted_large_original_still_matches_exact_identity(self):
        self.complete("needle " + "界" * 50_000)
        hit = self.search()["items"][0]
        page = self.locate(hit["target"])
        original = next(item for item in page["items"] if item["message_id"] == hit["message_id"])
        self.assertIsNone(original["content"])
        self.assertEqual(original["content_omitted"], 1)
        audit = self.bridge.audit()
        self.assertTrue(audit["search_reads_match_ledger"] and audit["location_reads_match_ledger"])
        self.assertIsNone(audit["location_reads"][0]["page"]["items"][0]["content_sha256"])


if __name__ == "__main__":
    unittest.main()
