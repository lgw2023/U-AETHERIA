"""Offline transport contracts. Only synthetic loopback hosts are used."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, Mock, patch

from aetheria_m0 import memory_api
from aetheria_m0.gateway_transport import current_transport, response, stream_text
from aetheria_m0.identity import Rejected
from aetheria_m0.model_gateway import ModelGateway
from m0.tests.provider import provider


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway = ModelGateway()
        self.addAsyncCleanup(self.gateway.close)

    async def test_cancel_is_attempt_local(self):
        started = asyncio.Event()
        release = asyncio.Event()

        async def held():
            started.set()
            await release.wait()
            return 7

        chat = asyncio.create_task(self.gateway.run("chat", held))
        await started.wait()
        for attempt in ("proactive", "memory_extract"):
            started.clear()
            other = asyncio.create_task(self.gateway.run(attempt, held))
            await started.wait()
            with self.assertRaises(Rejected):
                await self.gateway.run(attempt, held)
            self.assertFalse(self.gateway.cancel("stale"))
            self.assertTrue(self.gateway.cancel(attempt))
            with self.assertRaises(Rejected):
                await other
            self.assertFalse(chat.done())
        release.set()
        self.assertEqual(await chat, 7)
        self.assertFalse(self.gateway.cancel("chat"))

    async def test_reuse_fencing_and_no_retry(self):
        connections, requests, admitted = [], [], []
        replies = [
            b"Content-Length: 2\r\n\r\nok",
            b"Transfer-Encoding: chunked\r\n\r\n2\r\nok\r\n0\r\n\r\n",
            b"Content-Length: 5\r\n\r\nno",
        ]

        async def peer(reader, writer):
            connections.append(writer)
            try:
                while replies:
                    await reader.readuntil(b"\r\n\r\n")
                    requests.append(await reader.readexactly(2))
                    writer.write(b"HTTP/1.1 200 OK\r\n" + replies.pop(0))
                    await writer.drain()
            except asyncio.IncompleteReadError:
                pass
            finally:
                writer.close()

        async with asyncio.timeout(4), await asyncio.start_server(peer, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            url = f"http://127.0.0.1:{port}/v1/messages"
            async def post(tag, check=lambda: admitted.append(1)):
                return await self.gateway.transport.post(url, tag, {}, b"{}", check, 128)
            def denied():
                raise Rejected("invalidated")
            with self.assertRaises(Rejected):
                await post("a", denied)
            for _ in range(2):
                self.assertEqual(await post("a"), b"ok")
            self.assertEqual(len(connections), 2)
            with self.assertRaises((EOFError, ValueError)):
                await post("b")
            self.assertEqual(len(connections), 3)
            self.assertEqual(len(admitted), 3)
            self.assertEqual(requests, [b"{}"]*3)
            await self.gateway.close()

    async def test_flash_greeting_preserves_public_budget_and_send_guard(self):
        with provider() as endpoint, patch.dict(os.environ, {"TEST_DIALOGUE": endpoint.key}):
            binding = dict(purpose="scheduled_check_in", model="deepseek-flash", max_tokens=128,
                           credential_target={"credential_ref": "TEST_DIALOGUE"},
                           messages_url=f"http://127.0.0.1:{endpoint.server_port}/v1/messages")
            guard = Mock()
            await self.gateway.messages("once", binding, "greet", "ordinary", guard)
            guard.assert_called_once_with()
            self.assertEqual(len(endpoint.requests), 1)
            body = endpoint.requests[0]
            self.assertEqual(body["thinking"], {"type": "disabled"})
            self.assertEqual(body["max_tokens"], 128)
            self.assertNotIn("output_config", body)
            binding["purpose"] = "memory_extraction"
            await self.gateway.messages("other", binding, "extract", "ordinary", guard)
            self.assertNotIn("thinking", endpoint.requests[1])

    async def test_model_policy_precedes_credential_and_transport(self):
        from aetheria_m0 import batch_fidelity, evolution_contract, discovery_credentials, adapters
        for model in (evolution_contract.MODEL, batch_fidelity.MODEL, adapters.DSH_MODEL):
            self.assertEqual(model, "deepseek-flash")
        for key in ("model", "review_model", "evolution_model"):
            with self.assertRaisesRegex(Rejected, "authorization_changed"):
                await self.gateway.messages("probe", {"model": "deepseek-flash", key: "unapproved"},
                                            "untrusted", "", self.fail)
        for provider in discovery_credentials.PROVIDERS:
            self.assertEqual(discovery_credentials.model_for(provider), "deepseek-flash")
            with self.assertRaises(ValueError):
                discovery_credentials.model_for(provider, "unapproved")

    async def test_no_partial_or_tool_output(self):
        with provider() as endpoint:
            for text in ("ordinary", "a7-fixture-disconnect", "tool:bad"):
                raw = await self.gateway.transport.post(
                    f"http://127.0.0.1:{endpoint.server_port}/v1/messages", "a",
                    {"x-api-key": endpoint.key},
                    json.dumps(dict(model="deepseek-flash", messages=[dict(role="user", content=text)])).encode(),
                    lambda: None, 65536)
                if text == "ordinary":
                    self.assertEqual(stream_text(raw), "synthetic reply")
                else:
                    with self.assertRaises(ValueError):
                        stream_text(raw)

    async def test_reject_redirect_ambiguous_framing_and_overflow(self):
        for raw in (b"302 Found\r\nLocation: http://invalid.local",
                    b"200 OK\r\nContent-Length: 0\r\nTransfer-Encoding: chunked",
                    b"200 OK\r\nContent-Length: 0\r\nContent-Length: 0",
                    b"200 OK\r\nContent-Length: 129",
                    b"200 OK\r\nTransfer-Encoding: chunked\r\n\r\n81"):
            reader = asyncio.StreamReader()
            reader.feed_data(b"HTTP/1.1 " + raw + b"\r\n\r\n")
            reader.feed_eof()
            with self.assertRaises((OSError, ValueError)):
                await response(reader, 128)

    async def test_api_uses_task_transport_and_original_result_contract(self):
        plan = dict(provider="openai", model="deepseek-flash", messages_url="https://api.openai.com/v1/responses",
                    credential_ref="FIXTURE_ONLY", max_tokens=4096)
        for store in (False, True):
            data = json.dumps(dict(model=plan["model"], store=store, status="completed", reasoning={"effort":"low"},
                                   output=[dict(type="message", role="assistant",
                                                content=[dict(type="output_text", text="ok")])])).encode()
            reader = asyncio.StreamReader()
            reader.feed_data(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + data)
            reader.feed_eof()
            writer = Mock()
            writer.drain = AsyncMock()
            order = []
            writer.write.side_effect = lambda _: order.append("write")
            def check():
                self.assertIs(current_transport.get(), self.gateway.transport)
                order.append("check")
            with patch.dict(os.environ, FIXTURE_ONLY="synthetic"), patch.object(
                    asyncio, "open_connection", return_value=(reader, writer)) as connect:
                task = self.gateway.run("discovery", lambda: memory_api.infer(plan, "instruction", "source", check))
                if store:
                    with self.assertRaisesRegex(Rejected, "memory_api_invalid_output"):
                        await task
                else:
                    self.assertEqual(await task, "ok")
                connect.assert_awaited_once()
            self.assertEqual(order, ["check", "write"])
            self.assertIsNone(current_transport.get())
            self.assertEqual(json.loads(writer.write.call_args.args[0].split(b"\r\n\r\n", 1)[1]),
                             memory_api.payload(plan, "instruction", "source"))

    async def test_shutdown_joins_and_refuses_new_work(self):
        entered = asyncio.Event()
        async def waiting():
            entered.set()
            await asyncio.Event().wait()
        pending = asyncio.create_task(self.gateway.run("one", waiting))
        await entered.wait()
        await self.gateway.close()
        with self.assertRaises(Rejected):
            await pending
        with self.assertRaises(Rejected):
            await self.gateway.run("two", waiting)
        self.assertFalse(self.gateway.pending or self.gateway.cancellations)
