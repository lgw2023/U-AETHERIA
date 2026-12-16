"""Minimal dependency-free RFC 6455 WebSocket client for the DashScope adapter.

Only stdlib modules are used. Automated tests exercise framing helpers and an
injected fake WebSocket offline and never open live sockets. V04's live WSS/TLS
path completed one independent single run on 2026-12-16 macOS arm64 (see the
sanitized summary in README.md); that single sample is not a stability,
performance, or other-network-environment guarantee. V05 reuses the same
client/strict TLS path. On 2026-12-16 V05 Beijing live attempts were blocked at
the handshake by HTTP 401 InvalidApiKey before any audio upload; V05 real
transcription/CER/latency remain unverified. Failed handshakes retain only a
legal structured integer status (100..599, else None) and fixed sanitized
messages; raw response bodies/headers/reason text/URLs/exceptions are hidden.
"""

from __future__ import annotations

import base64
from collections import deque
import hashlib
import os
import select
import socket
import ssl
import struct
import time
from typing import Deque, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_MAX_HEADER_BYTES = 64 * 1024
_MAX_FRAME_BYTES = 8 * 1024 * 1024


class WebSocketError(RuntimeError):
    """Protocol or transport error without credential material."""


class WebSocketClosedError(WebSocketError):
    """Connection closed locally or by the peer."""


class WebSocketHandshakeError(WebSocketError):
    """Opening WebSocket handshake failed.

    ``http_status`` is the only structured detail retained from a failed HTTP
    upgrade: a legal integer status (100..599) or None. Response reason text,
    body, headers, request URL, and raw exception messages are never included.
    """

    def __init__(self, message: str, *, http_status: Optional[int] = None) -> None:
        super().__init__(message)
        if (
            isinstance(http_status, int)
            and not isinstance(http_status, bool)
            and 100 <= http_status <= 599
        ):
            self.http_status: Optional[int] = http_status
        else:
            self.http_status = None


class WebSocketConnectionError(WebSocketError):
    """TCP/TLS connection failure classified as ``tls`` or ``connection``."""

    def __init__(self, message: str, *, kind: str = "connection") -> None:
        super().__init__(message)
        self.kind = kind if kind in ("tls", "connection") else "connection"


def encode_client_frame(
    payload: bytes,
    *,
    opcode: int = 0x1,
    mask_key: Optional[bytes] = None,
    fin: bool = True,
) -> bytes:
    """Encode one masked client-to-server WebSocket frame."""

    if not isinstance(payload, (bytes, bytearray, memoryview)):
        raise TypeError("payload must be bytes-like")
    data = bytes(payload)
    if opcode not in (0x0, 0x1, 0x2, 0x8, 0x9, 0xA):
        raise ValueError("invalid WebSocket opcode")
    if mask_key is None:
        mask_key = os.urandom(4)
    if not isinstance(mask_key, (bytes, bytearray)) or len(mask_key) != 4:
        raise ValueError("mask_key must be 4 bytes")
    first = (0x80 if fin else 0x00) | (opcode & 0x0F)
    length = len(data)
    if length <= 125:
        header = bytes([first, 0x80 | length])
    elif length <= 0xFFFF:
        header = bytes([first, 0x80 | 126]) + struct.pack("!H", length)
    else:
        header = bytes([first, 0x80 | 127]) + struct.pack("!Q", length)
    masked = bytes(byte ^ mask_key[index % 4] for index, byte in enumerate(data))
    return header + bytes(mask_key) + masked


def decode_server_frames(buffer: bytearray) -> List[Tuple[bool, int, bytes]]:
    """Consume complete unmasked server frames from ``buffer``.

    Returns ``(fin, opcode, payload)`` tuples. Incomplete trailing frame bytes
    remain in ``buffer`` for the next call.
    """

    frames: List[Tuple[bool, int, bytes]] = []
    while True:
        if len(buffer) < 2:
            break
        first, second = buffer[0], buffer[1]
        fin = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        if masked:
            raise WebSocketError("server frames must not be masked")
        length = second & 0x7F
        offset = 2
        if length == 126:
            if len(buffer) < 4:
                break
            length = struct.unpack("!H", bytes(buffer[2:4]))[0]
            offset = 4
        elif length == 127:
            if len(buffer) < 10:
                break
            length = struct.unpack("!Q", bytes(buffer[2:10]))[0]
            offset = 10
        if length > _MAX_FRAME_BYTES:
            raise WebSocketError("server frame exceeds maximum size")
        if len(buffer) < offset + length:
            break
        payload = bytes(buffer[offset : offset + length])
        del buffer[: offset + length]
        frames.append((fin, opcode, payload))
    return frames


