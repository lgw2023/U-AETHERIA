"""Independently reconcile IOS-06 evidence and reject plausible altered receipts.

These are validator unit fixtures, never real Host/Core or platform evidence.
The expected literal matches are read from a separate read-only SQLite database.
"""

from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import search_network_checks
import search_test_support as support
from search_test_support import (LITERAL_QUERY, build_search_oracle, digest, verify_location_records,
                                 verify_search_fixture, verify_search_native_receipts,
                                 verify_search_probe, verify_search_records, verify_search_traversal)


class EvidenceFixture:
    def __init__(self, *, active_first=False):
        self.scope = {"owner_id": "owner-fixture", "character_id": "character-fixture",
                      "conversation_id": "conversation-fixture"}
        self.audit = {"bridge_id": "bridge-fixture", "scope": self.scope, "core_generations": ["generation-fixture"],
                      "host_started": True, "core_ready": True, "operation_ids_unique": True,
                      "all_operations_in_scope": True, "admitted_requests_match_ledger": True,
                      "successful_posts_match_ledger": True, "history_matches_operations": True,
                      "search_reads_match_ledger": True, "search_reads_truncated": False,
                      "location_reads_match_ledger": True, "location_reads_truncated": False,
                      "requests_truncated": False, "operation_count": 72, "operations": [], "history": [],
                      "admissions": [], "submissions_per_operation": {}, "submit_response_dropped": False,
                      "search_reads": [], "location_reads": [],
                      "request_counts": {"/ios04/history-search:403": 1, "/ios04/history-search:409": 2,
                                         "/ios04/history-locate:409": 2},
                      "cleanup": {key: True for key in ("http_closed", "host_stopped", "core_processes_stopped", "private_state_removed")}}
        self.seeds, self.operations, self.content, self.queries = [], [], {}, {}
        self.clock = 0
        self.active_first = active_first
        for index in [*range(70), *([71, 70] if active_first else [70, 71])]:
            operation, turn = f"operation-{index}", f"turn-{index}"
            cancelled = index == 71
            text = "hold" if cancelled else f"ios06 synthetic search {index:02d} · 合成搜索 · {LITERAL_QUERY}"
            if index == 0:
                text += " · ios06 oldest"
            state = "cancelled" if cancelled else "completed"
            response = None if cancelled else "mock reply"
            self.audit["operations"].append({"id": operation, "turn_id": turn, "turn_state": state, **self.scope,
                                              "input_sha256": digest(text), "response_sha256": digest(response)})
            self.audit["admissions"].append({"operation": operation, "text_sha256": digest(text)})
            self.audit["submissions_per_operation"][operation] = 1
            if index < 70:
                self.seeds.append({"operation": operation, "turn_id": turn,
                                   "input_sha256": digest(text), "response_sha256": digest(response)})
            else:
                self.operations.append({"operation": operation, "turn_id": turn, "core_generation": "generation-fixture",
                                        "submission_count": 1, "submitted_text": text, "response": response,
                                        "phase": "interrupted" if cancelled else "completed"})
            for kind, value in [("user", text)] + ([] if cancelled else [("assistant", response)]) + [("terminal", "user" if cancelled else None)]:
                seq = len(self.audit["history"]) + 1
                self.audit["history"].append({"seq": seq, "operation": operation, "turn_id": turn, "kind": kind,
                                             "state": state if kind == "terminal" else None,
                                             "source_event_id": None if kind == "terminal" else f"event-{seq}",
                                             "message_id": None if kind == "terminal" else f"message-{seq}",
                                             "content_sha256": digest(value)})
                self.content[seq] = value

    def high(self, operation):
        return max(row["seq"] for row in self.audit["history"]
                   if row["operation"] == operation and row["kind"] in ("user", "assistant"))

    def common(self, scenario, query, speaker):
        self.clock += 1
        self.queries[digest(query)] = query
        return {"scenario": scenario, **self.scope, "bridge_id": self.audit["bridge_id"],
                "core_generation": "generation-fixture", "query": query, "speaker": speaker,
                "applied_lease": self.clock, "request_count": self.clock}

    def traversal(self, name, query, speaker, as_of):
        candidates = [row for row in reversed(self.audit["history"])
                      if row["message_id"] is not None and row["seq"] <= as_of]
        result, cursor = [], None
        while candidates:
            items, scanned, consumed = [], 0, 0
            while candidates and scanned < 128 and len(items) < 20:
                row = candidates.pop(0)
                scanned += 1
                if speaker not in ("all", row["kind"]):
                    continue
                text = self.content[row["seq"]]
                consumed += len(text.encode())
                if query.encode() not in text.encode():
                    continue
                items.append({**{key: row[key] for key in ("seq", "message_id", "operation", "turn_id", "kind")},
                              "conversation_id": self.scope["conversation_id"], "occurred_at": None,
                              "title": None, "number": 1, "state": "active", "lifecycle": 1, "summary": text})
            position = {"as_of": as_of, "upper": candidates[0]["seq"], "offset": 0} if candidates else None
            record = self.common(f"{name}-{len(result)}", query, speaker)
            record["search"] = {"as_of": as_of, "scanned": scanned, "scanned_bytes": consumed,
                                "items": items, "next_position": position}
            read = {key: value for key, value in record.items()
                    if key not in ("scenario", "query", "applied_lease", "request_count", "search")}
            read.update(route="/ios04/history-search", query_sha256=digest(query), as_of=as_of,
                        scanned=scanned, scanned_bytes=consumed, request_cursor=cursor, next_cursor=position,
                        items=[{**{key: value for key, value in item.items() if key not in ("summary", "title")},
                                "title_sha256": digest(item["title"]), "summary_sha256": digest(item["summary"]),
                                "target": {"message_id": item["message_id"]}} for item in items])
            self.audit["search_reads"].append(read)
            result.append(record)
            cursor = position
        return result

    def location(self, name, query, speaker, as_of, selected, lower, upper, cursor=None):
        record = self.common(name, query, speaker)
        values = [{**{key: value for key, value in row.items() if key != "content_sha256"},
                   "content": self.content[row["seq"]], "content_omitted": 0}
                  for row in self.audit["history"] if lower <= row["seq"] <= upper]
        page = {**self.scope, "version": 1, "lifecycle": 1, "permission": 1, "as_of": as_of,
                "has_older": lower > 1, "has_newer": upper < as_of, "items": values}
        record.update(selected_message_id=selected,
                      location={"state": "active", "character_state": "active", "page": page})
        safe_page = copy.deepcopy(page)
        for item in safe_page["items"]:
            item["content_sha256"] = digest(item.pop("content"))
            item["content_omitted"] = bool(item["content_omitted"])
        self.audit["location_reads"].append({**{key: record[key] for key in (*self.scope, "bridge_id", "core_generation")},
                                             "route": "/ios04/history-locate", "query_sha256": digest(query),
                                             "target": {"message_id": selected}, "request_cursor": cursor,
                                             "state": "active", "character_state": "active", "page": safe_page})
        return record

    def native(self):
        completed = next(row for row in self.operations if row["phase"] == "completed")
        cancelled = next(row for row in self.operations if row["phase"] == "interrupted")
        original = self.high(cancelled["operation"]) if self.active_first else 209
        searches = self.traversal("initial", "ios06", "user", original)
        assistant = self.traversal("assistant", "mock reply", "assistant", original)[0]
        assistant["scenario"] = "assistant-filter"
        searches.append(assistant)
        selected = self.traversal("selection", "ios06", "user", original)[1]
        selected["scenario"] = "selected-results"
        searches.append(selected)
        target = selected["search"]["items"][12]
        lower, upper = target["seq"] - 10, target["seq"] + 9
        locations = [self.location("selected", "ios06", "user", original, target["message_id"], lower, upper),
                     self.location("older-context", "ios06", "user", original, target["message_id"], lower - 20, lower - 1,
                                   {"direction": "older", "anchor": lower, "as_of": original}),
                     self.location("newer-context", "ios06", "user", original, target["message_id"], lower, upper,
                                   {"direction": "newer", "anchor": lower - 1, "as_of": original})]
        frozen_search = copy.deepcopy(selected)
        frozen_search["scenario"] = "frozen-after-completed"
        searches.append(frozen_search)
        frozen_location = copy.deepcopy(locations[-1])
        frozen_location["scenario"] = "frozen-after-completed"
        locations.append(frozen_location)
        refreshed = self.traversal("refresh", "ios06", "user", self.high(completed["operation"]))[0]
        refreshed["scenario"] = "refreshed-after-completed"
        searches.append(refreshed)
        state = {"query": "ios06", "speaker": "user", "message_ids": [item["message_id"] for item in selected["search"]["items"]],
                 "selected_message_id": target["message_id"], "scroll_frame": {"x": 20.0, "y": 280.0, "width": 320.0, "height": 40.0},
                 "request_count": locations[2]["request_count"]}
        paging = {"scenario": "search-native-paging", "searches": searches, "locations": locations, "operation": completed,
                  "return_state": {"before": copy.deepcopy(state), "after": copy.deepcopy(state),
                                   "before_back_request_count": state["request_count"]}}

        snapshot = 209 if self.active_first else self.high(completed["operation"])
        empty = self.traversal("empty", "ios06 oldest", "all", snapshot)
        empty[0]["scenario"], empty[-1]["scenario"] = "empty-first", "empty-continued"
        active_locations = [self.location("selected", "ios06 oldest", "all", snapshot, "message-1", 1, 20),
                            self.location("during-active", "ios06 oldest", "all", snapshot, "message-1", 1, 20)]
        offline = copy.deepcopy(active_locations[-1])
        offline["scenario"] = "offline"
        active_locations.append(offline)
        active_locations.append(self.location("reconnected", "ios06 oldest", "all", snapshot, "message-1", 1, 20))
        active_locations.append(self.location("home", "ios06 oldest", "all", snapshot, "message-1", 1, 20))
        active = {"scenario": "search-native-active", "searches": empty, "locations": active_locations, "operation": cancelled,
                  "recovery_leases": {"before_reconnect": offline["applied_lease"],
                                      "after_reconnect": active_locations[-2]["applied_lease"],
                                      "after_home": active_locations[-1]["applied_lease"]}}
        return [paging, active]

    def oracle(self):
        # A separate SQLite file gives production SQL an independent body and
        # scope source; no search response IDs or snippets seed this expectation.
        with tempfile.TemporaryDirectory(prefix="ios06-oracle-unit-") as directory:
            path = Path(directory) / "authority.sqlite"
            with sqlite3.connect(path) as database:
                database.execute("CREATE TABLE conversation_history(seq INTEGER PRIMARY KEY,kind TEXT,content TEXT)")
                database.execute("CREATE TABLE experience_sources(owner_id TEXT,character_id TEXT,conversation_id TEXT,"
                                 "history_seq INTEGER,message_id TEXT,operation TEXT,turn_id TEXT,source_event_id TEXT)")
                for row in self.audit["history"]:
                    database.execute("INSERT INTO conversation_history VALUES(?,?,?)", (row["seq"], row["kind"], self.content[row["seq"]]))
                    database.execute("INSERT INTO experience_sources VALUES(?,?,?,?,?,?,?,?)",
                                     (*self.scope.values(), row["seq"], row["message_id"], row["operation"], row["turn_id"], row["source_event_id"]))
            database.close()
            readonly = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            readonly.row_factory = sqlite3.Row
            try:
                return build_search_oracle(readonly, self.scope, self.audit["search_reads"], self.queries,
                                           bridge_id=self.audit["bridge_id"], generations=self.audit["core_generations"])
            finally:
                readonly.close()

    def probe(self):
        native = self.native()
        paging, active = native
        traversals = [{"scenario": name, "records": self.traversal(name, query, speaker, 209)}
                      for name, query, speaker in (("all", "ios06", "all"), ("user", "ios06", "user"),
                                                   ("assistant", "mock reply", "assistant"), ("literal", LITERAL_QUERY, "all"),
                                                   ("empty-continue", "ios06 oldest", "all"), ("wrong-case", "IOS06", "all"))]
        return {"status": "passed", "traversals": traversals, "searches": paging["searches"], "locations": paging["locations"],
                "return_state": paging["return_state"], "operations": self.operations,
                "recovery": {"locations": active["locations"], "recovery_leases": active["recovery_leases"]},
                "negative_requests": [{"scenario": name, "status": status, "code": code}
                                      for name, status, code in (("wrong-scope", 403, "scope_mismatch"),
                                                                 ("stale-generation", 409, "stale_core"),
                                                                 ("tampered-search-cursor", 409, "invalid_cursor"),
                                                                 ("tampered-locate-target", 409, "invalid_cursor"),
                                                                 ("tampered-location-cursor", 409, "invalid_cursor"))]}


