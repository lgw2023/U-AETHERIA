"""Bounded local Unix-domain JSON frame transport for the T experiment."""

from __future__ import annotations

import json
import math
import os
import socket
import stat
import struct
import threading
import time
from typing import Any

from .json_strict import StrictJSONError, decode_strict_json

_HEADER = struct.Struct("!I")
_MAX_SOCKET_PATH_BYTES = 100
_MAX_TIMEOUT_S = float(threading.TIMEOUT_MAX)

IPC_ERROR_MESSAGES: dict[str, str] = {
    "CONNECTION_CLOSED": (
        "Connection closed before a complete response was received; "
        "the request was not replayed."
    ),
    "CONNECTION_FAILED": "Could not connect to the local service.",
    "FRAME_INVALID": "Frame is malformed or incomplete.",
    "FRAME_TIMEOUT": "Frame was not received within the configured timeout.",
    "FRAME_TOO_LARGE": "Frame exceeds the configured byte limit.",
    "INVALID_ENCODING": "Message is not valid UTF-8 text.",
    "INVALID_MESSAGE": "Message shape or field types are invalid.",
    "MALFORMED_JSON": "Message is not valid JSON.",
    "MESSAGE_TOO_DEEP": "Message exceeds the configured nesting limit.",
    "MESSAGE_TOO_LARGE": "Message exceeds the configured byte limit.",
    "DUPLICATE_KEY": "JSON objects must not contain duplicate keys.",
    "NON_FINITE_NUMBER": "JSON numbers must be finite.",
    "REQUEST_TIMEOUT": (
        "Request timed out; outcome is unknown and was not replayed."
    ),
    "RESPONSE_TOO_LARGE": "Response exceeds the configured frame limit.",
    "SERVER_BUSY": "Server connection limit reached.",
    "STALE_CONNECTION": (
        "Connection binding changed; reconnect for the current binding."
    ),
}


class IpcError(Exception):
    """Transport/protocol failure with a fixed, sanitized code/message."""

    def __init__(self, code: str) -> None:
        self.code = code
        self.message = IPC_ERROR_MESSAGES.get(code, "Local IPC failure.")
        super().__init__(code)


def _valid_timeout(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, float):
        return math.isfinite(value) and 0 < value <= _MAX_TIMEOUT_S
    return 0 < value <= _MAX_TIMEOUT_S


def validate_socket_path(path: Any) -> str:
    try:
        raw = os.fspath(path)
    except TypeError:
        raise ValueError("socket path must be a filesystem path") from None
    if not isinstance(raw, str) or not raw or "\x00" in raw:
        raise ValueError("socket path must be a non-empty string")
    absolute = os.path.abspath(raw)
    parent, base = os.path.split(absolute)
    if not base:
        raise ValueError("socket path must include a filename")
    encoded = os.fsencode(absolute)
    if len(encoded) > _MAX_SOCKET_PATH_BYTES:
        raise ValueError(
            "socket path exceeds the local Unix socket length limit; "
            "use a shorter private directory"
        )
    try:
        parent_stat = os.stat(parent)
    except OSError:
        raise ValueError(
            "socket parent directory must already exist"
        ) from None
    if not stat.S_ISDIR(parent_stat.st_mode):
        raise ValueError("socket parent path must be a directory")
    geteuid = getattr(os, "geteuid", None)
    if geteuid is not None and parent_stat.st_uid != geteuid():
        raise ValueError(
            "socket parent directory must be owned by the current user"
        )
    if parent_stat.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        raise ValueError(
            "socket parent directory must not be group/world writable"
        )
    return absolute


def socket_file_identity(path: Any) -> tuple[int, int] | None:
    """Return (dev, ino) only when path currently names a socket file."""

    try:
        absolute = os.path.abspath(os.fspath(path))
        info = os.lstat(absolute)
    except (TypeError, ValueError, OSError):
        return None
    if not stat.S_ISSOCK(info.st_mode):
        return None
    return (info.st_dev, info.st_ino)


def bind_unix_socket_with_identity(
    path: Any,
) -> tuple[socket.socket, tuple[int, int]]:
    """Bind a private AF_UNIX stream socket and record its file identity."""

    absolute = validate_socket_path(path)
    if os.path.lexists(absolute):
        raise FileExistsError(
            "socket path already exists: " + absolute
        )
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    identity: tuple[int, int] | None = None
    try:
        sock.bind(absolute)
        identity = socket_file_identity(absolute)
        if identity is None:
            raise OSError("bound socket file is missing or not a socket")
        os.chmod(absolute, 0o600)
        return sock, identity
    except BaseException:
        try:
            sock.close()
        except OSError:
            pass
        if identity is not None:
            unlink_socket(absolute, identity)
        raise


