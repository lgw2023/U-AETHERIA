"""Bounded JSON lines on private pipes, used only by the Spike."""
import json
import os
import select
import time

MAX_FRAME = 128 * 1024


class WireError(Exception):
    pass


class Reader:
    def __init__(self, fd):
        self.fd = fd
        self.buffer = bytearray()
        self.pending = []

    def receive_ready(self):
        chunk = os.read(self.fd, 8192)
        if not chunk:
            if self.buffer:
                raise WireError("truncated frame")
            raise EOFError
        self.buffer.extend(chunk)
        frames = []
        while (end := self.buffer.find(b"\n")) >= 0:
            if end == 0 or end >= MAX_FRAME:
                raise WireError("invalid frame size")
            try:
                frame = json.loads(self.buffer[:end])
            except (ValueError, UnicodeError):
                raise WireError("invalid JSON") from None
            if not isinstance(frame, dict):
                raise WireError("object required")
            frames.append(frame)
            del self.buffer[:end + 1]
        if len(self.buffer) >= MAX_FRAME:
            raise WireError("invalid frame size")
        return frames

    def until(self, predicate, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for index, frame in enumerate(self.pending):
                if predicate(frame):
                    return self.pending.pop(index)
            ready, _, _ = select.select([self.fd], [], [], max(0, deadline - time.monotonic()))
            if ready:
                self.pending.extend(self.receive_ready())
        raise TimeoutError("expected frame not received")


def send(output, frame):
    encoded = json.dumps(frame, separators=(",", ":")).encode() + b"\n"
    if len(encoded) > MAX_FRAME:
        raise WireError("frame too large")
    output.write(encoded)
    output.flush()
