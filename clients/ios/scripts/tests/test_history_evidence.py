"""Reject unjoined, incomplete or cross-stage IOS-05 history evidence."""

from contextlib import redirect_stdout
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from history_test_support import (digest, verify_history_fixture, verify_history_operations,
                                  verify_history_pages, verify_history_probe, verify_history_native_receipts)
import history_test_support
import history_network_checks


def fixture(*, active_first=False):
    scope = {"owner_id": "owner-fixture", "character_id": "character-fixture", "conversation_id": "conversation-fixture"}
    audit = {"bridge_id": "bridge-fixture", "scope": scope, "core_generations": ["generation-fixture"],
             "host_started": True, "core_ready": True, "operation_ids_unique": True,
             "all_operations_in_scope": True, "admitted_requests_match_ledger": True,
             "successful_posts_match_ledger": True, "history_matches_operations": True,
             "history_reads_match_ledger": True, "requests_truncated": False, "history_reads_truncated": False,
             "operation_count": 25, "operations": [], "history": [], "admissions": [],
             "submissions_per_operation": {}, "submit_response_dropped": False, "history_reads": [],
             "request_counts": {"/ios04/history:403": 1, "/ios04/history:409": 2},
             "cleanup": {key: True for key in ("http_closed", "host_stopped", "core_processes_stopped", "private_state_removed")}}
    seeds, operations, content = [], [], {}
    for index in [*range(23), *([24, 23] if active_first else [23, 24])]:
        operation, turn = f"operation-{index}", f"turn-{index}"
        cancelled = index == 24
        text = "hold" if cancelled else f"synthetic text {index}"
        response = None if cancelled else "mock reply"
        state = "cancelled" if cancelled else "completed"
        row = {"id": operation, "turn_id": turn, "turn_state": state, **scope,
               "input_sha256": digest(text), "response_sha256": digest(response)}
        audit["operations"].append(row)
        audit["admissions"].append({"operation": operation, "text_sha256": digest(text)})
        audit["submissions_per_operation"][operation] = 1
        if index < 23:
            seeds.append({"operation": operation, "turn_id": turn,
                          "input_sha256": digest(text), "response_sha256": digest(response)})
        else:
            operations.append({"operation": operation, "turn_id": turn, "core_generation": "generation-fixture",
                               "submission_count": 1, "submitted_text": text, "response": response,
                               "phase": "interrupted" if cancelled else "completed"})
        for kind, value in [("user", text)] + ([] if cancelled else [("assistant", response)]) + [("terminal", "user" if cancelled else None)]:
            seq = len(audit["history"]) + 1
            entry = {"seq": seq, "operation": operation, "turn_id": turn, "kind": kind,
                     "state": state if kind == "terminal" else None,
                     "source_event_id": None if kind == "terminal" else f"event-{seq}",
                     "message_id": None if kind == "terminal" else f"message-{seq}",
                     "content_sha256": digest(value)}
            audit["history"].append(entry)
            content[seq] = value

    def page(name, as_of, lower, upper):
        values = []
        for entry in audit["history"]:
            if lower <= entry["seq"] <= upper:
                values.append({**{key: value for key, value in entry.items() if key != "content_sha256"},
                               "content": content[entry["seq"]], "content_omitted": False})
        record = {"scenario": name, **scope, "bridge_id": "bridge-fixture", "core_generation": "generation-fixture",
                  "version": 1, "as_of": as_of, "lifecycle": 1, "permission": 1,
                  "has_older": lower > 1, "has_newer": upper < as_of, "items": values}
        read = {key: value for key, value in record.items() if key != "scenario"}
        read["items"] = [{**{key: value for key, value in item.items() if key != "content"},
                           "content_sha256": digest(item["content"])} for item in values]
        audit["history_reads"].append({"route": "/ios04/history", **read})
        return record

    result = {"status": "passed", "operations": operations, "pages": [
        page("initial-latest", 69, 50, 69), page("initial-older-1", 69, 30, 49),
        page("initial-older-2", 69, 10, 29), page("initial-older-3", 69, 1, 9),
        page("return-newer", 69, 10, 29), page("frozen-after-completed", 69, 10, 29),
        page("latest-after-completed", 72, 53, 72), page("older-during-active", 72, 33, 52),
        page("frozen-after-cancel", 72, 33, 52), page("latest-after-cancel", 74, 55, 74),
    ], "negative_requests": [
        {"scenario": "wrong-scope", "status": 403, "code": "scope_mismatch"},
        {"scenario": "stale-generation", "status": 409, "code": "stale_core"},
        {"scenario": "tampered-cursor", "status": 409, "code": "invalid_cursor"},
    ]}
    for operation in operations:
        sequence = max(row["seq"] for row in audit["history"] if row["operation"] == operation["operation"])
        audit["history_reads"].append({"route": "/ios04/history-status", **scope, "bridge_id": "bridge-fixture",
                                       "core_generation": "generation-fixture", "history_seq": sequence, "lifecycle": 1})
    return result, audit, seeds