class SearchEvidenceTests(unittest.TestCase):
    def make(self, **arguments):
        fixture = EvidenceFixture(**arguments)
        receipts = fixture.native()
        return fixture, receipts, fixture.oracle()

    def test_two_native_attachments_join_their_own_sqlite_in_both_serial_orders(self):
        for active_first in (False, True):
            with self.subTest(active_first=active_first):
                fixture, receipts, oracle = self.make(active_first=active_first)
                joined = verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)
                self.assertEqual([row["matches"] for row in joined["traversals"]], [70, 1])
                self.assertEqual(len(fixture.audit["history"]), 215)

    def test_all_swift_probe_scenarios_use_the_same_independent_sqlite_oracle(self):
        fixture = EvidenceFixture()
        result = fixture.probe()
        joined = verify_search_probe(result, fixture.audit, fixture.seeds, fixture.oracle())
        self.assertEqual(len(joined["traversals"]), 6)
        self.assertTrue(all(row["complete_literal_match"] for row in joined["traversals"]))

    def test_sql_oracle_is_byte_literal_case_sensitive_and_speaker_specific(self):
        fixture = EvidenceFixture()
        for query, speaker in (("IOS06", "all"), ("ios06", "assistant"), ("mock reply", "assistant"),
                               (LITERAL_QUERY, "all"), ("literal%_\\🙂 é", "all"), ("literalXXX", "all")):
            fixture.traversal("query", query, speaker, 209)
        oracle = fixture.oracle()
        counts = {(row["query_sha256"], row["speaker"]): len(row["items"]) for row in oracle["queries"]}
        self.assertEqual(counts[(digest("IOS06"), "all")], 0)
        self.assertEqual(counts[(digest("ios06"), "assistant")], 0)
        self.assertEqual(counts[(digest("mock reply"), "assistant")], 70)
        self.assertEqual(counts[(digest(LITERAL_QUERY), "all")], 70)
        self.assertEqual(counts[(digest("literal%_\\🙂 é"), "all")], 0)
        self.assertEqual(counts[(digest("literalXXX"), "all")], 0)
        self.assertEqual(oracle["database_changes"], 0)
        self.assertNotIn(LITERAL_QUERY, json.dumps(oracle, ensure_ascii=False))

    def test_search_and_location_reject_another_stage_scope_or_generation(self):
        for key in ("bridge_id", "core_generation", "owner_id", "character_id", "conversation_id"):
            for locating in (False, True):
                with self.subTest(key=key, locating=locating):
                    fixture, receipts, oracle = self.make()
                    record = receipts[0]["locations" if locating else "searches"][0]
                    record[key] = "another-stage"
                    with self.assertRaises(RuntimeError):
                        (verify_location_records([record], fixture.audit) if locating else
                         verify_search_records([record], fixture.audit, oracle))

    def test_summary_metadata_and_message_identity_must_match_the_actual_http_capture(self):
        for key, value in (("summary", "different body"), ("title", "invented title"), ("occurred_at", 999),
                           ("number", 3), ("state", "archived"), ("message_id", "wrong"), ("operation", "wrong"),
                           ("turn_id", "wrong"), ("kind", "assistant")):
            with self.subTest(key=key):
                fixture, receipts, oracle = self.make()
                record = receipts[0]["searches"][0]
                record["search"]["items"][0][key] = value
                with self.assertRaises(RuntimeError):
                    verify_search_records([record], fixture.audit, oracle)

    def test_original_body_and_identity_are_joined_to_sqlite(self):
        for key, value in (("content", "changed original"), ("message_id", "wrong"), ("source_event_id", "wrong"),
                           ("operation", "wrong"), ("turn_id", "wrong"), ("content_omitted", 1)):
            with self.subTest(key=key):
                fixture, receipts, _ = self.make()
                record = receipts[0]["locations"][0]
                record["location"]["page"]["items"][0][key] = value
                with self.assertRaises(RuntimeError):
                    verify_location_records([record], fixture.audit)

    def test_complete_traversal_rejects_missing_duplicate_and_reordered_batches(self):
        for change in (lambda rows: rows.pop(1), lambda rows: rows.insert(1, copy.deepcopy(rows[0])),
                       lambda rows: rows.reverse()):
            fixture, receipts, oracle = self.make()
            records = [row for row in receipts[0]["searches"] if row["scenario"].startswith("initial-")]
            change(records)
            with self.assertRaises(RuntimeError):
                verify_search_traversal(records, fixture.audit, oracle)

    def test_cursor_chain_cannot_be_replaced_by_individually_valid_batches(self):
        fixture, receipts, oracle = self.make()
        records = [row for row in receipts[0]["searches"] if row["scenario"].startswith("initial-")]
        for read in fixture.audit["search_reads"]:
            if read["request_cursor"] == records[0]["search"]["next_position"]:
                read["request_cursor"] = None
        with self.assertRaisesRegex(RuntimeError, "continuation"):
            verify_search_traversal(records, fixture.audit, oracle)

    def test_empty_scan_must_be_128_candidates_then_the_single_oldest_literal_match(self):
        for alteration in ("drop", "scanned", "lease", "count"):
            fixture, receipts, oracle = self.make()
            records = receipts[1]["searches"]
            if alteration == "drop":
                records.pop(0)
            elif alteration == "scanned":
                records[0]["search"]["scanned"] = 127
                for read in fixture.audit["search_reads"]:
                    if read["query_sha256"] == digest("ios06 oldest") and read["request_cursor"] is None:
                        read["scanned"] = 127
            else:
                field = "applied_lease" if alteration == "lease" else "request_count"
                records[1][field] = records[0][field]
            with self.subTest(alteration=alteration), self.assertRaises(RuntimeError):
                verify_search_traversal(records, fixture.audit, oracle, require_empty_continue=True)

    def test_query_filter_snapshot_oracle_binding_is_required(self):
        for key, value in (("query", "IOS06"), ("speaker", "assistant"), ("as_of", 214)):
            fixture, receipts, oracle = self.make()
            record = receipts[0]["searches"][0]
            (record["search"] if key == "as_of" else record)[key] = value
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                verify_search_records([record], fixture.audit, oracle)

    def test_new_message_must_not_replace_the_old_search_or_location(self):
        for collection in ("searches", "locations"):
            fixture, receipts, oracle = self.make()
            frozen = next(row for row in receipts[0][collection] if row["scenario"] == "frozen-after-completed")
            if collection == "searches":
                replacement = next(row for row in receipts[0][collection] if row["scenario"] == "refreshed-after-completed")
                frozen["search"] = copy.deepcopy(replacement["search"])
            else:
                replacement = next(row for row in receipts[0][collection] if row["scenario"] == "older-context")
                frozen["location"] = copy.deepcopy(replacement["location"])
            with self.subTest(collection=collection), self.assertRaises(RuntimeError):
                verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_explicit_refresh_must_include_its_new_operation_at_the_new_snapshot(self):
        fixture, receipts, oracle = self.make()
        fresh = next(row for row in receipts[0]["searches"] if row["scenario"] == "refreshed-after-completed")
        fresh["search"] = copy.deepcopy(receipts[0]["searches"][0]["search"])
        with self.assertRaises(RuntimeError):
            verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_self_consistent_return_identity_is_bound_to_actual_selected_results(self):
        for key, value in (("query", "different"), ("speaker", "all"), ("message_ids", ["invented"]),
                           ("selected_message_id", "different")):
            fixture, receipts, oracle = self.make()
            state = receipts[0]["return_state"]
            for side in ("before", "after"):
                state[side][key] = value
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "Returning"):
                verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_return_request_count_is_bound_to_last_context_and_frame_is_finite_and_preserved(self):
        for alteration in ("count", "position", "nan"):
            fixture, receipts, oracle = self.make()
            state = receipts[0]["return_state"]
            if alteration == "count":
                state["before_back_request_count"] += 1
                state["after"]["request_count"] += 1
            else:
                state["after"]["scroll_frame"]["y"] = float("nan") if alteration == "nan" else 500
            with self.subTest(alteration=alteration), self.assertRaises(RuntimeError):
                verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_location_selection_context_order_and_issued_cursor_are_required(self):
        for alteration in ("selected", "missing-row", "cursor"):
            fixture, receipts, oracle = self.make()
            if alteration == "selected":
                receipts[0]["locations"][0]["selected_message_id"] = "message-1"
            elif alteration == "missing-row":
                receipts[0]["locations"][0]["location"]["page"]["items"].pop(3)
            else:
                fixture.audit["location_reads"][1]["request_cursor"]["anchor"] += 1
            with self.subTest(alteration=alteration), self.assertRaises(RuntimeError):
                verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_recovery_requires_new_leases_counts_and_independent_http_requests(self):
        for alteration in ("lease", "count", "capture"):
            fixture, receipts, oracle = self.make()
            active = receipts[1]
            if alteration == "lease":
                active["recovery_leases"]["after_home"] = active["recovery_leases"]["after_reconnect"]
            elif alteration == "count":
                active["locations"][-1]["request_count"] = active["locations"][-2]["request_count"]
            else:
                fixture.audit["location_reads"].pop()
            with self.subTest(alteration=alteration), self.assertRaises(RuntimeError):
                verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_public_receipts_cannot_contain_private_configuration_or_signed_tokens(self):
        for key in ("signature", "token", "target", "next_cursor", "cursor"):
            fixture, receipts, oracle = self.make()
            receipts[0]["searches"][0]["extra"] = {key: "private"}
            with self.subTest(key=key), self.assertRaisesRegex(RuntimeError, "private"):
                verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_oracle_requires_its_source_identity_complete_query_set_and_sqlite_bodies(self):
        for alteration in ("bridge", "scope", "body", "missing", "query", "write"):
            fixture, _, oracle = self.make()
            if alteration == "bridge": oracle["bridge_id"] = "different"
            elif alteration == "scope": oracle["queries"][0]["owner_id"] = "different"
            elif alteration == "body": oracle["queries"][0]["items"][0]["content_sha256"] = "0" * 64
            elif alteration == "missing": oracle["queries"].pop()
            elif alteration == "query": oracle["queries"][0]["query_sha256"] = digest("different")
            else: oracle["database_changes"] = 1
            with self.subTest(alteration=alteration), self.assertRaises(RuntimeError):
                verify_search_fixture(fixture.audit, fixture.seeds, oracle)

    def test_missing_audit_cleanup_or_repeated_admission_blocks_the_fixture(self):
        for alteration in ("search", "location", "cleanup", "submit"):
            fixture, _, oracle = self.make()
            if alteration in ("search", "location"):
                fixture.audit[alteration + "_reads_match_ledger"] = False
            elif alteration == "cleanup": fixture.audit["cleanup"]["private_state_removed"] = False
            else: fixture.audit["submissions_per_operation"]["operation-70"] = 2
            with self.subTest(alteration=alteration), self.assertRaises(RuntimeError):
                verify_search_fixture(fixture.audit, fixture.seeds, oracle)

    def test_missing_native_attachment_or_required_filter_is_not_a_partial_pass(self):
        for missing in ("attachment", "assistant-filter"):
            fixture, receipts, oracle = self.make()
            if missing == "attachment": receipts.pop()
            else: receipts[0]["searches"] = [row for row in receipts[0]["searches"] if row["scenario"] != missing]
            with self.subTest(missing=missing), self.assertRaises(RuntimeError):
                verify_search_native_receipts(receipts, fixture.audit, fixture.seeds, oracle)

    def test_probe_requires_all_actual_negative_http_rejections(self):
        for alteration in ("receipt", "capture"):
            fixture = EvidenceFixture()
            result = fixture.probe()
            if alteration == "receipt": result["negative_requests"].pop()
            else: fixture.audit["request_counts"]["/ios04/history-locate:409"] = 1
            with self.subTest(alteration=alteration), self.assertRaises(RuntimeError):
                verify_search_probe(result, fixture.audit, fixture.seeds, fixture.oracle())

    def test_missing_swift_reports_blocked_without_starting_an_authority(self):
        with tempfile.TemporaryDirectory(prefix="ios06-blocked-unit-") as directory:
            with mock.patch.object(sys, "argv", ["search_network_checks.py", "--output", directory]), \
                 mock.patch.object(search_network_checks.shutil, "which", return_value=None), \
                 mock.patch.object(search_network_checks, "CoreBridge") as bridge, redirect_stdout(io.StringIO()):
                self.assertEqual(search_network_checks.main(), 2)
            bridge.assert_not_called()
            summary = json.loads((Path(directory) / "summary.json").read_text())
            self.assertEqual(summary["status"], "blocked")
            self.assertEqual(summary["runner_exit_code"], 2)

    def test_ui_fixture_reads_oracle_before_close_and_retains_original_failure(self):
        fixture, _, oracle = self.make()
        events = []
        bridge = mock.MagicMock()
        bridge.__enter__.side_effect = lambda: events.append("open") or bridge
        bridge.__exit__.side_effect = lambda *_: events.append("close") or False
        bridge.launch_configuration.return_value = {"token": "fixture-private"}
        bridge.audit.return_value = fixture.audit
        with tempfile.TemporaryDirectory(prefix="ios06-lifetime-unit-") as directory:
            with mock.patch.object(support, "CoreBridge", return_value=bridge), \
                 mock.patch.object(support, "seed_search", return_value=fixture.seeds), \
                 mock.patch.object(support, "capture_search_oracle", side_effect=lambda *_: events.append("oracle") or oracle):
                with self.assertRaisesRegex(RuntimeError, "original UI failure"):
                    with support.search_bridge(Path(directory)) as values:
                        self.assertEqual(set(values), {"AETHERIA_CORE_SEARCH_CONFIG"})
                        events.append("UI")
                        raise RuntimeError("original UI failure")
            summary = (Path(directory) / "summary.json").read_text()
            self.assertNotIn("fixture-private", summary)
            self.assertEqual(json.loads(summary)["status"], "failed")
        self.assertEqual(events, ["open", "UI", "oracle", "close"])


if __name__ == "__main__":
    unittest.main()
