import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from aetheria_m0 import discovery_credentials as cfg, memory_api
from aetheria_m0.identity import Rejected


class MemoryAPITests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.state = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, {"huawei_dashscope": "fixture-bailian",
                                                   "OPENAI_API_KEY": "fixture-openai"}, clear=True))

    def test_binds_only_official_recipient_and_its_credential(self):
        plan = memory_api.binding(self.state)
        self.assertEqual((plan["provider"], plan["model"]), ("openai", "deepseek-flash"))
        config = self.state / "memory-api.json"
        config.write_text('{"provider":"openai"}')
        plan = memory_api.binding(self.state)
        self.assertEqual((plan["messages_url"], plan["credential_ref"]),
                         ("https://api.openai.com/v1/responses", "OPENAI_API_KEY"))
        config.write_text('{"provider":"openai","messages_url":"http://127.0.0.1/"}')
        with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
            memory_api.binding(self.state)
        config.write_text('{"provider":"openai"}')
        del os.environ["OPENAI_API_KEY"]
        with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
            memory_api.binding(self.state)

    def connection(self, response):
        reader = asyncio.StreamReader()
        reader.feed_data(response)
        reader.feed_eof()
        writer = Mock()
        writer.drain = AsyncMock()
        opener = AsyncMock(return_value=(reader, writer))
        self.enterContext(patch.object(asyncio, "open_connection", opener))
        return writer, opener

    async def test_openai_projection_and_chunked_response(self):
        (self.state / "memory-api.json").write_text('{"provider":"openai"}')
        plan = memory_api.binding(self.state)
        data = json.dumps(dict(status="completed", model="deepseek-flash", store=False, reasoning={"effort":"low"}, output=[
            dict(type="reasoning"), dict(type="message", role="assistant", content=[
                dict(type="output_text", text='{"kind":"no_candidate"}')])])).encode()
        writer, opener = self.connection(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n"
                                         + f"{len(data):x}\r\n".encode() + data + b"\r\n0\r\n\r\n")
        result = await memory_api.infer(plan, "固定指令", "合成原文", writer.write.assert_not_called)
        self.assertEqual(result, '{"kind":"no_candidate"}')
        opener.assert_awaited_once()
        header, body = writer.write.call_args.args[0].split(b"\r\n\r\n", 1)
        self.assertIn(b"Authorization: Bearer fixture-openai", header)
        self.assertNotIn(b"fixture-bailian", header)
        request = json.loads(body)
        self.assertEqual(request["model"], "deepseek-flash")
        self.assertEqual(request["reasoning"], {"effort": "low"})
        self.assertFalse(request["store"])
        self.assertEqual(request["input"], [{"role": "system", "content": "固定指令"},
                                           {"role": "user", "content": "合成原文"}])
        writer.close.assert_called_once()

    async def test_managed_transport_uses_only_the_exact_handoff(self):
        scope = {"owner_id":uuid4().hex, "host_id":uuid4().hex}
        revision, generation = uuid4().hex, uuid4().hex
        target = cfg.target(scope, "openai")
        row = dict(revision=revision, generation=generation, target=target, model="deepseek-flash", state="present")
        for name, value in ((cfg.CONFIG, cfg.config_for(row)), (cfg.MANAGED, row)):
            path = self.state / name
            path.write_text(json.dumps(value))
            path.chmod(0o600)
        key = "fixture-managed-openai"
        with patch.object(memory_api, "_scope", scope), patch.object(memory_api, "_managed", {
                "target":target, "revision":revision, "generation":generation, "key":key}):
            binding = memory_api.binding(self.state)
            writer, opener = self.connection(b"")
            with self.assertRaisesRegex(Rejected, "authorization_changed"):
                await memory_api.infer(binding, "instructions", "synthetic source",
                                       Mock(side_effect=Rejected("authorization_changed")))
            writer.write.assert_not_called()
            opener.reset_mock()
            with patch.object(memory_api, "_managed", None):
                with self.assertRaisesRegex(Rejected, "memory_api_unconfigured"):
                    await memory_api.infer(binding, "instructions", "synthetic source", Mock())
            opener.assert_not_called()
            response = dict(status="completed", model="deepseek-flash", store=False, reasoning={"effort":"low"}, output=[dict(type="message", role="assistant",
                content=[dict(type="output_text", text='{"kind":"no_candidate"}')])])
            body = json.dumps(response).encode()
            writer, _ = self.connection(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + body)
            self.assertEqual(await memory_api.infer(binding, "instructions", "synthetic source", Mock()), '{"kind":"no_candidate"}')
            head, raw = writer.write.call_args.args[0].split(b"\r\n\r\n", 1)
            self.assertIn(b"Authorization: Bearer fixture-managed-openai", head)
            self.assertNotIn(b"Authorization: Bearer fixture-openai", head)
            self.assertEqual(json.loads(raw)["input"][-1]["content"], "synthetic source")

    async def test_discovery_requires_matching_response_identity_effort_and_storage(self):
        plan = memory_api.binding(self.state)
        for change in ({"model": "different"}, {"reasoning": {"effort": "high"}}, {"reasoning": {}}, {"store": True}, {"model": None}):
            response = dict(model=plan["model"], reasoning={"effort": "low"}, store=False, status="completed",
                            output=[dict(type="message", role="assistant", content=[dict(type="output_text", text="{}")])])
            self.connection(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n" + json.dumps(response | change).encode())
            with self.assertRaisesRegex(Rejected, "memory_api_invalid_output"):
                await memory_api.infer(plan, "instruction", "source", lambda: None)

    async def test_revoked_after_connect_sends_nothing(self):
        plan = memory_api.binding(self.state)
        writer, _ = self.connection(b"")
        def revoked():
            raise Rejected("revoked")
        with self.assertRaisesRegex(Rejected, "revoked"):
            await memory_api.infer(plan, "固定指令", "合成原文", revoked)
        writer.write.assert_not_called()
        writer.close.assert_called_once()

    async def test_redirect_is_not_followed_or_retried(self):
        plan = memory_api.binding(self.state)
        writer, opener = self.connection(b"HTTP/1.1 307 Redirect\r\nLocation: https://example.test/\r\n\r\n")
        with self.assertRaisesRegex(Rejected, "memory_api_unavailable"):
            await memory_api.infer(plan, "固定指令", "合成原文", lambda: None)
        opener.assert_awaited_once()
        writer.write.assert_called_once()

    def test_truncated_or_tool_response_is_rejected(self):
        with self.assertRaises(ValueError):
            memory_api.result_text("dashscope", {"choices": [{"finish_reason": "length", "message": {
                "role": "assistant", "content": "{}"}}]})
        with self.assertRaises(ValueError):
            memory_api.result_text("openai", {"status": "incomplete", "output": []})