class StdlibWebSocket:
    """Small blocking-socket/select WebSocket client used by the real adapter."""

    def __init__(self, sock: socket.socket, initial_buffer: bytes = b"") -> None:
        self._sock = sock
        self._buffer = bytearray(initial_buffer)
        self._frames: Deque[Tuple[bool, int, bytes]] = deque()
        self._closed = False
        self._socket_closed = False
        self._fragment_opcode: Optional[int] = None
        self._fragment_parts: List[bytes] = []

    @classmethod
    def connect(
        cls, url: str, headers: Optional[Dict[str, str]] = None, *, timeout: float = 10.0
    ) -> "StdlibWebSocket":
        parts = urlsplit(url)
        if parts.scheme not in ("wss", "ws"):
            raise WebSocketError("WebSocket URL must use ws:// or wss://")
        host = parts.hostname
        if not host:
            raise WebSocketError("WebSocket URL is missing a host")
        port = parts.port or (443 if parts.scheme == "wss" else 80)
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"

        safe_headers: Dict[str, str] = {}
        for name, value in (headers or {}).items():
            if not isinstance(name, str) or not isinstance(value, str):
                raise WebSocketError("invalid WebSocket header")
            if not name or any(ch in name + value for ch in "\r\n") or ":" in name:
                raise WebSocketError("invalid WebSocket header")
            safe_headers[name] = value

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_header = host if port in (80, 443) else f"{host}:{port}"
        lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host_header}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        ]
        for name, value in safe_headers.items():
            lines.append(f"{name}: {value}")
        request = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii")

        raw_sock: Optional[socket.socket] = None
        try:
            raw_sock = socket.create_connection((host, port), timeout=timeout)
            if parts.scheme == "wss":
                context = ssl.create_default_context()
                raw_sock = context.wrap_socket(raw_sock, server_hostname=host)
            raw_sock.settimeout(timeout)
            raw_sock.sendall(request)
            response = bytearray()
            while b"\r\n\r\n" not in response:
                chunk = raw_sock.recv(4096)
                if not chunk:
                    raise WebSocketHandshakeError("WebSocket handshake closed early")
                response.extend(chunk)
                if len(response) > _MAX_HEADER_BYTES:
                    raise WebSocketHandshakeError("WebSocket handshake response too large")
            header_bytes, _, remainder = bytes(response).partition(b"\r\n\r\n")
            header_text = header_bytes.decode("iso-8859-1")
            header_lines = header_text.split("\r\n")
            status_parts = header_lines[0].split(" ", 2)
            status_text = status_parts[1] if len(status_parts) > 1 else ""
            status = int(status_text) if status_text.isdigit() else 0
            if status != 101:
                valid_status = status if 100 <= status <= 599 else None
                raise WebSocketHandshakeError(
                    "WebSocket handshake failed", http_status=valid_status
                )
            response_headers: Dict[str, str] = {}
            for line in header_lines[1:]:
                if ":" not in line:
                    continue
                name, value = line.split(":", 1)
                response_headers[name.strip().lower()] = value.strip()
            expected_accept = base64.b64encode(
                hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            if response_headers.get("sec-websocket-accept") != expected_accept:
                raise WebSocketHandshakeError("WebSocket accept header mismatch")
            if response_headers.get("upgrade", "").lower() != "websocket":
                raise WebSocketHandshakeError("WebSocket upgrade header missing")
            # Non-blocking reads prevent a partial TLS record or data
            # buffered inside the SSL layer from blocking timeout=0 polling.
            raw_sock.setblocking(False)
            return cls(raw_sock, remainder)
        except WebSocketError:
            if raw_sock is not None:
                try:
                    raw_sock.close()
                except OSError:
                    pass
            raise
        except ssl.SSLError:
            if raw_sock is not None:
                try:
                    raw_sock.close()
                except OSError:
                    pass
            raise WebSocketConnectionError(
                "WebSocket TLS connection failed", kind="tls"
            ) from None
        except Exception:
            if raw_sock is not None:
                try:
                    raw_sock.close()
                except OSError:
                    pass
            # Never include exception text, request headers/credentials, URL,
            # server response, or packet content in the error text.
            raise WebSocketConnectionError(
                "WebSocket connection failed", kind="connection"
            ) from None

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            raise WebSocketClosedError("WebSocket is closed")
        frame = encode_client_frame(payload, opcode=opcode)
        try:
            self._sock.sendall(frame)
        except OSError:
            # A failed send leaves the stream unusable: close the underlying
            # socket as well as marking the client closed.
            self._shutdown_socket(send_close=False)
            raise WebSocketClosedError("WebSocket send failed") from None

    def send_text(self, text: str) -> None:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        self._send_frame(0x1, text.encode("utf-8"))

    def _shutdown_socket(
        self, *, send_close: bool, code: int = 1000, reason: str = ""
    ) -> None:
        if self._socket_closed:
            self._closed = True
            return
        if send_close and not self._closed:
            payload = struct.pack("!H", code) + reason.encode("utf-8")[:123]
            try:
                self._sock.sendall(encode_client_frame(payload, opcode=0x8))
            except OSError:
                pass
        self._closed = True
        self._socket_closed = True
        try:
            self._sock.close()
        except OSError:
            pass

    def close(self, code: int = 1000, reason: str = "") -> None:
        self._shutdown_socket(send_close=True, code=code, reason=reason)

    def _next_frame(self) -> Optional[Tuple[bool, int, bytes]]:
        if not self._frames and self._buffer:
            # decode_server_frames removes complete frames from _buffer; keep
            # them in _frames so returning one text message cannot discard the
            # rest of the batch (pings, close, or another text message).
            try:
                frames = decode_server_frames(self._buffer)
            except WebSocketError:
                self._shutdown_socket(
                    send_close=True, code=1002, reason="protocol_error"
                )
                raise
            self._frames.extend(frames)
        if self._frames:
            return self._frames.popleft()
        return None

    def _protocol_error(self, message: str) -> None:
        self._shutdown_socket(send_close=True, code=1002, reason="protocol_error")
        raise WebSocketError(message)

    def _handle_frame(self, fin: bool, opcode: int, payload: bytes) -> Optional[str]:
        if opcode in (0x8, 0x9, 0xA):
            if not fin or len(payload) > 125:
                self._protocol_error("invalid WebSocket control frame")
            if opcode == 0x9:  # ping
                self._send_frame(0xA, payload)
                return None
            if opcode == 0xA:  # pong
                return None
            self._shutdown_socket(send_close=True)
            raise WebSocketClosedError("WebSocket closed by peer")
        if opcode == 0x1:  # text
            if self._fragment_opcode is not None:
                self._protocol_error("new data frame during fragmented message")
            if fin:
                try:
                    return payload.decode("utf-8")
                except UnicodeDecodeError:
                    self._protocol_error("invalid UTF-8 WebSocket text message")
            self._fragment_opcode = 0x1
            self._fragment_parts = [payload]
            return None
        if opcode == 0x2:  # binary (unexpected for JSON protocol)
            if self._fragment_opcode is not None:
                self._protocol_error("new data frame during fragmented message")
            if fin:
                self._protocol_error("unexpected binary WebSocket message")
            self._fragment_opcode = 0x2
            self._fragment_parts = [payload]
            return None
        if opcode == 0x0:  # continuation
            if self._fragment_opcode is None:
                self._protocol_error("unexpected WebSocket continuation frame")
            self._fragment_parts.append(payload)
            if not fin:
                return None
            whole = b"".join(self._fragment_parts)
            fragment_opcode = self._fragment_opcode
            self._fragment_opcode = None
            self._fragment_parts = []
            if fragment_opcode == 0x1:
                try:
                    return whole.decode("utf-8")
                except UnicodeDecodeError:
                    self._protocol_error("invalid UTF-8 WebSocket text message")
            self._protocol_error("unexpected binary WebSocket message")
        self._protocol_error(f"unsupported WebSocket opcode: {opcode}")
        return None

    def recv_text(self, timeout: float = 0.0) -> Optional[str]:
        if self._closed:
            raise WebSocketClosedError("WebSocket is closed")
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            while True:
                frame = self._next_frame()
                if frame is None:
                    break
                text = self._handle_frame(*frame)
                if text is not None:
                    return text
                if self._closed:
                    raise WebSocketClosedError("WebSocket is closed")
            if self._closed:
                raise WebSocketClosedError("WebSocket is closed")
            if not self._read_once(deadline):
                return None

    def _pending_bytes(self) -> int:
        pending = getattr(self._sock, "pending", None)
        if callable(pending):
            try:
                pending = pending()
            except Exception:
                return 0
        if isinstance(pending, int) and not isinstance(pending, bool):
            return max(0, pending)
        return 0

    def _read_once(self, deadline: float) -> bool:
        force_select = False
        while True:
            if not force_select and self._pending_bytes() <= 0:
                force_select = True
            if force_select:
                remaining = max(0.0, deadline - time.monotonic())
                try:
                    ready, _, _ = select.select([self._sock], [], [], remaining)
                except (OSError, ValueError):
                    self._shutdown_socket(send_close=False)
                    raise WebSocketClosedError("WebSocket select failed") from None
                if not ready:
                    return False
            try:
                chunk = self._sock.recv(65536)
            except (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError):
                # A partial TLS record can make select() ready while no
                # plaintext is available yet. Never block; retry only while the
                # caller still has deadline budget.
                if max(0.0, deadline - time.monotonic()) <= 0.0:
                    return False
                force_select = True
                continue
            except OSError:
                self._shutdown_socket(send_close=False)
                raise WebSocketClosedError("WebSocket receive failed") from None
            if not chunk:
                self._shutdown_socket(send_close=False)
                raise WebSocketClosedError("WebSocket connection closed")
            self._buffer.extend(chunk)
            return True
