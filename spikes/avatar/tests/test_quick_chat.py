"""Private binding recovery, stale renderer fencing and incremental history."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from quick_chat import QuickChat
from workshop_link import WorkshopLink
from aetheria_m0.wire import ProtocolError, RequestRejected


class QuickChatTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        path = Path(temp.name)
        self.args = SimpleNamespace(state=path, core_state=path / "core", character="local-avatar", conversation=None)
        self.scope = {"character_id": "a", "conversation_id": "first"}
        self.active = {"state": "active", "character_state": "active"}

    def test_retire_drains_binding_write_and_rejects_late_commands(self):
        entered, release = Event(), Event()
        def changed(scope):
            self.assertEqual(scope, self.scope)
            entered.set()
            self.assertTrue(release.wait(3))

        chat = QuickChat(self.args, changed)
        with patch("quick_chat.request", AsyncMock(return_value=self.active)) as ipc, ThreadPoolExecutor(2) as pool:
            write = pool.submit(chat.call, "chat_bind", self.scope)
            self.assertTrue(entered.wait(3))
            retiring = pool.submit(chat.close)
            release.set()
            self.assertEqual(write.result(), {"binding": self.scope})
            retiring.result()
            self.assertEqual(chat.call("chat_submit", self.scope), {"error": "stale_binding"})
            ipc.assert_awaited_once()

        self.assertEqual(QuickChat(self.args, changed).scope, self.scope)
        self.args.core_state = self.args.state / "another-core"
        self.assertEqual(QuickChat(self.args, changed).scope, {})

    def test_old_scope_cannot_read_submit_cancel_or_advance_follower(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        link = WorkshopLink(self.args, None, "epoch")
        link.rebind(self.scope)
        wrong = {**self.scope, "conversation_id": "other"}
        for key in ("chat_snapshot", "chat_submit", "chat_cancel"):
            self.assertEqual(chat.call(key, wrong), {"error": "stale_binding"})
        for key in ("workshop_state", "workshop_retire"):
            self.assertEqual(link.call(key, {"revision": 99, "binding": wrong}), {"semantic_state": "idle"})
        self.assertEqual(link.call("workshop_receipt", {"revision": 99, "binding": wrong}),
                         {"local_end": "retired_window"})
        self.assertEqual((link.revision, link.generation), (-1, 0))

    def test_receipt_preserves_core_denial_and_transport_outcomes(self):
        link = WorkshopLink(self.args, None, "epoch")
        link.rebind(self.scope)
        link.revision, link.generation = 3, 7
        body = dict(revision=3, generation=7, binding=self.scope, command_id="issued", core_epoch="core",
                    operation="op", turn_id="turn", stages=["accepted"])
        for error, expected in (
                (RequestRejected("context_invalidated"), {"rejected": "context_invalidated"}),
                (RequestRejected("stale_presentation"), {"rejected": "stale_presentation"}),
                (RequestRejected("unavailable"), {"unavailable": "unavailable"}),
                (EOFError(), {"unavailable": "EOFError"}),
                (ProtocolError("invalid_frame"), {"unavailable": "invalid_frame"})):
            with self.subTest(error=error), patch("workshop_link.request", AsyncMock(side_effect=error)):
                self.assertEqual(link.call("workshop_receipt", body), expected)
        with patch("workshop_link.request", AsyncMock()) as ipc:
            self.assertEqual(link.call("workshop_receipt", body | {"binding": {}}), {"local_end": "stale_binding"})
            self.assertEqual(link.call("workshop_receipt", body | {"generation": 9}), {"local_end": "retired_window"})
            ipc.assert_not_awaited()

    def test_history_watermark_and_delta_cursor_are_scoped(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        current = {"operation": "next", "state": "running"}
        row = dict(kind="user", content="新一轮", seq=21, state=None)
        stream = dict(generation="epoch", deltas=[{"text": "新"}], cursor=5)
        results = [{**self.active, "number": 1, "current": current, "history_seq": 29},
                   {"items": [row]}, stream]
        with patch("quick_chat.request", AsyncMock(side_effect=results)) as ipc:
            result = chat.call("chat_snapshot", {**self.scope, "seq": 20, "operation": "old",
                                                "offset": 99, "epoch": "old-epoch"})
        self.assertEqual(result["rows"], [row])
        self.assertTrue(result["more"])
        self.assertEqual(result["seq"], 21)
        self.assertEqual(result["stream"], stream)
        page, events = ipc.await_args_list[1:]
        self.assertEqual(page.kwargs, {**self.scope, "cursor": {"conversation_id": "first", "after": 20, "as_of": 29}})
        self.assertEqual(events.kwargs, {**self.scope, "operation": "next", "after": 0, "generation": None})
