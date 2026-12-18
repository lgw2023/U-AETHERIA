"""Bounded HTTP/1.1 exchanges for Core's background requests. No redirects or retries."""
import asyncio
from contextlib import suppress
from contextvars import ContextVar
from hashlib import sha256
import json
import ssl
import sys
import time
from urllib.parse import urlsplit

from .identity import new_id
from .text_recovery import require, sse_events, update_usage, validate_stream


# Scoped to the individual task so discovery keeps its existing infer contract.
current_transport = ContextVar("current_transport", default=None)
proactive_start = ContextVar("proactive_start", default=None)


def stream_text(raw, *, expected_model=None):
    """Project only public text, then check the complete stream against the SDK contract."""
    usage = dict(inputTokens=0, outputTokens=0)
    parts = []
    finished = False
    require(raw.endswith((b"\n\n", b"\r\n\r\n")))
    for kind, event in sse_events(raw):
        if kind == "message_start":
            if expected_model is not None:
                require(event["message"].get("model") == expected_model)
            update_usage(usage, event["message"]["usage"])
        elif kind == "content_block_start":
            block = event["content_block"]
            require(block["type"] in ("text", "thinking") and not finished)
            if block["type"] == "text":
                parts.append(block["text"])
        elif kind == "content_block_delta":
            require(not finished)
            if event["delta"]["type"] == "text_delta":
                parts.append(event["delta"]["text"])
        elif kind == "message_delta":
            require(not finished)
            reason = event["delta"].get("stop_reason")
            require(reason in (None, "end_turn", "stop_sequence"))
            finished = reason is not None
            update_usage(usage, event.get("usage", {}))
    usage["totalTokens"] = sum(usage.values())
    text = "".join(parts)
    outcome = dict(kind="completed", cause=None, usage=usage, toolCalls=[],
                   messages=[dict(messageId=new_id(), text=text)])
    require(finished and validate_stream({"sse": raw}, {"status": 200}, outcome))
    return text


async def response(reader, limit):
    head = await reader.readuntil(b"\r\n\r\n")
    status, *lines = head[:-4].split(b"\r\n")
    version, code, *_ = status.split()
    require(version in (b"HTTP/1.0", b"HTTP/1.1"))
    if code != b"200":
        raise OSError("provider_status")
    headers = {}
    for line in lines:
        name, sep, value = line.partition(b":")
        require(sep and name and name.strip() == name)
        name = name.lower()
        if name in (b"content-length", b"transfer-encoding", b"connection"):
            require(name not in headers)
            headers[name] = value.strip().lower()
    reuse = version == b"HTTP/1.1" and headers.get(b"connection", b"keep-alive") == b"keep-alive"
    length = headers.get(b"content-length")
    if b"transfer-encoding" in headers:
        require(length is None and headers[b"transfer-encoding"] == b"chunked")
        body = bytearray()
        while True:
            line = await reader.readuntil(b"\r\n")
            require(2 < len(line) <= 18 and all(c in b"0123456789abcdefABCDEF" for c in line[:-2]))
            size = int(line[:-2], 16)
            require(len(body)+size <= limit)
            body.extend(await reader.readexactly(size))
            require(await reader.readexactly(2) == b"\r\n")
            if not size:
                return bytes(body), reuse
    if length is not None:
        require(length.isdigit() and int(length) <= limit)
        return await reader.readexactly(int(length)), reuse
    require(not reuse)
    body = bytearray()
    while chunk := await reader.read(16384):
        body.extend(chunk)
        require(len(body) <= limit)
    return bytes(body), False


class Transport:
    def __init__(self):
        self.idle = {}
        self.closed = False
        self.tls_context = ssl.create_default_context()

    async def post(self, address, binding, headers, body, before_send, limit):
        url = urlsplit(address)
        tls = url.scheme == "https"
        require(tls or (url.scheme == "http" and url.hostname == "127.0.0.1" and url.port))
        require(url.hostname and not (url.username or url.password or url.query or url.fragment))
        fields = {"Host": url.netloc, "Content-Type": "application/json", "Content-Length": str(len(body)),
                  "Connection": "keep-alive", **headers}
        require(all("\r" not in v and "\n" not in v for v in fields.values()))
        request = (f"POST {url.path} HTTP/1.1\r\n" +
                   "".join(f"{k}: {v}\r\n" for k, v in fields.items()) + "\r\n").encode("ascii") + body
        key = (address, sha256(json.dumps(binding, sort_keys=True).encode()).digest())
        require(not self.closed)
        pair = self.idle.pop(key, None)
        if pair and (pair[0].at_eof() or pair[0].exception() or pair[1].is_closing()):
            pair[1].close()
            pair = None
        started = proactive_start.get()
        connecting = time.monotonic_ns()
        writer = connected = checked = None
        try:
            reader, writer = pair or await asyncio.open_connection(
                url.hostname, url.port or 443, ssl=self.tls_context if tls else None)
            connected = time.monotonic_ns()
            require(not self.closed)
            before_send()
            checked = time.monotonic_ns()
            writer.write(request)
            await writer.drain()
            data, reuse = await response(reader, limit)
            if reuse and not reader.at_eof() and not self.closed and key not in self.idle and len(self.idle) < 4:
                self.idle[key] = (reader, writer)
                writer = None
            return data
        finally:
            if writer is not None:
                writer.close()
            if started is not None:
                # Report after the exchange, never do I/O between the fence and write.
                end = checked if checked is not None else time.monotonic_ns()
                split = connected if connected is not None else end
                with suppress(OSError, ValueError):
                    print("proactive_send", f"validate_ms={(connecting-started)/1e6:.3f}",
                          f"connect_ms={(split-connecting)/1e6:.3f}",
                          f"db_recheck_ms={(end-split)/1e6:.3f}",
                          f"reused={int(pair is not None)}", f"passed={int(checked is not None)}",
                          file=sys.stderr, flush=True)

    def close(self):
        self.closed = True
        for _, writer in self.idle.values():
            writer.close()
        self.idle.clear()
