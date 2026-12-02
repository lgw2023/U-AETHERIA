"""IOS-09 isolated protocol tests; not a substitute for Host/Core integration."""
from copy import deepcopy
import json
from contextlib import closing
import sqlite3
from aetheria_m0.store import VERSION
import unittest

from clients.ios.core_bridge.context_reset import ContextReset, PREVIEW, RESET, METHOD, digest


class Error(RuntimeError):
    def __init__(self, code, status):
        super().__init__(code)
        self.status = status


class Authority:
    def __init__(self):
        self.scope = {"owner_id": "owner", "character_id": "role", "conversation_id": "chat-a"}
        self.calls = []
        self.owner = {"owner_id": "owner", "context_reset": 1}
        self.preview = {**self.scope, "character_name": "伙伴", "title": "同名会话", "number": 1,
                        "expected_permission_version": 3, "expected_version": 2,
                        "expected_context_generation": 4, "expected_user_seq": 7, "pending": {"queued": 1}}
        self.receipt = {"conversation_id": "chat-a", "state": "active", "version": 2,
                        "metadata_revision": 1, "context_generation": 5, "context_boundary": 7, "changed": True}
        self.current = {**self.scope, "state": "active", "character_state": "active", "number": 1,
                        "title": "同名会话", "version": 2, "metadata_revision": 1,
                        "context_generation": 5, "context_boundary": 7}

    @staticmethod
    def _valid_conversation_title(value):
        return value is None or (isinstance(value, str) and 1 <= len(value) <= 80
                                 and value == value.strip(" \t\r\n\u3000")
                                 and all(ord(c) >= 32 and not 127 <= ord(c) <= 159
                                         and ord(c) not in (0x2028, 0x2029) and not 0xD800 <= ord(c) <= 0xDFFF
                                         for c in value))

    def _rpc(self, method, **fields):
        self.calls.append((method, deepcopy(fields)))
        if method == "owner":
            return deepcopy(self.owner)
        if method == "conversation_reset_preview":
            return deepcopy(self.preview)
        if method == METHOD:
            return {"receipt": deepcopy(self.receipt), "current": deepcopy(self.current)}
        raise AssertionError(method)


