"""Loopback-only TLS 1.3 fixture; a single bounded JSON RPC frame per connection."""

import json
import socket
import socketserver
import ssl
import struct
import threading
import time
from contextlib import contextmanager

from authority import DENIED

LIMIT = 8192


def read_frame(stream):
    deadline = time.monotonic() + 1

    def exact(n):
        chunks = bytearray()
        while len(chunks) < n:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            stream.settimeout(remaining)
            part = stream.recv(n - len(chunks))
            if not part:
                raise EOFError
            chunks.extend(part)
        return bytes(chunks)

    (length,) = struct.unpack("!I", exact(4))
    if not 0 < length <= LIMIT:
        raise ValueError("size")
    return json.loads(exact(length))


def write_frame(stream, value):
    data = json.dumps(value).encode()
    if len(data) > LIMIT:
        raise ValueError("size")
    stream.sendall(struct.pack("!I", len(data)) + data)


class Listener(socketserver.TCPServer):
    request_queue_size = 8

    def __init__(self, authority, cert, key, client_ca, address="127.0.0.1"):
        if address == "::1":
            self.address_family = socket.AF_INET6
        elif address != "127.0.0.1":
            raise ValueError("fixture is loopback only")
        self.authority = authority
        self.tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.tls.minimum_version = ssl.TLSVersion.TLSv1_3
        self.tls.load_cert_chain(cert, key)
        self.tls.load_verify_locations(cafile=str(client_ca))
        self.tls.verify_mode = ssl.CERT_OPTIONAL
        self.tls.num_tickets = 0
        super().__init__((address, 0), Handler)


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(1)
        try:
            with self.server.tls.wrap_socket(self.request, server_side=True) as stream:
                peer = stream.getpeercert(binary_form=True)
                try:
                    req = read_frame(stream)
                    body = req["body"]
                    if not isinstance(body, dict) or not all(
                        isinstance(v, str) for v in body.values()
                    ):
                        raise ValueError("shape")
                    result = self.server.authority.rpc(
                        req["route"],
                        body,
                        ssl.DER_cert_to_PEM_cert(peer) if peer else None,
                    )
                except (ValueError, KeyError, TypeError, RecursionError):
                    result = DENIED
                write_frame(stream, result)
        except (OSError, EOFError):
            pass


@contextmanager
def listening(server):
    with server:
        worker = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.01}
        )
        worker.start()
        try:
            yield server.server_address[:2]
        finally:
            server.shutdown()
            worker.join()


def call(endpoint, dns, root, route, body, identity=None):
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.minimum_version = ssl.TLSVersion.TLSv1_3
    tls.hostname_checks_common_name = False
    tls.load_verify_locations(cafile=str(root))
    if identity:
        tls.load_cert_chain(*identity)
    with socket.create_connection(endpoint, timeout=2) as sock:
        with tls.wrap_socket(sock, server_hostname=dns) as stream:
            write_frame(stream, {"route": route, "body": body})
            return read_frame(stream)
