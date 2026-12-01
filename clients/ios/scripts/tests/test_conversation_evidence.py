"""Synthetic validator tests, not Host/Core or native platform acceptance.

The directory oracle reads its own SQLite file; HTTP/native observations are
separately assembled and plausible altered evidence must fail reconciliation.
"""

from contextlib import redirect_stdout
import copy
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import conversation_network_checks
import conversation_test_support as support
from conversation_test_support import digest
from search_test_support import ORACLE_SQL as SEARCH_ORACLE_SQL, SEARCH_ITEM_FIELDS


class EvidenceFixture:
    def __init__(self, *, dropped=False):
        self.dropped = dropped
        self.scope = {"owner_id": "owner", "character_id": "character", "conversation_id": "conv-01"}
        self.authority = {"bridge_id": "bridge", "core_generation": "generation"}
        self.titles = {f"conv-{index:02d}": "同名会话" if index in (1, 17) else None if index == 0 else f"标题 {index}"
                       for index in range(18)}
        self.titles.update({"conv-archived": "归档", "other-conv": "同名会话"})
        self.rows = [{"conversation_id": identifier, "owner_id": "owner",
                      "character_id": "other-character" if identifier == "other-conv" else "character",
                      "number": index + 1, "state": "archived" if identifier == "conv-archived" else "active",
                      "version": 2 if identifier == "conv-archived" else 1, "created_at": 1000 + index,
                      "title": self.titles[identifier], "metadata_revision": 1 if self.titles[identifier] is None else 2}
                     for index, identifier in enumerate(sorted(self.titles))]
        self.audit = {"bridge_id": "bridge", "scope": self.scope, "core_generations": ["generation"],
                      **{key: True for key in ("host_started", "core_ready", "operation_ids_unique", "all_operations_in_scope",
                                              "admitted_requests_match_ledger", "successful_posts_match_ledger", "history_matches_operations",
                                              "conversation_reads_match_ledger", "selection_reads_match_ledger", "history_reads_match_ledger",
                                              "search_reads_match_ledger", "location_reads_match_ledger")},
                      **{key: False for key in ("requests_truncated", "conversation_reads_truncated", "selection_reads_truncated",
                                               "history_reads_truncated", "search_reads_truncated", "location_reads_truncated")},
                      "operation_count": 3 if dropped else 4, "operations": [], "history": [], "admissions": [],
                      "submissions_per_operation": {}, "conversation_reads": [], "selection_reads": [],
                      "history_reads": [], "search_reads": [], "location_reads": [], "submit_response_dropped": dropped,
                      "cleanup": {key: True for key in ("http_closed", "host_stopped", "core_processes_stopped", "private_state_removed")}}
        self.seeds, self.operations, self.content = [], [], {}
        specs = [("seed-a", "conv-01", "ios07 seed a", False), ("seed-b", "conv-17", "ios07 seed b", False),
                 ("new-a", "conv-01", "hold" if dropped else "ios07 new a", dropped)]
        if not dropped:
            specs.append(("new-b", "conv-17", "ios07 new b", False))
        for operation, identifier, text, cancelled in specs:
            scope = {**self.scope, "conversation_id": identifier}
            response, state = (None, "cancelled") if cancelled else ("mock reply", "completed")
            row = {"id": operation, "turn_id": "turn-" + operation, **scope, "turn_state": state,
                   "input_sha256": digest(text), "response_sha256": digest(response)}
            self.audit["operations"].append(row)
            self.audit["admissions"].append({"operation": operation, "text_sha256": digest(text), **scope})
            self.audit["submissions_per_operation"][operation] = 1
            if operation.startswith("seed-"):
                self.seeds.append({"operation": operation, "turn_id": row["turn_id"], **scope, **self.authority,
                                   "input_sha256": digest(text), "response_sha256": digest(response)})
            else:
                self.operations.append({"scenario": "active-cancelled" if dropped else "selection-" + operation[-1],
                                        "operation": operation, "turn_id": row["turn_id"], **scope, **self.authority,
                                        "submission_count": 1, "submitted_text": text, "response": response,
                                        "phase": "interrupted" if cancelled else "completed"})
            for kind, value in [("user", text)] + ([] if cancelled else [("assistant", response)]) + [("terminal", None)]:
                seq = len(self.audit["history"]) + 1
                self.content[seq] = value
                self.audit["history"].append({"seq": seq, "operation": operation, "turn_id": row["turn_id"],
                                              "kind": kind, "state": state if kind == "terminal" else None,
                                              "source_event_id": None if kind == "terminal" else f"event-{seq}",
                                              "message_id": None if kind == "terminal" else f"message-{seq}",
                                              "content_sha256": digest(value), **scope})
        self.fixture = {"protocol": 1, "bridge_id": "bridge", "owner_id": "owner", "character_id": "character",
                        "conversation_a_id": "conv-01", "conversation_b_id": "conv-17", "untitled_id": "conv-00",
                        "archived_id": "conv-archived", "foreign_character_id": "other-character",
                        "foreign_conversation_id": "other-conv", "seed_operations": [row["operation"] for row in self.seeds],
                        "selection_read_start": 2}
        self.oracle = self.sqlite_oracle()
        self.audit["conversations"] = [{**{key: row[key] for key in (*support.ITEM_FIELDS, "owner_id", "character_id")},
                                        "title_sha256": digest(row["title"]), "character_state": "active", "permission_version": 1,
                                        "display_name_sha256": digest("Other" if row["character_id"] == "other-character" else "Character")}
                                       for row in self.rows]
        self.oracle["search_oracles"] = []
        self.audit["selection_reads"] = [{**self.common(identifier), "route": "/ios07/session",
                                          "display_name_sha256": digest("Character")}
                                         for identifier in ("conv-01", "conv-17")]

    def sqlite_oracle(self):
        with tempfile.TemporaryDirectory(prefix="ios07-evidence-unit-") as directory:
            path = Path(directory) / "authority.sqlite"
            with sqlite3.connect(path) as database:
                database.execute("CREATE TABLE conversations(id TEXT,owner_id TEXT,character_id TEXT,state TEXT,version INTEGER,created_at INTEGER,title TEXT,metadata_revision INTEGER)")
                database.execute("CREATE TABLE characters(id TEXT,owner_id TEXT,state TEXT,permission_version INTEGER)")
                database.execute("CREATE TABLE character_profiles(character_id TEXT,owner_id TEXT,display_name TEXT)")
                for character, name in (("character", "Character"), ("other-character", "Other")):
                    database.execute("INSERT INTO characters VALUES(?, 'owner','active',1)", (character,))
                    database.execute("INSERT INTO character_profiles VALUES(?, 'owner',?)", (character, name))
                for row in self.rows:
                    database.execute("INSERT INTO conversations VALUES(?,?,?,?,?,?,?,?)",
                                     tuple(row[key] for key in ("conversation_id", "owner_id", "character_id", "state", "version", "created_at", "title", "metadata_revision")))
            readonly = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
            readonly.row_factory = sqlite3.Row
            try:
                return support.build_conversation_oracle(readonly, self.scope, bridge_id="bridge", generations=["generation"])
            finally:
                readonly.close()

    def common(self, identifier):
        return {**self.scope, **self.authority, "conversation_id": identifier}

    def directory(self):
        records, cursor = [], None
        active = [row for row in self.rows if row["conversation_id"] in self.oracle["active_ids"]]
        for index, rows in enumerate((active[:16], active[16:])):
            items = [{key: row[key] for key in (*support.ITEM_FIELDS, "title")} for row in rows]
            following = {"owner_id": "owner", "character_id": "character", "permission_version": 1,
                         "filter_state": "active", "after": items[-1]["conversation_id"]} if index == 0 else None
            record = {**self.common("conv-01"), "scenario": f"initial-{index}", "request_count": index + 1,
                      "applied_lease": index + 2, "has_next": following is not None,
                      "after": following["after"] if following else None,
                      "conversations": {"parent": {"display_name": "Character", "state": "active", "permission_version": 1},
                                        "items": items}}
            self.audit["conversation_reads"].append({**self.common("conv-01"), "route": "/ios07/conversations",
                "request_cursor": cursor, "next_cursor": following,
                "parent": {"display_name_sha256": digest("Character"), "state": "active", "permission_version": 1},
                "items": [{**{key: item[key] for key in support.ITEM_FIELDS}, "title_sha256": digest(item["title"])} for item in items]})
            records.append(record)
            cursor = following
        return records

    def session(self, name, identifier, lease):
        record = {**self.common(identifier), "scenario": name, "display_name": "Character", "applied_lease": lease}
        if name != "home-b":
            route = "/ios04/session" if name == "initial-a" else "/ios07/session"
            self.audit["selection_reads"].append({**self.common(identifier), "route": route, "display_name_sha256": digest("Character")})
        return record

    def reader(self, identifier):
        operations = {row["id"] for row in self.audit["operations"] if row["conversation_id"] == identifier}
        history = [row for row in self.audit["history"] if row["operation"] in operations]
        as_of = max(row["seq"] for row in history)
        page = {**self.common(identifier), "scenario": identifier, "version": 1, "lifecycle": 1, "permission": 1,
                "as_of": as_of, "has_older": False, "has_newer": False,
                "items": [{**{key: row[key] for key in ("seq", "operation", "turn_id", "kind", "state", "source_event_id", "message_id")},
                           "content": self.content[row["seq"]], "content_omitted": False} for row in history]}
        safe = copy.deepcopy(page)
        for item in safe["items"]:
            item["content_sha256"] = digest(item.pop("content"))
        self.audit["history_reads"].append({**safe, "route": "/ios04/history"})
        user = [row for row in reversed(history) if row["kind"] == "user"]
        rowinfo = next(row for row in self.rows if row["conversation_id"] == identifier)
        items = [{**{key: row[key] for key in ("seq", "message_id", "operation", "turn_id", "kind")},
                  "conversation_id": identifier, "occurred_at": None, "number": rowinfo["number"],
                  "state": "active", "lifecycle": 1, "title": rowinfo["title"], "summary": self.content[row["seq"]]}
                 for row in user]
        search = {**self.common(identifier), "scenario": identifier, "query": "ios07", "speaker": "user",
                  "request_count": 1, "applied_lease": 2,
                  "search": {"as_of": as_of, "scanned": sum(row["kind"] in ("user", "assistant") for row in history),
                             "scanned_bytes": sum(len(self.content[row["seq"]].encode()) for row in user),
                             "next_position": None, "items": items}}
        self.audit["search_reads"].append({**self.common(identifier), "route": "/ios04/history-search",
            "query_sha256": digest("ios07"), "speaker": "user", "as_of": as_of,
            "scanned": search["search"]["scanned"], "scanned_bytes": search["search"]["scanned_bytes"],
            "request_cursor": None, "next_cursor": None,
            "items": [{**{key: item[key] for key in SEARCH_ITEM_FIELDS},
                       "title_sha256": digest(item["title"]), "summary_sha256": digest(item["summary"])} for item in items]})
        self.oracle["search_oracles"].append({"protocol": 1, "source": "independent read-only SQLite literal query",
            "database_changes": 0, "sql_sha256": hashlib.sha256(SEARCH_ORACLE_SQL.encode()).hexdigest(),
            "bridge_id": "bridge", "core_generations": ["generation"],
            "queries": [{**{key: self.common(identifier)[key] for key in support.SCOPE_FIELDS},
            "query_sha256": digest("ios07"), "speaker": "user", "as_of": as_of,
            "items": [{**{key: row[key] for key in ("seq", "message_id", "operation", "turn_id", "conversation_id", "source_event_id", "kind")},
                       "content_sha256": row["content_sha256"]} for row in user]}]})
        return page, search

    def receipt(self):
        directory = self.directory()
        if self.dropped:
            return {"protocol": 1, "scenario": "conversation-native-active", "directory": directory,
                    "sessions": [self.session("initial-a", "conv-01", 0), self.session("selected-b", "conv-17", 1),
                                 self.session("returned-a", "conv-01", 2)], "operations": self.operations,
                    "recovery_leases": {"before_reconnect": 3, "after_reconnect": 5, "after_home": 7},
                    "checks": {"blocked": {"unknown": True, "active": True, "offline": True},
                               "original_operation": {key: "new-a" for key in ("before", "after_reconnect", "after_home", "after_cancel")},
                               "drafts": {**{key: "next draft" for key in ("before", "after_reconnect", "after_home", "after_return")},
                                          "after_append": "next draft kept"}}}
        left, right = self.reader("conv-01"), self.reader("conv-17")
        hit = left[1]["search"]["items"][0]
        original_page = {key: value for key, value in left[0].items()
                         if key not in ("scenario", "bridge_id", "core_generation")}
        location = {"page": original_page, "state": "active", "character_state": "active"}
        safe_page = {key: original_page[key] for key in (*support.SCOPE_FIELDS, "version", "lifecycle",
                                                         "permission", "as_of", "has_older", "has_newer")}
        safe_page["items"] = self.audit["history_reads"][0]["items"]
        self.audit["location_reads"].append({**self.common("conv-01"), **location, "page": safe_page,
                                             "target": {"message_id": hit["message_id"]},
                                             "query_sha256": digest("ios07")})
        original = {**self.common("conv-01"), "scenario": "conversation-a", "selected_message_id": hit["message_id"],
                    "query": "ios07", "speaker": "user", "location": location, "applied_lease": 3, "request_count": 2}
        return {"protocol": 1, "scenario": "conversation-native-selection", "directory": directory,
                "sessions": [self.session(name, identifier, lease) for name, identifier, lease in
                             (("initial-a", "conv-01", 0), ("selected-b", "conv-17", 1), ("returned-a", "conv-01", 2),
                              ("returned-b", "conv-17", 3), ("reconnected-b", "conv-17", 3), ("home-b", "conv-17", 3))],
                "operations": self.operations, "history_pages": [left[0], right[0]], "searches": [left[1], right[1]],
                "locations": [original], "recovery_leases": {"before_reconnect": 3, "after_reconnect": 5, "after_home": 7},
                "checks": {"drafts": {"a_before": "draft A", "a_restored": "draft A", "b_before": "draft B", "b_restored": "draft B",
                                      "next_before_reconnect": "next B", "next_after_reconnect": "next B", "next_after_home": "next B"},
                           "same_id": {"before_lease": 3, "after_lease": 3},
                           "original_operation": {"after_reconnect": "new-b", "after_home": "new-b"},
                           "cleared_readers": {"history": True, "search_results": True, "search_location": True}}}

    def verify(self, receipt):
        return support.verify_conversation_native_receipt(receipt, self.audit, self.fixture, self.seeds, self.oracle)


