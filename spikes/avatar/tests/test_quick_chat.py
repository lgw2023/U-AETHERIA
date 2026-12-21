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

    def test_manage_without_binding_requires_separate_capability(self):
        chat = QuickChat(self.args, lambda _: self.fail("management changed binding"))
        owner = dict(owner_id="owner", profile_receipts=1)
        with patch("quick_chat.request", AsyncMock(return_value=owner)) as ipc:
            for key in ("manage_list","manage_copy","manage_archive","manage_restore"):
                self.assertEqual(chat.call(key, dict(owner_id="owner")), {"error":"lifecycle_unavailable"})
            self.assertEqual(chat.call("manage_list",dict(owner_id="peer")),{"error":"stale_owner"})
            self.assertEqual({call.args[1] for call in ipc.await_args_list},{"owner"})
        self.assertEqual(chat.scope,{})

    def test_conversation_management_requires_capability_and_bounded_binding_choices(self):
        chat = QuickChat(self.args, lambda _: self.fail("read changed binding"))
        chat.scope = self.scope
        owner = dict(owner_id="owner")
        with patch("quick_chat.request", AsyncMock(return_value=owner)) as ipc:
            for method in ("chat_prepare_create", "conversation_create_receipted", "conversation_manage_history"):
                self.assertEqual(chat.call(method, dict(owner_id="owner", character_id="a")),
                                 {"error": "conversation_unavailable"})
            self.assertEqual({call.args[1] for call in ipc.await_args_list}, {"owner"})
        owner["conversation_manager"] = 1
        first = dict(items=[dict(conversation_id="later", number=63, state="active", title="同名")],
                     next_cursor={"after": "later"})
        responses = [
            {"items": [dict(character_id="a", state="active", display_name="A")], "next_cursor": None},
            {}, owner, first, dict(conversation_id="first", state="archived", number=15, title="旧绑定"),
        ]
        with patch("quick_chat.request", AsyncMock(side_effect=responses)) as ipc:
            picked = chat.call("chat_choices", {})
            self.assertEqual([item["id"] for item in picked["conversations"]], ["first", "later"])
            self.assertEqual(picked["conversations"][0]["name"], "旧绑定")
            self.assertEqual([call.args[1] for call in ipc.await_args_list],
                             ["character_list", "status", "owner", "conversation_manage_list", "conversation_status"])
        self.assertEqual(chat.scope, self.scope)

    def test_quick_create_recovers_original_after_loss_binding_failure_and_restart(self):
        changes, submitted = [], []
        target = dict(owner_id="owner", character_id="a")
        current = dict(conversation_id="created", state="active", character_state="active", owner_id="owner")
        chat = QuickChat(self.args, changes.append)

        async def ipc(_, method, **fields):
            if method == "owner":
                return dict(owner_id="owner", conversation_manager=1)
            if method == "character_get":
                return dict(permission_version=1)
            if method == "conversation_status":
                raise RequestRejected("archived")
            if method == "conversation_create_receipted":
                submitted.append(fields)
                self.assertTrue(chat.creation_file("owner", "a").is_file())
                if len(submitted) == 1:
                    raise EOFError
                return dict(receipt=dict(conversation_id="created"), current=current.copy())
            self.fail(method)

        with patch("quick_chat.request", side_effect=ipc):
            self.assertEqual(chat.call("chat_prepare_create", target), {"error": "unavailable"})
            first = chat.call("chat_prepare_create", target)
            self.assertEqual(first["receipt"]["conversation_id"], "created")
            self.assertIn("error", chat.call("chat_bind", dict(target, conversation_id="created")))
            current.update(state="archived", title="另一客户端已归档")
            chat = QuickChat(self.args, changes.append)
            recovered = chat.call("chat_prepare_create", target)
            self.assertEqual(recovered["receipt"], first["receipt"])
            self.assertEqual(recovered["request_key"], first["request_key"])
            self.assertEqual(recovered["current"]["title"], "另一客户端已归档")
            self.assertEqual(len(submitted), 3)
            self.assertTrue(all(item == submitted[0] for item in submitted))
        self.assertEqual(changes, [])
        self.assertEqual(chat.scope, {})

    def test_persona_requires_its_own_capability_and_exact_owner(self):
        chat = QuickChat(self.args, lambda _: self.fail("Persona rebound the chat"))
        target = dict(owner_id="owner", character_id="a")
        owner = dict(owner_id="owner", profile_receipts=1)
        with patch("quick_chat.request", AsyncMock(return_value=owner)) as ipc:
            self.assertEqual(chat.call("persona_get", target), {"error":"persona_unavailable"})
            owner["persona_review"] = 1
            self.assertEqual(chat.call("persona_get", dict(target, owner_id="peer")), {"error":"stale_owner"})
            self.assertEqual(chat.call("persona_get", dict(target, conversation_id="other")), {"error":"invalid_request"})
            for change in ({"action":"auto"}, {"action":"accept", "candidate_id":"c"},
                           {"action":"pause", "paused":True, "expected_persona_version":1, "extra":False}):
                self.assertEqual(chat.call("persona_control", dict(target, change=change, request_key="k")),
                                 {"error":"invalid_request"})
            self.assertEqual({call.args[1] for call in ipc.await_args_list}, {"owner"})
        self.assertEqual(chat.scope, {})

    def test_native_edit_never_falls_back_to_old_core_write(self):
        chat = QuickChat(self.args, lambda _: self.fail("edit changed binding"))
        body = dict(owner_id="owner", character_id="a", profile={"display_name":"name"},
                    expected_version=1, request_key="edit")
        with patch("quick_chat.request", AsyncMock(side_effect=[
            RequestRejected("invalid_request"), dict(owner_id="owner", profile_receipts=1)
        ])) as ipc:
            self.assertEqual(chat.call("profile_edit",body), {"error":"lifecycle_unavailable"})
            self.assertEqual([call.args[1] for call in ipc.await_args_list], ["character_edit_active_receipted","owner"])

    def test_picker_uses_authoritative_character_actor_and_preserves_empty_page_cursor(self):
        chat = QuickChat(self.args, lambda _: None)
        target = dict(owner_id="owner", character_id="a")
        owner = dict(owner_id="owner", persona_review=1)
        character = dict(owner_id="owner", state="active", actor_id="role-actor")
        cursor = {"binding":"bound", "after":[0,0,"m",1]}
        page = {"items":[{"memory_type":"reflection"}], "next_cursor":cursor}
        with patch("quick_chat.request", AsyncMock(side_effect=[owner,character,page])) as ipc:
            self.assertEqual(chat.call("persona_memories", target), {"items":[], "next_cursor":cursor})
            self.assertEqual(ipc.await_args.kwargs, dict(**target, query={"subject_actor_id":"role-actor"}))
        with patch("quick_chat.request", AsyncMock(side_effect=[owner,character,{"items":[]}])) as ipc:
            chat.call("persona_sources", dict(target, memory_id="m", memory_version=2))
            self.assertEqual(ipc.await_args.kwargs, dict(**target, subject_actor_id="role-actor",
                                                        memory_id="m", memory_version=2))

    def test_profile_allowlist_without_binding(self):
        chat = QuickChat(self.args, lambda _: None)
        profile = dict(display_name="资料", description="简介", language="zh")
        body = dict(profile=profile, owner_id="owner", request_key="create-key")
        receipt = dict(profile, version=1, character_id="a", owner_id="owner", state="active", model_ref="private")
        current = dict(receipt, version=2, display_name="较新")
        with patch("quick_chat.request", AsyncMock(side_effect=[receipt, current])) as ipc:
            for item in (dict(body, conversation_id="unexpected"), dict(body, profile={"model_ref":"x"}),
                         dict(body, profile={"persona":"x"}), {"profile":profile}):
                self.assertEqual(chat.call("profile_create", item), {"error":"invalid_request"})
            ipc.assert_not_awaited()
            reply = chat.call("profile_create", body)
            self.assertEqual(reply["current"]["display_name"], "较新")
            self.assertEqual(reply["receipt"]["version"], 1)
            self.assertNotIn("model_ref", reply["current"])
            self.assertEqual(ipc.await_args_list[0].args[1], "character_create_receipted")
            self.assertEqual(ipc.await_args_list[0].kwargs, body)
            self.assertEqual(ipc.await_args_list[1].kwargs, {"character_id":"a"})
        self.assertEqual(chat.scope, {})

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

    def test_overview_requires_exact_binding_and_old_core_never_reads_content(self):
        chat = QuickChat(self.args, lambda _: None)
        body = dict(self.scope, owner_id="owner", stamp=[1, 1, 1], core_generation="core",
                    binding_generation=0)
        with patch("quick_chat.request", AsyncMock(return_value={"owner_id": "owner"})) as ipc:
            for item, reason in ((body, "stale_binding"), (body | {"allow": True}, "invalid_request"),
                                 (body | {"binding_generation": False}, "invalid_request")):
                self.assertEqual(chat.memory_call("memory_overview", item), {"error": reason})
            ipc.assert_not_awaited()
            chat.scope = self.scope
            self.assertEqual(chat.memory_call("memory_overview", body), {"error": "overview_unsupported"})
            self.assertEqual(chat.memory_call("memory_overview", body | {"owner_id": "peer"}),
                             {"error": "stale_owner"})
            self.assertEqual([call.args[1] for call in ipc.await_args_list], ["owner", "owner"])

    def test_overview_retires_old_results_even_when_rebound_to_the_same_scope(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        body = dict(self.scope, owner_id="owner", stamp=[1, 1, 1], core_generation="core",
                    binding_generation=0)
        entered, release = Event(), Event()

        async def fetch(_, method, **fields):
            if method == "owner":
                return {"owner_id": "owner", "memory_overview": 1}
            self.assertEqual(method, "memory_overview")
            self.assertNotIn("binding_generation", fields)
            entered.set()
            self.assertTrue(release.wait(3))
            return {"character": "该响应已过时"}

        with ThreadPoolExecutor(1) as pool, patch("quick_chat.request", fetch):
            read = pool.submit(chat.memory_call, "memory_overview", body)
            try:
                self.assertTrue(entered.wait(3))
                chat.retire_extraction({"character_id": "a", "conversation_id": "second"})
                chat.retire_extraction(self.scope)
            finally:
                release.set()
            self.assertEqual(read.result(), {"error": "stale_binding"})
            self.assertEqual(chat.memory_call("memory_overview", body), {"error": "stale_binding"})
            self.assertEqual(chat.memory_call("memory_overview", body | {"binding_generation": 2}),
                             {"character": "该响应已过时"})

    def test_memory_source_must_be_the_user_row_in_this_binding(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        body = dict(self.scope, binding_generation=0, seq=4, source_event_id="selected", allow=True)
        status = dict(self.active, history_seq=7)
        for rows in ([], [{"kind": "assistant", "source_event_id": "selected"}],
                     [{"kind": "user", "source_event_id": "other"}]):
            with patch("quick_chat.request", AsyncMock(side_effect=[status, {"items": rows}])) as ipc:
                self.assertEqual(chat.memory_call("memory_extract", body), {"error": "evidence_unavailable"})
                self.assertEqual(ipc.await_args.kwargs["cursor"],
                                 dict(conversation_id="first", after=3, as_of=4))
        with patch("quick_chat.request", AsyncMock()) as ipc:
            chat.generation += 1
            self.assertEqual(chat.memory_call("memory_extract", body), {"error": "stale_binding"})
            ipc.assert_not_awaited()

    def test_memory_read_does_not_hold_chat_lock_or_return_after_rebind(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        entered, release = Event(), Event()

        async def fetch(_, method, **fields):
            if method == "memory_search":
                entered.set()
                self.assertTrue(release.wait(3))
                return {"items": [{"content": "old role"}]}
            if method == "cancel":
                return {"accepted": True}
            return self.active

        with ThreadPoolExecutor(2) as pool, patch("quick_chat.request", fetch):
            read = pool.submit(chat.memory_call, "memory_search", dict(self.scope, binding_generation=0))
            self.assertTrue(entered.wait(3))
            self.assertTrue(chat.call("chat_cancel", dict(self.scope, operation="op"))["accepted"])
            chat.call("chat_bind", dict(self.scope, conversation_id="second"))
            release.set()
            self.assertEqual(read.result(), {"error": "stale_binding"})

    def test_rebind_retires_the_original_extraction_after_admission(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        entered, release, binding_checked = Event(), Event(), Event()
        cancellations = []
        async def fetch(_, method, **fields):
            if method == "conversation_history":
                return {"items":[{"kind":"user","source_event_id":"selected"}]}
            if method == "assisted_confirm":
                entered.set()
                self.assertTrue(release.wait(3))
                return {"status":"admitted"}
            if method == "assisted_cancel":
                cancellations.append(fields)
                return {"status":"cancelled"}
            if fields.get("conversation_id") == "second":
                binding_checked.set()
            return dict(self.active, owner_id="owner", history_seq=3)

        first = dict(self.scope, binding_generation=0, seq=2, source_event_id="selected", request_key="original")
        with ThreadPoolExecutor(2) as pool, patch("quick_chat.request", fetch):
            confirm = pool.submit(chat.memory_call, "assisted_confirm", first)
            self.assertTrue(entered.wait(3))
            rebind = pool.submit(chat.call, "chat_bind", dict(self.scope, conversation_id="second"))
            self.assertTrue(binding_checked.wait(3))
            release.set()
            confirm.result()
            self.assertEqual(rebind.result()["binding"]["conversation_id"], "second")
        self.assertEqual(cancellations, [dict(self.scope, owner_id="owner", request_key="original")])
        self.assertIsNone(chat.extraction_request)

    def test_older_host_keeps_chat_available_with_unreported_preview_mode(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        status = dict(self.active, number=1, current=None, history_seq=0)
        with patch("quick_chat.request", AsyncMock(return_value=status)):
            result = chat.call("chat_snapshot", self.scope)
        self.assertIsNone(result["context_mode"])
        self.assertIsNone(result["page"])
        self.assertEqual(result["page_error"], "history_unavailable")

    def test_history_watermark_and_prefix_read_are_scoped(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        current = {"operation": "next", "turn_id": "durable", "state": "running"}
        row = dict(kind="user", content="新一轮", seq=21, state=None, source_event_id="core-source", operation="next", turn_id="durable")
        stream = dict(generation="epoch", attempt="first", prefix={"text": "新", "cursor": 1})
        results = [{**self.active, "number": 1, "context_mode": "ordinary", "owner_id": "owner", "history_window": 1, "current": current, "version": 2, "basis_revision": ["epoch", 1, 3], "history_seq": 29},
                   {"items": [row], "as_of": 29, "lifecycle": 2, "permission": 3}, stream]
        with patch("quick_chat.request", AsyncMock(side_effect=results)) as ipc:
            result = chat.call("chat_snapshot", {**self.scope, "seq": 20, "operation": "old",
                                                "offset": 99, "epoch": "old-epoch"})
        self.assertEqual(result["page"]["items"], [row])
        self.assertEqual(result["high"], 29)
        self.assertEqual(result["stream"], stream)
        page, events = ipc.await_args_list[1:]
        self.assertEqual(page.args[1], "conversation_history_window")
        self.assertEqual(page.kwargs, {**self.scope, "owner_id": "owner", "cursor": None})
        self.assertEqual(events.args[1], "stream_prefix")
        self.assertEqual(events.kwargs, {**self.scope, "operation": "next", "turn_id": "durable"})

    def test_turn_memory_context_forwards_live_memory_flag_and_strips_internal_ids(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        route = {"service": "DeepSeek 官方", "model": "deepseek-flash", "endpoint": "https://api.deepseek.com/anthropic"}
        reply = {
            "operation": "op-1", "turn_id": "turn-1", "turn_state": "completed", "bound": True,
            "turn_mode": "live_memory", "memory_enabled": True, "route": route,
            "items": [{"memory_id": "internal-mem-id", "version": 1, "status": "current", "type": "fact",
                       "content": "工作日：周一", "sources": [{"conversation": 1, "message": 1}], "more_sources": False}],
        }
        with patch("quick_chat.request", AsyncMock(side_effect=[self.active, reply])):
            result = chat.memory_call("turn_memory_context",
                                      {**self.scope, "binding_generation": 0, "operation": "op-1", "turn_id": "turn-1"})
        self.assertTrue(result["memory_enabled"])
        self.assertEqual(result["turn_mode"], "live_memory")
        self.assertEqual(result["route"], route)
        self.assertEqual(result["items"], [{"version": 1, "status": "current", "type": "fact",
                                            "content": "工作日：周一", "sources": [{"conversation": 1, "message": 1}],
                                            "more_sources": False}])

    def test_manual_retry_checks_original_receipt_and_never_replays_on_timeout(self):
        from aetheria_m0.store import retry_key
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        status = dict(self.active, owner_id="owner", context_generation=2)
        body = dict(self.scope, retry_of="lost", binding_generation=0, owner_id="owner", context_generation=2)
        for state in ("completed", "running", "failed", "cancelled", None, "unknown"):
            receipt = dict(turn_state=state) if state else TimeoutError()
            with patch("quick_chat.request", AsyncMock(side_effect=[status, receipt, EOFError()])) as ipc:
                result = chat.call("chat_submit", body)
                self.assertEqual(ipc.await_args_list[1].kwargs, dict(self.scope, owner_id="owner",
                                 operation="lost", projection="send_receipt"))
                calls = [c for c in ipc.await_args_list if c.args[1] == "submit"]
                self.assertEqual(len(calls), int(state == "unknown"))
                if calls:
                    self.assertEqual(result, {"verify": retry_key("lost")})
                    self.assertEqual(calls[0].kwargs["operation"], retry_key("lost"))
        for change in (dict(owner_id="peer"), dict(binding_generation=3), dict(context_generation=1)):
            with patch("quick_chat.request", AsyncMock(return_value=status)) as ipc:
                self.assertEqual(chat.call("chat_submit", dict(body, **change)), {"error": "stale_binding"})
                self.assertEqual(ipc.await_count, 1)

    def test_unknown_survives_history_refresh_without_a_submit(self):
        chat = QuickChat(self.args, lambda _: None)
        chat.scope = self.scope
        snapshot = dict(self.active, number=1, owner_id="owner", history_seq=2, current=None,
                        history_window=1, version=2, basis_revision=["epoch", 1, 3])
        row = dict(kind="terminal", state="unknown", content="response_size_limit", seq=2)
        with patch("quick_chat.request", AsyncMock(side_effect=[snapshot, dict(items=[row], as_of=2, lifecycle=2, permission=3)])) as ipc:
            result = chat.call("chat_snapshot", self.scope)
            self.assertEqual(result["page"]["items"], [row])
            self.assertNotIn("submit", [c.args[1] for c in ipc.await_args_list])
