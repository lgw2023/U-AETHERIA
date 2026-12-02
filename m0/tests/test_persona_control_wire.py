"""Exact private error disclosure at the real Peer NDJSON boundary."""
import asyncio
import json
import unittest

from aetheria_m0.wire import Peer, ProtocolError, PUBLIC_ERRORS


class ReplyWriter:
    """In-memory transport only: Peer.call/read/send/receive remain real."""
    def __init__(self, reader, reply):
        self.reader = reader
        self.reply = reply
        self.requests = []

    def write(self, data):
        request = json.loads(data)
        self.requests.append(request)
        frame = {"id": request["id"], **self.reply}
        self.reader.feed_data(json.dumps(frame).encode() + b"\n")

    async def drain(self):
        pass

    def close(self):
        self.reader.feed_eof()


class PersonaControlWireTests(unittest.IsolatedAsyncioTestCase):
    async def exchange(self, method, reply, *, sdk=False):
        reader = asyncio.StreamReader()
        writer = ReplyWriter(reader, reply)
        peer = Peer(reader, writer)
        try:
            return await peer.call(method, sdk=sdk)
        finally:
            await peer.close()
            self.assertEqual(len(writer.requests), 1)
            self.assertEqual(writer.requests[0]["method"], method)
            self.assertEqual("jsonrpc" in writer.requests[0], sdk)

    async def reject(self, method, error, expected, *, sdk=False):
        with self.assertRaises(ProtocolError) as caught:
            await self.exchange(method, {"error": error}, sdk=sdk)
        self.assertEqual(str(caught.exception), expected)

    async def test_guarded_private_permission_error_is_exact(self):
        self.assertNotIn("persona_permission_changed", PUBLIC_ERRORS)
        await self.reject("persona_control_guarded", "persona_permission_changed", "persona_permission_changed")

    async def test_other_private_methods_remain_filtered(self):
        for method in ("persona_control", "persona_control_stamp", "persona_control_outcome", "memory_review_guarded", "submit", "owner"):
            with self.subTest(method=method):
                await self.reject(method, "persona_permission_changed", "request_rejected")

    async def test_sdk_channel_remains_filtered(self):
        await self.reject("persona_control_guarded", "persona_permission_changed", "request_rejected", sdk=True)

    async def test_unknown_and_malformed_errors_remain_filtered(self):
        for error in ("persona_permission_changed: detail", "PERSONA_PERMISSION_CHANGED", None,
                      {"code": "persona_permission_changed"}, ["persona_permission_changed"]):
            with self.subTest(error=error):
                await self.reject("persona_control_guarded", error, "request_rejected")

    async def test_existing_public_errors_unchanged(self):
        for sdk in (False, True):
            for error in ("archived", "version_conflict", "id_conflict", "persistence_failed"):
                with self.subTest(sdk=sdk, error=error):
                    await self.reject("persona_control_guarded", error, error, sdk=sdk)

    async def test_success_envelope_unchanged(self):
        result = {"status": "accepted", "version": 2}
        self.assertEqual(await self.exchange("persona_control_guarded", {"result": result}), result)


if __name__ == "__main__":
    unittest.main()
