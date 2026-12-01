"""Synthetic evidence tests for the source-schema and no-admission invariants."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from management_network_checks import verify
from management_test_support import check_projection
from management_invariants import CORE_SCHEMA_VERSION, ZERO_COUNTERS


class ManagementProfileTests(unittest.TestCase):
    @staticmethod
    def fixture():
        counters = dict.fromkeys(ZERO_COUNTERS, 0)
        audit = {
            "schema_version": CORE_SCHEMA_VERSION, **counters,
            "management_response_dropped": True, "management_writes_match_ledger": True,
            "management_writes_truncated": False, "management_unreconciled_committed_keys": [],
            "management_distinct_observed_keys": 5, "operation_count": 0, "admissions": [],
            "requests_truncated": False, "cleanup": {"owned_processes_stopped": True},
            "management_receipts": [{} for _ in range(5)],
        }
        records = []
        for action, key in (("create", "a"), ("rename", "b"), ("rename", "c"),
                            ("rename", "b"), ("archive", "d"), ("restore", "e"), ("archive", "d")):
            records.append({"action": action, "request_key": key, "receipt": {"key": key},
                            "current": {"title": None, "conversation_id": "target"}})
        writes = [{"route": "/ios08/" + r["action"], "request_key": r["request_key"],
                   "receipt": r["receipt"], "current": {"conversation_id": "target"}, "title_sha256": None}
                  for r in records]
        audit["management_writes"] = [dict(writes[0]), *writes]
        return {"dropped": True, "conflict": True, "records": records}, audit, {
            "status": 409, "sqlite": {"schema": CORE_SCHEMA_VERSION, **counters}}

    def test_exact_source_schema_and_zero_counters(self):
        result, audit, event = self.fixture()
        self.assertEqual(verify(result, audit)["schema"], CORE_SCHEMA_VERSION)
        self.assertEqual(verify(result, audit)["proactive_idle_uses"], 0)
        check_projection(event)

    def test_old_new_and_invalid_schema_are_rejected_by_both_paths(self):
        for version in (CORE_SCHEMA_VERSION - 1, CORE_SCHEMA_VERSION + 1, True, str(CORE_SCHEMA_VERSION), None):
            with self.subTest(version=version):
                result, audit, event = self.fixture()
                audit["schema_version"] = event["sqlite"]["schema"] = version
                with self.assertRaises(RuntimeError):
                    verify(result, audit)
                with self.assertRaises(ValueError):
                    check_projection(event)

    def test_nonzero_missing_or_wrong_type_counters_are_rejected(self):
        for key in ZERO_COUNTERS:
            for value in (1, -1, False, None):
                with self.subTest(key=key, value=value):
                    result, audit, event = self.fixture()
                    audit[key] = event["sqlite"][key] = value
                    with self.assertRaises(RuntimeError):
                        verify(result, audit)
                    with self.assertRaises(ValueError):
                        check_projection(event)
            result, audit, event = self.fixture()
            del audit[key]
            del event["sqlite"][key]
            with self.assertRaises(RuntimeError):
                verify(result, audit)
            with self.assertRaises(ValueError):
                check_projection(event)
