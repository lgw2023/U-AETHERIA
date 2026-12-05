"""Local llama transport fixtures. The synthetic process never loads real weights."""
import asyncio
from contextlib import suppress
import hashlib
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0 import local_model
from aetheria_m0.identity import Rejected


_SOURCE = "我晚上会去阳台给花浇水\n但只限周末。"
_SERVER = '''
import json, os, signal, sys, time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from socketserver import UnixStreamServer
root = Path(__file__).parent
sock = sys.argv[sys.argv.index("--host") + 1]
(root / "started").write_text(json.dumps([os.getpid(), sock, sys.argv[1:], "LLAMA_ARG_MODEL" in os.environ]))
if (root / "injected-socket").exists():
    signal.pause()
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass  # The Unix socket has no client IP address.
    def do_GET(self):
        self.respond({"status": "ok"})
    def do_POST(self):
        payload = self.rfile.read(int(self.headers["Content-Length"]))
        (root / "input").write_bytes(payload)
        self.respond({"choices":[{"message":{"role":"assistant", "content":"{}"}, "finish_reason":"stop"}]})
    def respond(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
UnixStreamServer(sock, Handler).serve_forever()
'''


class LocalModelTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        server = self.root / "synthetic-llama-server"
        server.write_text(f"#!{sys.executable}\n" + _SERVER, encoding="utf-8")
        server.chmod(0o700)
        model = self.root / "fixture.gguf"
        model.write_bytes(b"GGUF-synthetic")
        self.spec = {"model": "test-zh", "runtime_path": str(server), "model_path": str(model),
                     "runtime_sha256": hashlib.sha256(server.read_bytes()).hexdigest(),
                     "model_sha256": hashlib.sha256(model.read_bytes()).hexdigest()}
        self.config = self.root / "local-memory-model.json"
        self.config.write_text(json.dumps(self.spec))
        self.expected = local_model.binding(self.root)
        self.requests = []
        self.response = {"choices": [{"message": {"role": "assistant", "content": '{"结果":"候选"}'},
                                      "finish_reason": "stop"}]}
        self.responded = asyncio.Event()
        self.hold = asyncio.Event()
        self.hold.set()
        self.connections = []
        self.network_status = 200
        self.child_pid = None

    async def asyncTearDown(self):
        self.hold.set()
        if self.connections:
            await asyncio.gather(*self.connections)

    async def _started(self):
        async with asyncio.timeout(5):
            while not (self.root / "started").exists():
                await asyncio.sleep(.01)
        return json.loads((self.root / "started").read_text())

    async def _socketpair_connection(self, path, **options):
        # CI restrictions can disallow socket(AF_UNIX) + bind while allowing
        # socketpair. This exercises the actual HTTP reader/writer and supervisor.
        left, right = socket.socketpair()
        reader, writer = await asyncio.open_connection(sock=left, **options)
        peer_reader, peer_writer = await asyncio.open_connection(sock=right)

        async def serve():
            try:
                headers = await peer_reader.readuntil(b"\r\n\r\n")
            except asyncio.IncompleteReadError:
                peer_writer.close()
                return
            method, route, _ = headers.splitlines()[0].decode().split()
            size = next(int(h.split(b":")[1]) for h in headers.splitlines() if h.startswith(b"Content-Length:"))
            data = await peer_reader.readexactly(size)
            self.requests.append((method, route, data))
            if method == "GET":
                await self._started()
                status, result = 200, {"status": "ok"}
            else:
                self.responded.set()
                await self.hold.wait()
                status, result = self.network_status, self.response
            body = json.dumps(result).encode()
            peer_writer.write(f"HTTP/1.0 {status} fixture\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
            with suppress(BrokenPipeError, ConnectionResetError):
                await peer_writer.drain()
            peer_writer.close()

        self.connections.append(asyncio.create_task(serve()))
        return reader, writer

    def _inject_socketpair(self):
        (self.root / "injected-socket").touch()
        self.enterContext(patch("asyncio.open_unix_connection", self._socketpair_connection))
        self.enterContext(patch.object(local_model, "_peer_pid", lambda writer: self.child_pid))

    def record_pid(self, pid):
        self.child_pid = pid

    def infer(self, callback):
        return local_model.infer(self.root, self.expected, "核对原文", _SOURCE, callback, on_runtime=self.record_pid)

    async def assert_retired(self):
        pid, sock, *_ = await self._started()
        with self.assertRaises(ProcessLookupError):
            os.kill(pid, 0)
        self.assertFalse(Path(sock).parent.exists())

    async def test_private_socket_end_to_end(self):
        try:
            check = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except PermissionError:
            self.skipTest("host sandbox prohibits addressable AF_UNIX sockets")
        check.close()
        sent = []
        self.assertEqual(await self.infer(lambda: sent.append(True)), "{}")
        self.assertEqual(sent, [True])
        self.assertEqual(json.loads((self.root / "input").read_bytes())["messages"][1]["content"], _SOURCE)
        await self.assert_retired()

    async def test_sends_the_intact_message_after_admission(self):
        self._inject_socketpair()
        admitted = []

        def admit():
            self.assertEqual(self.requests, [("GET", "/health", b"")])
            admitted.append(True)

        with patch.dict(os.environ, {"LLAMA_ARG_MODEL": "should-never-be-inherited"}):
            self.assertEqual(await self.infer(admit), '{"结果":"候选"}')
        self.assertEqual(admitted, [True])
        self.assertEqual(self.requests[1][:2], ("POST", "/v1/chat/completions"))
        data = json.loads(self.requests[1][2])
        self.assertEqual(data["messages"], [{"role": "system", "content": "核对原文"},
                                            {"role": "user", "content": _SOURCE}])
        _, _, args, leaked = await self._started()
        self.assertIn("--offline", args)
        self.assertIn(self.spec["model_path"], args)
        self.assertFalse(leaked)
        await self.assert_retired()

    async def test_revoked_before_send(self):
        self._inject_socketpair()

        def revoke():
            raise Rejected("stale_binding")

        with self.assertRaisesRegex(Rejected, "stale_binding"):
            await self.infer(revoke)
        self.assertEqual(self.requests, [("GET", "/health", b"")])
        await self.assert_retired()

    async def test_cancel_while_waiting_for_result(self):
        self._inject_socketpair()
        self.hold.clear()
        calls = []
        task = asyncio.create_task(self.infer(lambda: calls.append(1)))
        await asyncio.wait_for(self.responded.wait(), timeout=5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(calls, [1])
        await self.assert_retired()

    async def test_refuses_unowned_peer_before_sending(self):
        self._inject_socketpair()
        with patch.object(local_model, "_peer_pid", return_value=os.getpid()):
            with self.assertRaisesRegex(Rejected, "local_model_changed"):
                await self.infer(lambda: self.fail("admission"))
        self.assertEqual(self.requests, [])

    async def test_actual_peer_pid_on_unix_socketpair(self):
        left, right = socket.socketpair()
        try:
            _, writer = await asyncio.open_connection(sock=left)
            self.assertEqual(local_model._peer_pid(writer), os.getpid())
            writer.close()
            await writer.wait_closed()
        finally:
            left.close()
            right.close()

    async def test_core_death_retires_its_child_without_resubmission(self):
        (self.root / "injected-socket").touch()
        core_fixture = """
import asyncio, sys
from pathlib import Path
from aetheria_m0 import local_model
async def loading(*args):
    await asyncio.Event().wait()
local_model._request = loading
state = Path(sys.argv[1])
asyncio.run(local_model.infer(state, local_model.binding(state), "instruction", "source",
                              lambda: (state / "sent").touch()))
"""
        core = await asyncio.create_subprocess_exec(sys.executable, "-B", "-c", core_fixture, str(self.root),
                                                   cwd=Path(local_model.__file__).resolve().parents[1])
        try:
            pid, sock, *_ = await self._started()
            core.kill()
            await core.wait()
            async with asyncio.timeout(5):
                while Path(sock).parent.exists():
                    await asyncio.sleep(.02)
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)
            self.assertFalse((self.root / "sent").exists())
        finally:
            if core.returncode is None:
                core.kill()
                await core.wait()

    async def test_result_timeout_does_not_resend(self):
        self._inject_socketpair()
        self.hold.clear()
        calls = []
        with patch.object(local_model, "_INFER_SECONDS", .15):
            with self.assertRaisesRegex(Rejected, "local_model_timeout"):
                await self.infer(lambda: calls.append(True))
        self.assertEqual(calls, [True])
        self.assertEqual([item[0] for item in self.requests], ["GET", "POST"])
        await self.assert_retired()

    async def test_hash_mismatch_refused_before_launch(self):
        self.spec["model_sha256"] = "a" * 64
        self.config.write_text(json.dumps(self.spec))
        self.expected = local_model.binding(self.root)
        with self.assertRaisesRegex(Rejected, "local_model_changed"):
            await self.infer(lambda: self.fail("admission"))
        self.assertFalse((self.root / "started").exists())

    async def test_changed_runtime_requires_new_review(self):
        runtime = Path(self.spec["runtime_path"])
        runtime.write_bytes(runtime.read_bytes() + b"\n")
        with self.assertRaisesRegex(Rejected, "local_model_changed"):
            await self.infer(lambda: self.fail("admission"))

    async def test_truncated_answer_never_used(self):
        self._inject_socketpair()
        self.response["choices"][0]["finish_reason"] = "length"
        with self.assertRaisesRegex(Rejected, "local_model_invalid_output"):
            await self.infer(lambda: None)
        await self.assert_retired()

    async def test_redirect_never_followed(self):
        self._inject_socketpair()
        self.network_status = 307
        with self.assertRaisesRegex(Rejected, "local_model_unavailable"):
            await self.infer(lambda: None)
        self.assertEqual([item[0] for item in self.requests], ["GET", "POST"])
        await self.assert_retired()

    def test_requires_configured_local_files(self):
        self.config.unlink()
        with self.assertRaisesRegex(Rejected, "local_model_unconfigured"):
            local_model.binding(self.root)
        for key, value in [("runtime_path", "remote"), ("endpoint", "https://invalid"),
                           ("model_sha256", "wrong"), ("model_path", 87)]:
            self.config.write_text(json.dumps({**self.spec, key: value}))
            with self.subTest(key=key), self.assertRaisesRegex(Rejected, "local_model_unavailable"):
                local_model.binding(self.root)


if __name__ == "__main__":
    unittest.main()
