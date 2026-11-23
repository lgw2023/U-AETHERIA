import unittest
from types import SimpleNamespace

from aetheria_m0.adapters import DSHAdapter
from aetheria_m0.core import Core
from aetheria_m0.history import build
from aetheria_m0.store import Store
from aetheria_m0.wire import ProtocolError


class Bridge:
    def __init__(self, mismatch=False):
        self.calls = []
        self.mismatch = mismatch

    async def call(self, method, params, **_options):
        self.calls.append(method)
        if method == "openReconciliation":
            return {"available": True}
        if method == "reconcilePage":
            result = {"messageId": params["targets"][0]["messageId"], "state": "unknown"}
            if self.mismatch:
                result["messageId"] = "wrong"
            return {"evidence": [result]}
        return {"closed": True}


class ReconciliationTests(unittest.IsolatedAsyncioTestCase):
    async def test_page_boundaries_keep_one_cursor_and_validate_echoed_identity(self):
        for mismatch in (False, True):
            bridge = Bridge(mismatch)
            adapter = DSHAdapter(SimpleNamespace(pid=1), None, bridge, None, "current")
            targets = [{"messageId": message, "turn": None, "terminal": True} for message in ("a", "b")]
            if mismatch:
                with self.assertRaisesRegex(ProtocolError, "reconciliation_identity"):
                    _ = [row async for row in adapter.reconcile_session("old", targets)]
                self.assertEqual(bridge.calls, ["openReconciliation", "reconcilePage", "closeReconciliation"])
            else:
                rows = [row async for row in adapter.reconcile_session("old", targets)]
                self.assertEqual([row["messageId"] for row in rows], ["a", "b"])
                self.assertEqual(bridge.calls, [
                    "openReconciliation", "reconcilePage", "reconcilePage", "closeReconciliation",
                ])

    async def test_core_batches_by_native_session_and_repeated_evidence_is_idempotent(self):
        store = Store(":memory:")
        self.addCleanup(store.close)
        for op, session, turn in (("oversize", "old-a", 1), ("one", "old-a", 2),
                                  ("two", "old-a", 3), ("three", "old-b", 1)):
            store.submit(op, op)
            store.claim(session)
            store.bound(op, "msg-" + op)
            store.turn(op, turn)
        store.interrupted()

        class Runtime:
            def __init__(self):
                self.batches = []

            async def reconcile_session(self, session, targets):
                self.batches.append((session, [row["messageId"] for row in targets]))
                for row in targets:
                    oversized = row["messageId"] == "msg-oversize"
                    known = oversized or row["messageId"] == "msg-one"
                    text = "a" * 8_001 if oversized else "complete"
                    yield {**row, "userSeq": 2, "state": "known" if known else "unknown",
                           "kind": "completed", "messages": [{"messageId": "answer", "text": text}],
                           "toolCalls": [
                               {"callId": "separate-success", "name": "spike_effect", "eventSeq": 3,
                                "receipt": {"state": "succeeded", "source": "dsh-session-log", "eventSeq": 4}},
                               {"callId": "separate-missing", "name": "spike_effect", "eventSeq": 5,
                                "receipt": {"state": "unknown"}},
                           ]}

        core, adapter = Core(SimpleNamespace(), store), Runtime()
        await core.reconcile(adapter)
        self.assertEqual(adapter.batches, [("old-a", ["msg-one", "msg-oversize", "msg-two"]),
                                           ("old-b", ["msg-three"])])
        self.assertEqual(store.get("one")["turn_state"], "completed")
        for op in ("oversize", "two", "three"):
            row = store.get(op)
            self.assertEqual(row["turn_state"], "unknown")
            self.assertEqual([call["effect_state"] for call in row["tools"]], ["succeeded", "unknown"])
        before = list(store.db.execute("SELECT * FROM conversation_history ORDER BY seq"))
        digest = build(store)[1]["hash"]
        await core.reconcile(adapter)
        self.assertEqual(list(store.db.execute("SELECT * FROM conversation_history ORDER BY seq")), before)
        self.assertEqual(build(store)[1]["hash"], digest)