def native_fixture(*, active_first=False):
    """Mirror the native attachment shape and each possible serial test order."""
    result, audit, seeds = fixture(active_first=active_first)
    bodies = {item["seq"]: item for page in result["pages"] for item in page["items"]}
    audit["history_reads"] = [read for read in audit["history_reads"] if read["route"] == "/ios04/history-status"]

    def page(as_of, lower, upper):
        value = {"version": 1, **audit["scope"], "bridge_id": audit["bridge_id"],
                 "core_generation": audit["core_generations"][0], "as_of": as_of, "lifecycle": 1, "permission": 1,
                 "has_older": lower > 1, "has_newer": upper < as_of,
                 "items": [copy.deepcopy(bodies[seq]) for seq in range(lower, upper + 1)]}
        read = copy.deepcopy(value)
        for item in read["items"]:
            item["content_sha256"] = digest(item.pop("content"))
        audit["history_reads"].append({"route": "/ios04/history", **read})
        return value

    completed = next(operation for operation in result["operations"] if operation["phase"] == "completed")
    cancelled = next(operation for operation in result["operations"] if operation["phase"] == "interrupted")
    completed_sequence = max(row["seq"] for row in audit["history"] if row["operation"] == completed["operation"])
    cancelled_sequence = max(row["seq"] for row in audit["history"] if row["operation"] == cancelled["operation"])
    seed_ids = {seed["operation"] for seed in seeds}
    seed_sequence = max(row["seq"] for row in audit["history"] if row["operation"] in seed_ids)
    original = cancelled_sequence if active_first else seed_sequence
    initial, upper = [], original
    while upper > 0:
        lower = max(1, upper - 19)
        initial.append(page(original, lower, upper))
        upper = lower - 1
    returned = copy.deepcopy(initial[-2])
    paging = {"scenario": "history-native-paging", "operation": completed,
              "pages": [*initial, returned, copy.deepcopy(returned),
                        page(completed_sequence, completed_sequence - 19, completed_sequence)]}
    active_snapshot = seed_sequence if active_first else completed_sequence
    before = page(active_snapshot, active_snapshot - 39, active_snapshot - 20)
    during = page(active_snapshot, active_snapshot - 59, active_snapshot - 40)
    active = {"scenario": "history-native-active", "operation": cancelled,
              "recovery_leases": {"before_reconnect": 5, "after_reconnect": 8, "after_home": 10},
              "pages": [before, during, copy.deepcopy(during), copy.deepcopy(during)]}
    return ([active, paging] if active_first else [paging, active]), audit, seeds