class ConversationEvidenceTests(unittest.TestCase):
    def make(self, *, dropped=False):
        fixture = EvidenceFixture(dropped=dropped)
        return fixture, fixture.receipt()

    def test_two_native_receipts_join_their_own_sqlite(self):
        for dropped in (False, True):
            with self.subTest(dropped=dropped):
                fixture, receipt = self.make(dropped=dropped)
                self.assertTrue(fixture.verify(receipt)["sqlite_matches_native"])

    def test_directory_oracle_uses_readonly_sqlite_and_excludes_foreign_archived(self):
        fixture, _ = self.make()
        self.assertEqual(len(fixture.oracle["active_ids"]), 18)
        self.assertNotIn("conv-archived", fixture.oracle["active_ids"])
        self.assertNotIn("other-conv", fixture.oracle["active_ids"])
        self.assertEqual(fixture.oracle["database_changes"], 0)

    def test_cross_stage_bridge_identity_rejected(self):
        fixture, receipt = self.make()
        receipt["directory"][0]["bridge_id"] = "another-stage"
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_scoped_operation_cannot_move_to_another_conversation(self):
        fixture, receipt = self.make()
        receipt["operations"][0]["conversation_id"] = "conv-17"
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_missing_or_duplicate_directory_page_rejected(self):
        for change in (lambda rows: rows.pop(), lambda rows: rows.append(copy.deepcopy(rows[-1]))):
            fixture, receipt = self.make()
            change(receipt["directory"])
            with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_directory_row_tampering_and_misordering_rejected(self):
        for field, value in (("title", "forged"), ("version", 9), ("number", 99), ("created_at", 42),
                             ("metadata_revision", 99), ("conversation_id", "other-conv")):
            with self.subTest(field=field):
                fixture, receipt = self.make()
                receipt["directory"][0]["conversations"]["items"][0][field] = value
                with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_plausible_response_and_ledger_skip_still_fails_independent_oracle(self):
        fixture, receipt = self.make()
        receipt["directory"][0]["conversations"]["items"].pop(5)
        fixture.audit["conversation_reads"][0]["items"].pop(5)
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_omitted_or_foreign_oracle_row_rejected(self):
        fixture, receipt = self.make()
        fixture.oracle["conversations"][1]["character_id"] = "other-character"
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_parent_permission_and_continuation_tampering_rejected(self):
        for change in (lambda r: r["directory"][0]["conversations"]["parent"].update(permission_version=99),
                       lambda r: r["directory"][0].update(after="conv-99"),
                       lambda r: r["directory"][1].update(has_next=True)):
            fixture, receipt = self.make(); change(receipt)
            with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_read_ledger_must_be_complete_and_cleanup_passed(self):
        for field in ("conversation_reads_truncated", "selection_reads_truncated"):
            fixture, receipt = self.make(); fixture.audit[field] = True
            with self.assertRaises(RuntimeError): fixture.verify(receipt)
        fixture, receipt = self.make(); fixture.audit["cleanup"]["private_state_removed"] = False
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_reconnect_cannot_fall_back_to_default_a(self):
        fixture, receipt = self.make()
        receipt["sessions"][4]["conversation_id"] = "conv-01"
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_draft_loss_or_cross_conversation_replacement_rejected(self):
        for field in ("a_restored", "b_restored", "next_after_home"):
            fixture, receipt = self.make(); receipt["checks"]["drafts"][field] = "wrong draft"
            with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_same_id_selection_must_not_rebind(self):
        fixture, receipt = self.make(); receipt["checks"]["same_id"]["after_lease"] += 1
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_history_and_search_cannot_contain_another_conversation(self):
        for key in ("history_pages", "searches"):
            fixture, receipt = self.make(); receipt[key][0]["conversation_id"] = "conv-17"
            with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_scoped_search_ledger_must_match_sqlite_and_be_complete(self):
        for field, value in (("search_reads_match_ledger", False), ("search_reads_truncated", True)):
            fixture, receipt = self.make(); fixture.audit[field] = value
            with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_search_subset_in_both_receipt_and_response_still_fails_complete_oracle(self):
        fixture, receipt = self.make()
        receipt["searches"][0]["search"]["items"].pop()
        fixture.audit["search_reads"][0]["items"].pop()
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_search_oracle_provenance_cannot_be_forged(self):
        for field, value in (("source", "forged"), ("database_changes", 1), ("sql_sha256", "0" * 64),
                             ("bridge_id", "foreign"), ("core_generations", ["foreign-generation"]),
                             ("protocol", True)):
            with self.subTest(field=field):
                fixture, receipt = self.make(); fixture.oracle["search_oracles"][0][field] = value
                with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_search_oracle_queries_and_items_must_belong_to_the_selected_scope(self):
        for field in support.SCOPE_FIELDS:
            fixture, receipt = self.make()
            fixture.oracle["search_oracles"][0]["queries"][0][field] = "foreign"
            with self.assertRaises(RuntimeError): fixture.verify(receipt)
        fixture, receipt = self.make()
        fixture.oracle["search_oracles"][0]["queries"][0]["items"][0]["conversation_id"] = "conv-17"
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_boolean_numbers_cannot_replace_integer_versions_counts_or_observed_booleans(self):
        changes = [lambda r: r["directory"][0]["conversations"]["parent"].update(permission_version=True),
                   lambda r: r["operations"][0].update(submission_count=True),
                   lambda r: r["checks"]["cleared_readers"].update(history=1)]
        for change in changes:
            fixture, receipt = self.make(); change(receipt)
            with self.assertRaises(RuntimeError): fixture.verify(receipt)
        fixture, receipt = self.make(dropped=True); receipt["checks"]["blocked"]["unknown"] = 1
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_native_selection_consumes_distinct_ordered_post_seed_handshakes(self):
        fixture, receipt = self.make()
        # The two seed POSTs plus one observed handshake per scope cannot stand
        # in for repeated A/B selections and the B reconnect.
        fixture.audit["selection_reads"] = fixture.audit["selection_reads"][:4]
        with self.assertRaises(RuntimeError): fixture.verify(receipt)
        fixture, receipt = self.make()
        fixture.audit["selection_reads"][4:6] = reversed(fixture.audit["selection_reads"][4:6])
        with self.assertRaises(RuntimeError): fixture.verify(receipt)
        fixture, receipt = self.make(); fixture.fixture["selection_read_start"] = 0
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_unknown_and_active_selection_blocks_required(self):
        for key in ("unknown", "active", "offline"):
            fixture, receipt = self.make(dropped=True); receipt["checks"]["blocked"][key] = False
            with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_recovery_requires_same_operation_and_new_response_leases(self):
        fixture, receipt = self.make(dropped=True)
        receipt["checks"]["original_operation"]["after_home"] = "replacement"
        with self.assertRaises(RuntimeError): fixture.verify(receipt)
        fixture, receipt = self.make(dropped=True); receipt["recovery_leases"]["after_home"] = 5
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_selection_requires_native_original_and_preserved_b_operation(self):
        fixture, receipt = self.make()
        receipt["locations"][0]["selected_message_id"] = "foreign-message"
        with self.assertRaises(RuntimeError):
            fixture.verify(receipt)
        fixture, receipt = self.make()
        fixture.audit["location_reads"].clear()
        with self.assertRaises(RuntimeError):
            fixture.verify(receipt)
        fixture, receipt = self.make()
        receipt["checks"]["original_operation"]["after_home"] = "new-a"
        with self.assertRaises(RuntimeError):
            fixture.verify(receipt)
        fixture, receipt = self.make()
        receipt["recovery_leases"]["after_home"] = receipt["recovery_leases"]["after_reconnect"]
        with self.assertRaises(RuntimeError):
            fixture.verify(receipt)

    def test_drop_fixture_must_have_real_drop_and_one_admission(self):
        fixture, receipt = self.make(dropped=True); fixture.audit["submit_response_dropped"] = False
        with self.assertRaises(RuntimeError): fixture.verify(receipt)
        fixture, receipt = self.make(dropped=True); fixture.audit["submissions_per_operation"]["new-a"] = 2
        with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_receipts_reject_private_tokens_and_signed_objects(self):
        for key in ("token", "signature", "cursor", "target"):
            fixture, receipt = self.make(); receipt["checks"][key] = "private"
            with self.assertRaises(RuntimeError): fixture.verify(receipt)

    def test_extract_native_preserves_exact_attachment_bytes_and_rejects_duplicates(self):
        with tempfile.TemporaryDirectory(prefix="ios07-export-unit-") as directory:
            source, destination = Path(directory) / "export", Path(directory) / "receipts"
            source.mkdir()
            for index, dropped in enumerate((False, True)):
                _, receipt = self.make(dropped=dropped)
                raw = json.dumps(receipt, ensure_ascii=False).encode() + b"\n"
                (source / f"attachment-{index}.txt").write_bytes(raw)
            support.extract_native(source, destination)
            self.assertEqual((source / "attachment-0.txt").read_bytes(),
                             (destination / "conversation-native-selection.json").read_bytes())
            (source / "duplicate.txt").write_bytes((source / "attachment-0.txt").read_bytes())
            with self.assertRaises(RuntimeError): support.extract_native(source, destination)

    def test_network_runner_reports_missing_swift_as_blocked(self):
        with tempfile.TemporaryDirectory(prefix="ios07-network-unit-", dir=Path(__file__).resolve().parents[5]) as directory:
            with mock.patch.object(sys, "argv", ["conversation_network_checks", "--output", directory]), \
                    mock.patch.object(conversation_network_checks.shutil, "which", return_value=None), redirect_stdout(io.StringIO()):
                self.assertEqual(conversation_network_checks.main(), 2)
            summary = json.loads((Path(directory) / "summary.json").read_text())
            self.assertEqual(summary["status"], "blocked")
            self.assertFalse((Path(directory) / "conversation-runtime").exists())

    def test_probe_reconciles_both_authorities_and_actual_negative_request_counts(self):
        normal, normal_receipt = self.make()
        dropped, dropped_receipt = self.make(dropped=True)
        normal.audit["request_counts"] = {"/ios07/conversations:403": 1, "/ios07/conversations:409": 2,
                                          "/ios07/session:403": 1, "/ios07/session:409": 1}
        normal_result = {key: normal_receipt[key] for key in ("directory", "sessions", "operations", "history_pages", "searches")}
        normal_result.update(reconnected_operation="new-b", negative_requests=[
            {"scenario": scenario, "status": status, "code": code} for scenario, status, code in (
                ("wrong-character", 403, "scope_mismatch"), ("stale-generation", 409, "stale_core"),
                ("permission-cursor", 409, "invalid_cursor"), ("archived-session", 409, "archived"),
                ("foreign-session", 403, "scope_mismatch"))])
        dropped_result = {key: dropped_receipt[key] for key in ("directory", "sessions", "operations", "recovery_leases")}
        dropped_result.update(blocked=dropped_receipt["checks"]["blocked"], original_operation="new-a")
        result = {"status": "passed", "normal": normal_result, "dropped": dropped_result}
        with tempfile.TemporaryDirectory(prefix="ios07-probe-unit-") as directory:
            root = Path(directory)
            for name, fixture in (("normal", normal), ("dropped-response", dropped)):
                folder = root / name
                folder.mkdir()
                for filename, value in (("audit.json", fixture.audit), ("fixture.json", fixture.fixture),
                                        ("seeds.json", fixture.seeds), ("conversation-oracle.json", fixture.oracle)):
                    (folder / filename).write_text(json.dumps(value))
            self.assertEqual(len(support.verify_conversation_probe(result, root)), 2)
            normal.audit["request_counts"]["/ios07/session:403"] = 0
            (root / "normal/audit.json").write_text(json.dumps(normal.audit))
            with self.assertRaises(RuntimeError): support.verify_conversation_probe(result, root)


if __name__ == "__main__":
    unittest.main()
