"""Narrow IPC comparison using synthetic requests and real local sockets."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import secrets
import socket
import stat
import tempfile
import threading
import unittest

from wire import Reader, send


class IPCCandidates(unittest.TestCase):
    def test_unix_socket_private_endpoint_stream_and_eof(self):
        with tempfile.TemporaryDirectory(prefix="asp-", dir="/tmp") as temp:
            path = Path(temp) / "ipc"
            with socket.socket(socket.AF_UNIX) as server, socket.socket(socket.AF_UNIX) as client:
                server.bind(str(path))
                path.chmod(0o600)
                self.assertEqual(stat.S_IMODE(Path(temp).stat().st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                server.listen(1)
                client.settimeout(2)
                client.connect(str(path))
                peer, _ = server.accept()
                with peer, peer.makefile("wb") as output:
                    for seq in (1, 2):
                        send(output, {"sequence": seq})
                    peer.shutdown(socket.SHUT_WR)
                    reader = Reader(client.fileno())
                    self.assertEqual(reader.until(lambda f: f["sequence"] == 1)["sequence"], 1)
                    self.assertEqual(reader.until(lambda f: f["sequence"] == 2)["sequence"], 2)
                    with self.assertRaises(EOFError):
                        reader.receive_ready()
            with socket.socket(socket.AF_UNIX) as other, self.assertRaises(OSError):
                other.bind(str(path))

    def test_loopback_requires_token_and_reconnects(self):
        token = "Bearer " + secrets.token_urlsafe(32)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                if not secrets.compare_digest(self.headers.get("Authorization", "").encode(), token.encode()):
                    self.send_error(401)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson")
                self.end_headers()
                send(self.wfile, {"sequence": 1})
                send(self.wfile, {"sequence": 2})

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                address = server.server_address
                with socket.socket() as other, self.assertRaises(OSError):
                    other.bind(address)
                for headers, expected in (({}, 401), ({"Authorization": token}, 200),
                                          ({"Authorization": token}, 200)):
                    conn = HTTPConnection(*address, timeout=2)
                    try:
                        conn.request("GET", "/synthetic", headers=headers)
                        response = conn.getresponse()
                        self.assertEqual(response.status, expected)
                        if expected == 200:
                            self.assertEqual(response.read().splitlines(), [b'{"sequence":1}', b'{"sequence":2}'])
                    finally:
                        conn.close()
            finally:
                server.shutdown()
                thread.join()