class HistoryEvidenceTests(unittest.TestCase):
    def test_complete_pages_operations_and_authority_join(self):
        result, audit, seeds = fixture()
        joined = verify_history_probe(result, audit, seeds)
        self.assertEqual(len(joined), len(result["pages"]))
        self.assertTrue(all(row["sqlite_matches"] for row in joined))

    def test_native_page_requires_its_own_stage_authority(self):
        for field in ("bridge_id", "core_generation", "owner_id", "character_id", "conversation_id"):
            with self.subTest(field=field):
                result, audit, _ = fixture()
                result["pages"][0][field] = "different-stage"
                with self.assertRaisesRegex(RuntimeError, "authority"):
                    verify_history_pages(result["pages"], audit)

    def test_page_requires_exact_sqlite_message_identity(self):
        for field in ("operation", "turn_id", "kind", "state", "source_event_id", "message_id"):
            with self.subTest(field=field):
                result, audit, _ = fixture()
                result["pages"][0]["items"][0][field] = "wrong"
                with self.assertRaises(RuntimeError):
                    verify_history_pages(result["pages"], audit)

    def test_changed_content_or_self_inconsistent_hash_fails(self):
        for supplied_hash in (False, True):
            result, audit, _ = fixture()
            item = result["pages"][0]["items"][0]
            if supplied_hash:
                item["content_sha256"] = "0" * 64
            else:
                item["content"] = "not the persisted body"
            with self.assertRaises(RuntimeError):
                verify_history_pages(result["pages"], audit)

    def test_dropping_terminal_row_or_duplicate_sequence_fails(self):
        for duplicate in (False, True):
            result, audit, _ = fixture()
            items = result["pages"][0]["items"]
            if duplicate:
                items[1] = copy.deepcopy(items[0])
            else:
                del items[1]
            with self.assertRaises(RuntimeError):
                verify_history_pages(result["pages"], audit)

    def test_invalid_snapshot_or_pagination_flags_fail(self):
        for field, value in (("as_of", 0), ("has_older", False), ("has_newer", True), ("lifecycle", 5),
                             ("version", 2), ("version", True), ("version", None)):
            result, audit, _ = fixture()
            result["pages"][0][field] = value
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                verify_history_pages(result["pages"], audit)

    def test_truncated_or_missing_bridge_read_cannot_count_as_native_success(self):
        for mode in ("truncated", "unmatched", "missing"):
            result, audit, _ = fixture()
            if mode == "truncated":
                audit["history_reads_truncated"] = True
            elif mode == "unmatched":
                audit["history_reads_match_ledger"] = False
            else:
                audit["history_reads"].clear()
            with self.subTest(mode=mode), self.assertRaises(RuntimeError):
                verify_history_pages(result["pages"], audit)

    def test_partial_initial_traversal_is_rejected_even_if_each_page_is_valid(self):
        result, audit, seeds = fixture()
        result["pages"] = [page for page in result["pages"] if page["scenario"] != "initial-older-2"]
        with self.assertRaisesRegex(RuntimeError, "traversal"):
            verify_history_probe(result, audit, seeds)

    def test_repeated_submission_is_not_hidden_by_idempotent_sqlite(self):
        result, audit, seeds = fixture()
        audit["submissions_per_operation"]["operation-23"] = 2
        with self.assertRaisesRegex(RuntimeError, "missing or repeated"):
            verify_history_fixture(audit, seeds)

    def test_cancelled_terminal_row_and_seed_evidence_are_required(self):
        for kind in ("terminal", "seed"):
            _, audit, seeds = fixture()
            if kind == "terminal":
                audit["history"][-1]["state"] = "completed"
            else:
                seeds[0]["turn_id"] = "wrong"
            with self.subTest(kind=kind), self.assertRaises(RuntimeError):
                verify_history_fixture(audit, seeds)

    def test_wrong_operation_receipt_is_rejected(self):
        for field, value in (("submission_count", 2), ("turn_id", "wrong"),
                             ("response", "wrong"), ("phase", "interrupted")):
            result, audit, seeds = fixture()
            result["operations"][0][field] = value
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                verify_history_operations(result["operations"], audit, seeds)

    def test_network_negative_cases_need_actual_bridge_requests(self):
        result, audit, seeds = fixture()
        audit["request_counts"]["/ios04/history:409"] = 0
        with self.assertRaisesRegex(RuntimeError, "actual bridge"):
            verify_history_probe(result, audit, seeds)

    def test_new_message_status_requires_real_matching_authority_read(self):
        for field, value in (("route", "/not-history-status"), ("history_seq", 0),
                             ("core_generation", "another-stage"), ("lifecycle", 2)):
            result, audit, seeds = fixture()
            for read in audit["history_reads"]:
                if read["route"] == "/ios04/history-status":
                    read[field] = value
            with self.subTest(field=field), self.assertRaisesRegex(RuntimeError, "history status"):
                verify_history_probe(result, audit, seeds)

    def test_native_receipts_accept_both_serial_orders_without_page_scenario(self):
        for active_first in (False, True):
            receipts, audit, seeds = native_fixture(active_first=active_first)
            with self.subTest(active_first=active_first):
                joined = verify_history_native_receipts(receipts, audit, seeds)
                self.assertTrue(all(row["sqlite_matches"] for row in joined))
                self.assertEqual(len(joined), 11)
                self.assertEqual({row["scenario"] for row in joined}, {receipt["scenario"] for receipt in receipts})

    def test_native_partial_repeated_or_reordered_initial_pages_fail(self):
        for mode in ("partial", "duplicate", "reorder"):
            receipts, audit, seeds = native_fixture()
            pages = receipts[0]["pages"]
            if mode == "partial":
                del pages[1]
            elif mode == "duplicate":
                pages[1] = copy.deepcopy(pages[0])
            else:
                pages[1], pages[2] = pages[2], pages[1]
            with self.subTest(mode=mode), self.assertRaisesRegex(RuntimeError, "traversal"):
                verify_history_native_receipts(receipts, audit, seeds)

    def test_native_newer_notice_and_explicit_latest_are_required(self):
        for offset in (-3, -2, -1):
            receipts, audit, seeds = native_fixture()
            pages = receipts[0]["pages"]
            pages[offset] = copy.deepcopy(pages[0])
            with self.subTest(offset=offset), self.assertRaisesRegex(RuntimeError, "Native"):
                verify_history_native_receipts(receipts, audit, seeds)

    def test_native_active_recovery_must_keep_the_actual_older_page(self):
        for index in (1, 2, 3):
            receipts, audit, seeds = native_fixture()
            pages = receipts[1]["pages"]
            pages[index] = copy.deepcopy(pages[0])
            with self.subTest(index=index), self.assertRaisesRegex(RuntimeError, "in-flight reading"):
                verify_history_native_receipts(receipts, audit, seeds)

    def test_native_recovery_leases_are_present_unsigned_and_strictly_increasing(self):
        for value in (None, {}, {"before_reconnect": 1, "after_reconnect": 1, "after_home": 2},
                      {"before_reconnect": -1, "after_reconnect": 2, "after_home": 3},
                      {"before_reconnect": True, "after_reconnect": 2, "after_home": 3},
                      {"before_reconnect": 1, "after_reconnect": 2, "after_home": 2 ** 64}):
            receipts, audit, seeds = native_fixture()
            receipts[1]["recovery_leases"] = value
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "Native recovery"):
                verify_history_native_receipts(receipts, audit, seeds)

    def test_native_scenarios_cannot_exchange_their_operation_receipts(self):
        receipts, audit, seeds = native_fixture()
        receipts[0]["operation"], receipts[1]["operation"] = receipts[1]["operation"], receipts[0]["operation"]
        with self.assertRaisesRegex(RuntimeError, "completed operation"):
            verify_history_native_receipts(receipts, audit, seeds)

    def test_native_cli_round_trip_outputs_joined_rows_without_message_bodies(self):
        receipts, audit, seeds = native_fixture(active_first=True)
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[4].parent) as directory:
            root = Path(directory)
            for name, value in (("audit", audit), ("seeds", seeds), ("active", receipts[0]), ("paging", receipts[1])):
                (root / f"{name}.json").write_text(json.dumps(value))
            arguments = ["history_test_support.py", "--audit", str(root / "audit.json"),
                         "--seeds", str(root / "seeds.json"), "--receipts", str(root / "active.json"),
                         str(root / "paging.json"), "--output", str(root / "joined.json")]
            with mock.patch.object(sys, "argv", arguments), redirect_stdout(io.StringIO()):
                history_test_support.main()
            result = json.loads((root / "joined.json").read_text())
            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["operations"], 2)
            self.assertEqual(len(result["pages"]), 11)
            self.assertNotIn("synthetic text", json.dumps(result))

    def test_no_swift_records_blocked_without_starting_authority(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[4].parent) as directory:
            with (mock.patch.object(sys, "argv", ["history_network_checks.py", "--output", directory]),
                  mock.patch.object(history_network_checks.shutil, "which", return_value=None),
                  mock.patch.object(history_network_checks, "CoreBridge") as bridge,
                  redirect_stdout(io.StringIO())):
                self.assertEqual(history_network_checks.main(), 2)
                bridge.assert_not_called()
            report = json.loads((Path(directory) / "summary.json").read_text())
            self.assertEqual(report["status"], "blocked")
            self.assertEqual(report["runner_exit_code"], 2)
            self.assertIsNone(report["audit"])


if __name__ == "__main__":
    unittest.main()