def bind_unix_socket(path: Any) -> socket.socket:
    """Bind a private AF_UNIX stream socket in an existing private directory."""

    sock, _ = bind_unix_socket_with_identity(path)
    return sock


def connect_unix_socket(path: Any, *, timeout_s: float) -> socket.socket:
    if not _valid_timeout(timeout_s):
        raise ValueError("timeout_s must be positive and finite")
    absolute = validate_socket_path(path)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(float(timeout_s))
        sock.connect(absolute)
        return sock
    except BaseException:
        sock.close()
        raise


def unlink_socket(path: Any, identity: tuple[int, int]) -> bool:
    """Remove only the exact socket file created by this process/binding."""

    try:
        absolute = os.path.abspath(os.fspath(path))
    except (TypeError, ValueError):
        return False
    current = socket_file_identity(absolute)
    if current is None or current != identity:
        return False
    try:
        os.unlink(absolute)
        return True
    except OSError:
        return False


def encode_json_payload(
    value: Any,
    *,
    max_bytes: int,
    too_large_code: str = "MESSAGE_TOO_LARGE",
) -> bytes:
    encoder = json.JSONEncoder(
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    buffer = bytearray()
    try:
        for chunk in encoder.iterencode(value):
            encoded = chunk.encode("utf-8", errors="strict")
            if len(buffer) + len(encoded) > max_bytes:
                raise IpcError(too_large_code)
            buffer.extend(encoded)
    except IpcError:
        raise
    except (
        TypeError,
        ValueError,
        OverflowError,
        UnicodeEncodeError,
        RecursionError,
    ):
        raise IpcError("INVALID_MESSAGE") from None
    return bytes(buffer)


def send_frame(
    sock: socket.socket,
    body: bytes,
    *,
    timeout_s: float,
    stop_event: threading.Event | None = None,
) -> None:
    if not body or len(body) > 0xFFFFFFFF:
        raise IpcError("FRAME_INVALID")
    frame = _HEADER.pack(len(body)) + body
    deadline = time.monotonic() + float(timeout_s)
    view = memoryview(frame)
    offset = 0
    while offset < len(view):
        if stop_event is not None and stop_event.is_set():
            raise IpcError("CONNECTION_CLOSED")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise IpcError("REQUEST_TIMEOUT")
        wait = (
            min(remaining, 0.05)
            if stop_event is not None
            else remaining
        )
        try:
            sock.settimeout(wait)
            sent = sock.send(view[offset:])
        except TimeoutError:
            if stop_event is not None:
                if stop_event.is_set():
                    raise IpcError("CONNECTION_CLOSED") from None
                continue
            raise IpcError("REQUEST_TIMEOUT") from None
        except OSError:
            raise IpcError("CONNECTION_CLOSED") from None
        if sent <= 0:
            raise IpcError("CONNECTION_CLOSED")
        offset += sent


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise IpcError("FRAME_TIMEOUT")
    return remaining


def recv_frame_body(
    sock: socket.socket,
    *,
    max_frame_bytes: int,
    timeout_s: float,
    stop_event: threading.Event | None = None,
) -> bytes:
    deadline = time.monotonic() + float(timeout_s)
    header = bytearray()
    while len(header) < _HEADER.size:
        if stop_event is not None and stop_event.is_set():
            raise IpcError("CONNECTION_CLOSED")
        try:
            remaining = _remaining(deadline)
            sock.settimeout(
                min(remaining, 0.05)
                if stop_event is not None
                else remaining
            )
            chunk = sock.recv(_HEADER.size - len(header))
        except IpcError:
            raise
        except TimeoutError:
            if stop_event is not None:
                if stop_event.is_set():
                    raise IpcError("CONNECTION_CLOSED") from None
                continue
            raise IpcError("FRAME_TIMEOUT") from None
        except OSError:
            raise IpcError(
                "CONNECTION_CLOSED" if not header else "FRAME_INVALID"
            ) from None
        if not chunk:
            raise IpcError(
                "CONNECTION_CLOSED" if not header else "FRAME_INVALID"
            )
        header.extend(chunk)
    length = _HEADER.unpack(header)[0]
    if length == 0:
        raise IpcError("FRAME_INVALID")
    if length > max_frame_bytes:
        raise IpcError("FRAME_TOO_LARGE")
    body = bytearray()
    while len(body) < length:
        if stop_event is not None and stop_event.is_set():
            raise IpcError("CONNECTION_CLOSED")
        try:
            remaining = _remaining(deadline)
            sock.settimeout(
                min(remaining, 0.05)
                if stop_event is not None
                else remaining
            )
            chunk = sock.recv(min(8192, length - len(body)))
        except IpcError:
            raise
        except TimeoutError:
            if stop_event is not None:
                if stop_event.is_set():
                    raise IpcError("CONNECTION_CLOSED") from None
                continue
            raise IpcError("FRAME_TIMEOUT") from None
        except OSError:
            raise IpcError("FRAME_INVALID") from None
        if not chunk:
            raise IpcError("FRAME_INVALID")
        body.extend(chunk)
    return bytes(body)


def recv_json_frame(
    sock: socket.socket,
    *,
    max_frame_bytes: int,
    timeout_s: float,
    max_depth: int,
    stop_event: threading.Event | None = None,
) -> Any:
    body = recv_frame_body(
        sock,
        max_frame_bytes=max_frame_bytes,
        timeout_s=timeout_s,
        stop_event=stop_event,
    )
    try:
        return decode_strict_json(
            body, max_bytes=max_frame_bytes, max_depth=max_depth
        )
    except StrictJSONError as exc:
        raise IpcError(exc.code) from None


class JsonFrameClient:
    """One-request-at-a-time local JSON frame client with explicit reconnect.

    A failed or timed-out request is never retried automatically; the caller
    must explicitly reconnect and issue a read-only query using the same
    application identity if the outcome is unknown.
    """

    def __init__(
        self,
        socket_path: Any,
        *,
        max_frame_bytes: int = 65536,
        max_depth: int = 32,
        connect_timeout_s: float = 2.0,
        request_timeout_s: float = 2.0,
    ) -> None:
        self._path = validate_socket_path(socket_path)
        if (
            isinstance(max_frame_bytes, bool)
            or not isinstance(max_frame_bytes, int)
            or max_frame_bytes < 256
        ):
            raise ValueError(
                "max_frame_bytes must be an integer of at least 256"
            )
        if (
            isinstance(max_depth, bool)
            or not isinstance(max_depth, int)
            or max_depth < 1
        ):
            raise ValueError("max_depth must be a positive integer")
        if not _valid_timeout(connect_timeout_s):
            raise ValueError("connect_timeout_s must be positive and finite")
        if not _valid_timeout(request_timeout_s):
            raise ValueError("request_timeout_s must be positive and finite")
        self._max_frame_bytes = max_frame_bytes
        self._max_depth = max_depth
        self._connect_timeout_s = float(connect_timeout_s)
        self._request_timeout_s = float(request_timeout_s)
        self._lock = threading.Lock()
        self._sock: socket.socket | None = None

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._sock is not None

    def connect(self) -> None:
        with self._lock:
            self._close_locked()
            self._connect_locked()

    def reconnect(self) -> None:
        self.connect()

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def _connect_locked(self) -> None:
        try:
            self._sock = connect_unix_socket(
                self._path, timeout_s=self._connect_timeout_s
            )
            self._sock.settimeout(None)
        except (OSError, ValueError):
            self._sock = None
            raise IpcError("CONNECTION_FAILED") from None

    def _close_locked(self) -> None:
        if self._sock is not None:
            sock = self._sock
            self._sock = None
            try:
                sock.close()
            except OSError:
                pass

    def request(
        self,
        payload: dict[str, Any],
        *,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise IpcError("INVALID_MESSAGE")
        effective_timeout = (
            self._request_timeout_s
            if timeout_s is None
            else timeout_s
        )
        if not _valid_timeout(effective_timeout):
            raise ValueError("timeout_s must be positive and finite")
        body = encode_json_payload(
            payload,
            max_bytes=self._max_frame_bytes,
            too_large_code="MESSAGE_TOO_LARGE",
        )
        deadline = time.monotonic() + float(effective_timeout)
        with self._lock:
            if self._sock is None:
                self._connect_locked()
            assert self._sock is not None
            sock = self._sock
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise IpcError("REQUEST_TIMEOUT")
                send_frame(sock, body, timeout_s=remaining)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise IpcError("REQUEST_TIMEOUT")
                try:
                    response = recv_json_frame(
                        sock,
                        max_frame_bytes=self._max_frame_bytes,
                        timeout_s=remaining,
                        max_depth=self._max_depth,
                    )
                except IpcError as exc:
                    if exc.code == "FRAME_TIMEOUT":
                        raise IpcError("REQUEST_TIMEOUT") from None
                    raise
            except IpcError:
                self._close_locked()
                raise
            except Exception:
                self._close_locked()
                raise IpcError("CONNECTION_CLOSED") from None
            if not isinstance(response, dict):
                self._close_locked()
                raise IpcError("INVALID_MESSAGE")
            return response

    def __enter__(self) -> "JsonFrameClient":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