class ContextResetProtocolTests(unittest.TestCase):
    def setUp(self):
        self.core = Authority()
        self.adapter = ContextReset(self.core, Error)
        self.command = {"request_key": "ios09-original", "expected_permission_version": 3,
                        "expected_version": 2, "expected_context_generation": 4, "expected_user_seq": 7}

    def test_preview_is_read_only_and_scope_bound(self):
        result = self.adapter.dispatch(PREVIEW, {}, self.core.scope)
        self.assertEqual(result["preview"], self.core.preview)
        self.assertEqual(self.core.calls, [("owner", {}), ("conversation_reset_preview", self.core.scope)])
        self.assertEqual(len(self.adapter.previews), 1)
        self.assertNotIn("title", self.adapter.previews[0])
        self.assertEqual(self.adapter.attempts, [])

    def test_unsupported_or_foreign_owner_refused_before_write(self):
        for owner in ({"owner_id": "foreign", "context_reset": 1}, {"owner_id": "owner"},
                      {"owner_id": "owner", "context_reset": True}):
            self.core.owner = owner
            self.core.calls.clear()
            with self.assertRaises(Error):
                self.adapter.dispatch(RESET, self.command, self.core.scope)
            self.assertEqual(self.core.calls, [("owner", {})])

    def test_strict_command_values_and_watermark_zero(self):
        self.adapter.check(RESET, {**self.command, "expected_user_seq": 0})
        for field, value in (("request_key", "x" * 65), ("request_key", "a/b"), ("expected_version", True),
                             ("expected_context_generation", 0), ("expected_permission_version", "3"),
                             ("expected_user_seq", -1), ("expected_user_seq", 1 << 63)):
            with self.subTest(field=field, value=value), self.assertRaises(Error):
                self.adapter.check(RESET, {**self.command, field: value})

    def test_preview_rejects_foreign_scope_and_invalid_pending(self):
        original = deepcopy(self.core.preview)
        for patch in ({"conversation_id": "chat-b"}, {"pending": {"running": True}},
                      {"pending": {"completed": 1}}, {"pending": {"queued": 0}}, {"expected_user_seq": False}):
            self.core.preview = {**original, **patch}
            with self.subTest(patch=patch), self.assertRaises(Error):
                self.adapter.dispatch(PREVIEW, {}, self.core.scope)

    def test_receipt_and_current_can_differ_after_original_key_replay(self):
        first = self.adapter.dispatch(RESET, self.command, self.core.scope)
        self.core.current.update(context_generation=6, context_boundary=12, version=3, state="archived")
        second = self.adapter.dispatch(RESET, self.command, self.core.scope)
        self.assertEqual(first["receipt"], second["receipt"])
        self.assertEqual(second["current"]["context_generation"], 6)
        self.assertEqual(second["current"]["state"], "archived")
        writes = [fields for method, fields in self.core.calls if method == METHOD]
        self.assertEqual(writes, [{**self.core.scope, **self.command}] * 2)
        self.assertEqual(self.adapter.attempts[0], self.adapter.attempts[1])

    def test_wrong_receipt_generation_boundary_boolean_and_current_are_rejected(self):
        original = deepcopy(self.core.receipt)
        for patch in ({"context_generation": 6}, {"context_boundary": 8}, {"changed": 1},
                      {"version": 3}, {"conversation_id": "chat-b"}):
            self.core.receipt = {**original, **patch}
            with self.subTest(patch=patch), self.assertRaises(Error):
                self.adapter.dispatch(RESET, self.command, self.core.scope)
        self.core.receipt = original
        for patch in ({"context_generation": 3}, {"context_boundary": 8}, {"owner_id": "other"}):
            self.core.current = {**self.core.current, **patch}
            with self.subTest(current=patch), self.assertRaises(Error):
                self.adapter.dispatch(RESET, self.command, self.core.scope)
            self.core.current.update(owner_id="owner", context_generation=5, context_boundary=7)

    def test_dropped_or_uncertain_reply_needs_durable_reconciliation(self):
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            db.execute(f"PRAGMA user_version={VERSION}")
            db.execute("CREATE TABLE conversation_receipts(owner_id,request_key,method,digest,character_id,conversation_id,result)")
            for name in ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_use", "social_use"):
                db.execute(f"CREATE TABLE {name}(id INTEGER)")
            self.adapter.dispatch(RESET, self.command, self.core.scope)
            payload = {**self.core.scope, **{k: v for k, v in self.command.items() if k != "request_key"}}
            db.execute("INSERT INTO conversation_receipts VALUES(?,?,?,?,?,?,?)",
                       ("owner", self.command["request_key"], METHOD, digest(payload), "role", "chat-a", json.dumps(self.core.receipt)))
            self.assertFalse(self.adapter.audit(db)["context_reset_matches_ledger"])
            self.adapter.replies[-1]["response_dropped"] = True
            self.assertFalse(self.adapter.audit(db)["context_reset_matches_ledger"])
            self.adapter.dispatch(RESET, self.command, self.core.scope)
            self.adapter.replies[-1]["response_dropped"] = False
            report = self.adapter.audit(db)
            self.assertTrue(report["context_reset_matches_ledger"])
            self.assertEqual(len(report["context_reset_receipts"]), 1)
            self.assertEqual(report["context_reset_unreconciled_committed_keys"], [])
            self.assertEqual(report["context_reset_social_uses"], 0)
            db.execute("UPDATE conversation_receipts SET digest='wrong'")
            self.assertFalse(self.adapter.audit(db)["context_reset_matches_ledger"])


if __name__ == "__main__":
    unittest.main()
