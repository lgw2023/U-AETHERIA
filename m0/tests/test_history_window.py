import asyncio
import json
from types import SimpleNamespace
import unittest

from aetheria_m0.conversation import HISTORY_ROWS, PAGE_BYTES
from aetheria_m0.core import Core
from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation


class HistoryWindowTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        _, self.scope = new_conversation(self.store)
        _, self.other = new_conversation(self.store)
        self.read = self.store.conversations.history_window

    def test_keyset_byte_edges_and_fixed_snapshot(self):
        self.assertEqual(self.read(self.scope, None)["items"], [])
        for scope, op in [(self.scope, "a"), (self.other, "b")]:
            self.store.submit(op, op, scope=scope)
        for i in range(48):
            content = ("组合é\n" + "👩🏽‍💻" * 3000) if i < 8 else "界" * (PAGE_BYTES if i == 8 else 1)
            for op in ("a", "b"):
                self.store.record(op, f"tool:{i}", "tool_result", "core", content=content)
        expected = [r[0] for r in self.store.db.execute("SELECT seq FROM conversation_history WHERE operation='a' ORDER BY seq")]
        page = self.read(self.scope, None)
        self.store.record("a", "late", "assistant", "core", content="迟到")
        reverse, forward = [], []
        while True:
            self.assertLessEqual(len(json.dumps(page).encode()), PAGE_BYTES)
            self.assertLessEqual(len(page["items"]), HISTORY_ROWS)
            reverse.extend(reversed(page["items"]))
            if not page["older"]:
                break
            page = self.read(self.scope, page["older"])
        while True:
            forward.extend(page["items"])
            if not page["newer"]:
                break
            page = self.read(self.scope, page["newer"])
        self.assertEqual(reverse[::-1], forward)
        self.assertEqual([r["seq"] for r in forward], expected)
        self.assertTrue(any(r["content_omitted"] for r in forward))

    def test_cursor_scope_types_tampering_and_lifecycle(self):
        self.store.submit("a", "question", scope=self.scope)
        for i in range(25):
            self.store.record("a", str(i), "tool_call", "core")
        cursor = self.read(self.scope, None)["older"]
        for k, value in dict(version=True, permission=1.0, lifecycle=True, anchor=False, as_of=2**63,
                             owner_id="foreign", character_id="other", conversation_id="other",
                             signature="x", direction="newer", extra=1).items():
            with self.subTest(k=k), self.assertRaisesRegex(Rejected, "invalid_cursor"):
                self.read(self.scope, {**cursor, k: value})
        with self.assertRaisesRegex(Rejected, "invalid_cursor"):
            self.read(self.other, cursor)
        self.store.db.execute("UPDATE conversations SET title='新标题',metadata_revision=metadata_revision+1")
        self.assertTrue(self.read(self.scope, cursor)["items"])
        self.store.db.commit()
        for state in ("archived", "active"):
            self.store.conversations.set_state(self.scope, state, self.store.withdraw_queued)
            self.assertTrue(self.read(self.scope, None)["items"])
            with self.assertRaisesRegex(Rejected, "invalid_cursor"):
                self.read(self.scope, cursor)

    def test_send_receipt_projects_scoped_state_without_payload_or_tools(self):
        core = Core(SimpleNamespace(adapter="mock"), self.store)
        self.store.submit("original", "待确认", scope=self.scope)
        request = dict(method="get", projection="send_receipt", operation="original", **self.scope._asdict())
        changes = self.store.db.total_changes
        self.assertEqual(asyncio.run(core.command(request)), {"turn_state":"queued"})
        for fields in (self.other._asdict(), {"owner_id":"different-owner"}, {"operation":"absent"}):
            with self.assertRaisesRegex(Rejected, "not_found"):
                asyncio.run(core.command({**request, **fields}))
        self.assertEqual(self.store.db.total_changes, changes)
        self.store.conversations.set_state(self.scope, "archived", self.store.withdraw_queued)
        self.assertEqual(asyncio.run(core.command(request)), {"turn_state":"cancelled"})
