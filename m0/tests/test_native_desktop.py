import asyncio
import os
import socket
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.desktop import project
from aetheria_m0.wire import receive, send


class DesktopChannel(unittest.IsolatedAsyncioTestCase):
    async def test_restarted_core_rejects_previous_reply_and_wrong_parent(self):
        core = SimpleNamespace(active=None, generation="a"*32, proactive=SimpleNamespace(presence=None, desktop=None))
        parent, child = socket.socketpair()
        reader, writer = await asyncio.open_unix_connection(sock=parent)
        with patch("aetheria_m0.core.diagnostic") as log:
            task = asyncio.create_task(project(core, child.detach(), os.getpid()))
            try:
                frame = await asyncio.wait_for(receive(reader), 1)
                self.assertIsNone(frame["packet"])
                await send(writer, dict(nonce="stale", pid=0))
                await send(writer, dict(nonce=frame["nonce"], pid=os.getpid(), frames=1, visible=True,
                                        desktop=True, poolPeak=0))
                fresh = await asyncio.wait_for(receive(reader), 2)
                self.assertTrue(fresh["heartbeat"])
                self.assertNotEqual(frame["nonce"], fresh["nonce"])
                await send(writer, dict(nonce=fresh["nonce"], pid=0))
                await asyncio.wait_for(task, 1)
                log.assert_called_once_with("desktop_disconnected")
            finally:
                writer.close()
                await writer.wait_closed()
                task.cancel()


class ProductDefaults(unittest.TestCase):
    def test_switches_and_explicit_rollback(self):
        from aetheria_m0.entry import FLAGS, configure
        with patch.dict(os.environ, {}, clear=True):
            configure()
            self.assertEqual(len(FLAGS), 5)
            self.assertTrue(all(os.getenv("AETHERIA_"+k) == "1" for k in FLAGS))
            os.environ["AETHERIA_SCHEMA_V2"] = "0"
            configure()
            self.assertEqual(os.environ["AETHERIA_SCHEMA_V2"], "0")
            self.assertNotIn("AETHERIA_DEV_CONTINUOUS", os.environ)

    def test_transient_key_cannot_follow_service_changes(self):
        from aetheria_m0.credential_binding import available
        with patch.dict(os.environ, {"AETHERIA_SESSION_BYOK": "1", "AETHERIA_DIALOGUE_KEY": "fixture"}, clear=True):
            route = dict(endpoint="https://api.deepseek.com/anthropic", provider="deepseek-official",
                         credential_ref="AETHERIA_DIALOGUE_KEY")
            self.assertTrue(available(route))
            self.assertFalse(available(dict(route, endpoint="https://other.invalid")))


class FirstRun(unittest.IsolatedAsyncioTestCase):
    async def test_only_review_then_apply_for_new_profiles(self):
        from aetheria_m0.desktop import first_route
        from aetheria_m0.service_settings import document
        from unittest.mock import AsyncMock
        owner = dict(owner_id="a", host_id="b")
        fresh = dict(disk={}, disk_changed=False, revision="0.unconfigured", natural_chat_available=True)
        peer = AsyncMock()
        peer.call.side_effect = [owner, fresh, dict(review=dict(credential_available=True), request_key="review"), {}]
        await first_route(peer)
        calls = [c.args for c in peer.call.call_args_list]
        self.assertEqual([c[0] for c in calls], ["owner", "service_status", "service_review", "service_apply"])
        self.assertEqual(calls[-1][1]["review_key"], "review")
        _, route = document(calls[-1][1]["draft"])
        self.assertEqual(route.public["reply_schema"], "natural_chat_v1")
        peer.call.reset_mock()
        peer.call.side_effect = [owner, dict(fresh, revision="1.changed")]
        await first_route(peer)
        self.assertEqual(peer.call.call_count, 2)
