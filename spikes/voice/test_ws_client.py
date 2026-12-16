from collections import deque
import ssl
import struct
import unittest
from unittest import mock

from ws_client import (
    StdlibWebSocket,
    WebSocketClosedError,
    WebSocketError,
    decode_server_frames,
    encode_client_frame,
)


def _masked_payload(frame):
    second = frame[1]
    length = second & 0x7F
    offset = 2
    if length == 126:
        offset = 4
    elif length == 127:
        offset = 10
    mask = frame[offset : offset + 4]
    body = frame[offset + 4 :]
    return bytes(byte ^ mask[index % 4] for index, byte in enumerate(body)), mask, offset


def _client_frame(frame):
    return frame[0] & 0x0F, _masked_payload(frame)[0]


def _server_frame(opcode, payload=b"", fin=True):
    first = (0x80 if fin else 0x00) | (opcode & 0x0F)
    length = len(payload)
    if length <= 125:
        header = bytes([first, length])
    elif length <= 0xFFFF:
        header = bytes([first, 126]) + struct.pack("!H", length)
    else:
        header = bytes([first, 127]) + struct.pack("!Q", length)
    return header + payload


class FakeSocket:
    def __init__(self, chunks=()):
        self.chunks = deque(chunks)
        self.sent = []
        self.closed = False
        self.close_count = 0
        self.pending_value = 0
        self.send_fail = False
        self.recv_calls = 0
        self.select_calls = 0
        self.select_timeouts = []
        self.force_select_ready = False

    def pending(self):
        return self.pending_value

    def readable(self):
        return bool(self.chunks) or self.force_select_ready

    def recv(self, size):
        self.recv_calls += 1
        if not self.chunks:
            raise BlockingIOError("no data")
        item = self.chunks.popleft()
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, str):
            return item.encode()
        return item

    def sendall(self, data):
        if self.send_fail:
            raise BrokenPipeError("send failed")
        if self.closed:
            raise OSError("socket closed")
        self.sent.append(bytes(data))

    def close(self):
        self.close_count += 1
        self.closed = True


def _fake_select(rlist, wlist, xlist, timeout):
    fake = rlist[0]
    fake.select_calls += 1
    fake.select_timeouts.append(timeout)
    return ([fake] if fake.readable() else [], [], [])


class FrameCodecTests(unittest.TestCase):
    def test_client_frame_is_masked_with_expected_header(self):
        frame = encode_client_frame(b"hi", mask_key=b"\x01\x02\x03\x04")
        self.assertEqual(frame[0], 0x81)
        self.assertEqual(frame[1], 0x82)
        self.assertEqual(frame[2:6], b"\x01\x02\x03\x04")
        decoded, mask, _ = _masked_payload(frame)
        self.assertEqual(decoded, b"hi")
        self.assertEqual(mask, b"\x01\x02\x03\x04")
        self.assertEqual(frame[6], ord("h") ^ 0x01)
        self.assertEqual(frame[7], ord("i") ^ 0x02)

    def test_client_frame_length_encodings(self):
        frame_126 = encode_client_frame(b"a" * 126, mask_key=b"\x00" * 4)
        self.assertEqual(frame_126[1], 0x80 | 126)
        self.assertEqual(struct.unpack("!H", frame_126[2:4])[0], 126)
        body, _, _ = _masked_payload(frame_126)
        self.assertEqual(body, b"a" * 126)

        frame_big = encode_client_frame(b"b" * 70000, mask_key=b"\x00" * 4)
        self.assertEqual(frame_big[1], 0x80 | 127)
        self.assertEqual(struct.unpack("!Q", frame_big[2:10])[0], 70000)
        body, _, _ = _masked_payload(frame_big)
        self.assertEqual(body, b"b" * 70000)

    def test_server_frame_decode_and_incomplete_trailing_bytes(self):
        buffer = bytearray(b"\x81\x02hi")
        frames = decode_server_frames(buffer)
        self.assertEqual(frames, [(True, 0x1, b"hi")])
        self.assertEqual(buffer, bytearray())

        # Two frames in one buffer plus an incomplete third frame.
        buffer = bytearray(b"\x89\x00" + b"\x81\x03abc" + b"\x81\x7e\x01")
        frames = decode_server_frames(buffer)
        self.assertEqual(frames, [(True, 0x9, b""), (True, 0x1, b"abc")])
        self.assertEqual(buffer, bytearray(b"\x81\x7e\x01"))
        buffer.extend(b"\x00" + b"z" * 256)
        frames = decode_server_frames(buffer)
        self.assertEqual(frames, [(True, 0x1, b"z" * 256)])
        self.assertEqual(buffer, bytearray())

    def test_server_16bit_and_64bit_lengths(self):
        buffer = bytearray(b"\x81\x7e\x01\x00" + b"x" * 256)
        self.assertEqual(decode_server_frames(buffer), [(True, 0x1, b"x" * 256)])
        payload = b"y" * 1000
        buffer = bytearray(b"\x81\x7f" + struct.pack("!Q", len(payload)) + payload)
        self.assertEqual(decode_server_frames(buffer), [(True, 0x1, payload)])

    def test_masked_server_frame_is_rejected(self):
        with self.assertRaises(WebSocketError):
            decode_server_frames(bytearray(b"\x81\x82\x00\x00\x00\x00hi"))

    def test_invalid_encode_inputs(self):
        with self.assertRaises(ValueError):
            encode_client_frame(b"x", mask_key=b"\x00")
        with self.assertRaises(ValueError):
            encode_client_frame(b"x", opcode=0x3)
        with self.assertRaises(TypeError):
            encode_client_frame("not-bytes")



class StdlibWebSocketRecvTests(unittest.TestCase):
    def test_multi_frame_batch_keeps_following_text_ping_and_close(self):
        fake = FakeSocket(
            [
                _server_frame(0x1, b"one")
                + _server_frame(0x9, b"p")
                + _server_frame(0x1, b"two")
                + _server_frame(0x8, struct.pack("!H", 1000) + b"bye")
            ]
        )
        ws = StdlibWebSocket(fake)
        with mock.patch("ws_client.select.select", side_effect=_fake_select):
            self.assertEqual(ws.recv_text(0.0), "one")
            self.assertFalse(fake.closed)
            self.assertEqual(ws.recv_text(0.0), "two")
            # Ping from the same decoded batch was not lost: pong was sent.
            self.assertEqual(len(fake.sent), 1)
            opcode, payload = _client_frame(fake.sent[0])
            self.assertEqual((opcode, payload), (0xA, b"p"))
            with self.assertRaises(WebSocketClosedError):
                ws.recv_text(0.0)
        self.assertTrue(fake.closed)
        self.assertEqual(fake.close_count, 1)
        self.assertEqual(len(fake.sent), 2)
        opcode, _ = _client_frame(fake.sent[1])
        self.assertEqual(opcode, 0x8)
        with self.assertRaises(WebSocketClosedError):
            ws.recv_text(0.0)

    def test_fragmented_text_with_interleaved_ping_and_following_text(self):
        fake = FakeSocket(
            [
                _server_frame(0x1, b"hel", fin=False)
                + _server_frame(0x9, b"p")
                + _server_frame(0x0, b"l", fin=False)
                + _server_frame(0x0, b"o", fin=True)
                + _server_frame(0x1, b"next")
            ]
        )
        ws = StdlibWebSocket(fake)
        with mock.patch("ws_client.select.select", side_effect=_fake_select):
            self.assertEqual(ws.recv_text(0.0), "hello")
            self.assertEqual(ws.recv_text(0.0), "next")
        self.assertEqual(len(fake.sent), 1)
        self.assertEqual(_client_frame(fake.sent[0]), (0xA, b"p"))
        self.assertFalse(fake.closed)

    def test_fragmented_text_waiting_for_continuation(self):
        fake = FakeSocket([_server_frame(0x1, b"frag", fin=False)])
        ws = StdlibWebSocket(fake)
        with mock.patch("ws_client.select.select", side_effect=_fake_select):
            self.assertIsNone(ws.recv_text(0.0))
            self.assertFalse(fake.closed)
            fake.chunks.append(_server_frame(0x0, b"ment", fin=True))
            self.assertEqual(ws.recv_text(0.0), "fragment")
        self.assertFalse(fake.closed)

    def test_recv_text_uses_ssl_pending_without_select(self):
        fake = FakeSocket([_server_frame(0x1, b"pending")])
        fake.pending_value = 5
        ws = StdlibWebSocket(fake)

        def unexpected_select(*args, **kwargs):
            raise AssertionError("select must not be called while SSL pending data exists")

        with mock.patch("ws_client.select.select", side_effect=unexpected_select):
            self.assertEqual(ws.recv_text(0.0), "pending")
        self.assertEqual(fake.recv_calls, 1)
        self.assertFalse(fake.closed)

    def test_partial_tls_record_timeout_zero_does_not_block_or_close(self):
        frame = _server_frame(0x1, b"hello")
        fake = FakeSocket([frame[:3], ssl.SSLWantReadError("partial record"), frame[3:]])
        ws = StdlibWebSocket(fake)
        with mock.patch("ws_client.select.select", side_effect=_fake_select):
            self.assertIsNone(ws.recv_text(0.0))
            self.assertFalse(fake.closed)
            self.assertEqual(ws.recv_text(0.0), "hello")
        self.assertFalse(fake.closed)
        self.assertTrue(all(t == 0.0 for t in fake.select_timeouts), fake.select_timeouts)

    def test_ssl_pending_would_block_returns_none_without_spinning(self):
        fake = FakeSocket([ssl.SSLWantReadError("still partial")])
        fake.pending_value = 1
        ws = StdlibWebSocket(fake)

        def unexpected_select(*args, **kwargs):
            raise AssertionError("select must not be called while SSL pending data exists")

        with mock.patch("ws_client.select.select", side_effect=unexpected_select):
            self.assertIsNone(ws.recv_text(0.0))
        self.assertEqual(fake.recv_calls, 1)
        self.assertFalse(fake.closed)

    def test_not_ready_select_returns_none_and_empty_recv_closes(self):
        fake = FakeSocket()
        ws = StdlibWebSocket(fake)
        with mock.patch("ws_client.select.select", side_effect=_fake_select):
            self.assertIsNone(ws.recv_text(0.0))
            self.assertFalse(fake.closed)
            fake.chunks.append(b"")
            with self.assertRaises(WebSocketClosedError):
                ws.recv_text(0.0)
        self.assertTrue(fake.closed)
        self.assertEqual(fake.close_count, 1)

    def test_send_failure_closes_underlying_socket(self):
        fake = FakeSocket()
        fake.send_fail = True
        ws = StdlibWebSocket(fake)
        with self.assertRaises(WebSocketClosedError):
            ws.send_text("x")
        self.assertTrue(fake.closed)
        self.assertEqual(fake.close_count, 1)
        with self.assertRaises(WebSocketClosedError):
            ws.send_text("y")
        self.assertEqual(fake.close_count, 1)
        ws.close()
        self.assertEqual(fake.close_count, 1)

    def test_masked_server_frame_closes_socket_in_recv_text(self):
        fake = FakeSocket([b"\x81\x82\x00\x00\x00\x00hi"])
        ws = StdlibWebSocket(fake)
        with mock.patch("ws_client.select.select", side_effect=_fake_select):
            with self.assertRaises(WebSocketError):
                ws.recv_text(0.0)
        self.assertTrue(fake.closed)
        self.assertEqual(fake.close_count, 1)

    def test_ping_pong_send_failure_closes_socket(self):
        fake = FakeSocket([_server_frame(0x9, b"p") + _server_frame(0x1, b"lost")])
        fake.send_fail = True
        ws = StdlibWebSocket(fake)
        with mock.patch("ws_client.select.select", side_effect=_fake_select):
            with self.assertRaises(WebSocketClosedError):
                ws.recv_text(0.0)
        self.assertTrue(fake.closed)
        self.assertEqual(fake.close_count, 1)
        with self.assertRaises(WebSocketClosedError):
            ws.recv_text(0.0)


if __name__ == "__main__":
    unittest.main()
