#!/usr/bin/env python3
"""Local loopback WSS mock for the Bailian realtime TTS protocol.

Test-only. Serves a generated AVSpeech PCM fixture in scripted WebSocket
frames; never logs the authorization header, key or reply text.
"""
import argparse
import base64
import hashlib
import heapq
import json
import os
import queue
import socket
import ssl
import struct
import sys
import threading
import time
import urllib.parse

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
FIXTURE_TEXT = "妈妈，米，乌，鹅，波。"


class Log:
    def __init__(self, path):
        self.path = path
        self.lock = threading.Lock()

    def write(self, event):
        line = json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self.lock:
            with open(self.path, "a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()


class FrameReader:
    def __init__(self, conn, initial=b""):
        self.conn = conn
        self.buffer = bytearray(initial)

    def _need(self, count):
        while len(self.buffer) < count:
            chunk = self.conn.recv(65536)
            if not chunk:
                raise EOFError
            self.buffer.extend(chunk)

    def read_frame(self):
        self._need(2)
        first, second = self.buffer[0], self.buffer[1]
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        offset = 2
        if length == 126:
            self._need(4)
            length = struct.unpack(">H", self.buffer[2:4])[0]
            offset = 4
        elif length == 127:
            self._need(10)
            length = struct.unpack(">Q", self.buffer[2:10])[0]
            offset = 10
        if length > 16 * 1024 * 1024:
            raise ValueError("frame too large")
        mask = b""
        if masked:
            self._need(offset + 4)
            mask = bytes(self.buffer[offset:offset + 4])
            offset += 4
        self._need(offset + length)
        payload = bytes(self.buffer[offset:offset + length])
        del self.buffer[:offset + length]
        if masked:
            payload = bytes(value ^ mask[index % 4] for index, value in enumerate(payload))
        return opcode, payload


def ws_frame(payload, opcode=1):
    header = bytearray([0x80 | opcode])
    length = len(payload)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack(">H", length))
    else:
        header.append(127)
        header.extend(struct.pack(">Q", length))
    return bytes(header) + payload


def send_text(conn, value):
    payload = value if isinstance(value, bytes) else json.dumps(
        value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    conn.sendall(ws_frame(payload, 1))


def read_request(conn):
    data = bytearray()
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(4096)
        if not chunk:
            return None, b""
        data.extend(chunk)
        if len(data) > 65536:
            return None, b""
    head, _, rest = bytes(data).partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    parts = lines[0].split(" ")
    if len(parts) < 3:
        return None, b""
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            name, value = line.split(":", 1)
            headers[name.strip().lower()] = value.strip()
    return (parts[0], parts[1], headers), rest


class Server:
    def __init__(self, args):
        self.args = args
        self.fixture = open(args.fixture, "rb").read()
        self.key = os.environ.get(args.key_env, "")
        if not self.key:
            raise SystemExit("missing synthetic test key environment")
        self.expected_text = os.environ.get(args.text_env, FIXTURE_TEXT)
        self.log = Log(args.log)
        self.seq = 0
        self.seq_lock = threading.Lock()
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(args.cert, args.keyfile)
        self.port = 0

    def next_id(self):
        with self.seq_lock:
            self.seq += 1
            return self.seq

    def record(self, event):
        self.log.write(event)

    def handle(self, conn, address):
        cid = self.next_id()
        request = None
        try:
            conn.settimeout(8)
            tls = self.context.wrap_socket(conn, server_side=True)
            tls.settimeout(None)
            request, rest = read_request(tls)
            if request is None:
                self.record({"event": "bad_request", "id": cid, "ts": time.time()})
                tls.close()
                return
            method, target, headers = request
            parsed = urllib.parse.urlsplit(target)
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            mode = query.get("mode", ["normal"])[0]
            model = query.get("model", [""])[0]
            tag = query.get("tag", [""])[0]
            authorization = headers.get("authorization", "")
            auth_ok = authorization == ("Bearer " + self.key)
            self.record({
                "event": "request", "id": cid, "ts": time.time(), "method": method,
                "path": parsed.path, "query": parsed.query, "mode": mode,
                "model": model, "tag": tag, "auth_ok": auth_ok,
                "upgrade_ok": headers.get("upgrade", "").lower() == "websocket",
                "connection_ok": "upgrade" in headers.get("connection", "").lower(),
            })
            if parsed.path == "/redirected":
                self.record({"event": "redirected_request", "id": cid, "ts": time.time()})
                tls.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                tls.close()
                return
            if mode == "redirect":
                location = "https://127.0.0.1:%d/redirected?model=%s&mode=redirect" % (
                    self.port, urllib.parse.quote(model or "qwen3-tts-flash-realtime"))
                tls.sendall(("HTTP/1.1 302 Found\r\nLocation: %s\r\nContent-Length: 0\r\n"
                             "Connection: close\r\n\r\n" % location).encode("ascii"))
                self.record({"event": "redirect_sent", "id": cid, "ts": time.time()})
                tls.close()
                return
            if mode == "reject" or not auth_ok:
                tls.sendall(b"HTTP/1.1 401 Unauthorized\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                self.record({"event": "closed", "id": cid, "ts": time.time(), "reason": "http_401"})
                tls.close()
                return
            if mode == "hang-handshake":
                self.record({"event": "hang_handshake", "id": cid, "ts": time.time()})
                while True:
                    chunk = tls.recv(1024)
                    if not chunk:
                        break
                self.record({"event": "closed", "id": cid, "ts": time.time(), "reason": "client_closed"})
                tls.close()
                return
            if not auth_ok or headers.get("upgrade", "").lower() != "websocket":
                tls.sendall(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                tls.close()
                return
            key = headers.get("sec-websocket-key", "")
            accept = base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")
            tls.sendall((
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\nConnection: Upgrade\r\n"
                "Sec-WebSocket-Accept: %s\r\n\r\n" % accept).encode("ascii"))
            self.record({"event": "ws_open", "id": cid, "ts": time.time(), "mode": mode})
            self.session(tls, cid, mode, tag, rest)
        except Exception as error:
            try:
                self.record({"event": "closed", "id": cid, "ts": time.time(),
                             "reason": "error_" + type(error).__name__})
            except Exception:
                pass
            try:
                conn.close()
            except Exception:
                pass

    def session(self, tls, cid, mode, tag, leftover):
        state = {
            "id": cid, "mode": mode, "tag": tag, "events": [], "event_ids": set(),
            "duplicate_event_id": False, "missing_event_id": False,
            "update_ok": False, "append_ok": False, "append_len": 0,
            "commit_seen": False, "finish_seen": False,
            "sent_deltas": 0, "sent_bytes": 0, "closed": False,
            "real_metadata_ok": True,
        }
        incoming = queue.Queue()
        reader_done = threading.Event()

        def reader():
            frames = FrameReader(tls, leftover)
            try:
                while True:
                    opcode, payload = frames.read_frame()
                    if opcode == 1:
                        incoming.put(("text", payload))
                    elif opcode == 8:
                        incoming.put(("close", "client_close_frame"))
                        return
                    elif opcode == 9:
                        incoming.put(("ping", payload))
                    elif opcode == 10:
                        pass
            except EOFError:
                incoming.put(("close", "client_eof"))
            except Exception as error:
                incoming.put(("close", "client_" + type(error).__name__))
            finally:
                reader_done.set()

        threading.Thread(target=reader, daemon=True).start()
        pending = []
        sequence = 0
        response_active = False
        response_failed = False
        fixture = self.fixture
        text_ok = True

        def schedule(delay, action):
            nonlocal sequence
            sequence += 1
            heapq.heappush(pending, (time.monotonic() + delay, sequence, action))

        def close_after(delay=0.02):
            def action():
                try:
                    tls.sendall(ws_frame(b"", 8))
                except Exception:
                    pass
                try:
                    tls.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                try:
                    tls.close()
                except Exception:
                    pass
                state["closed"] = True
            schedule(delay, action)

        def send_event(value):
            self.record({"event": "sent", "id": cid, "type": value.get("type", ""),
                         "ts": time.time()})
            send_text(tls, value)

        real_serial = 0
        real_item = "item_voice_fixture"
        real_response = "resp_voice_fixture"

        def send_real(etype, **fields):
            nonlocal real_serial
            real_serial += 1
            payload = {"event_id": "srv_evt_%s_%d" % (cid, real_serial), "type": etype}
            payload.update(fields)
            needed = ["event_id"]
            if etype == "session.created":
                needed += ["session"]
                session = payload.get("session")
                if not isinstance(session, dict) or session.get("id") != "sess_voice_fixture" or \
                        session.get("model") != "qwen3-tts-flash-realtime" or \
                        session.get("voice") != "Momo":
                    state["real_metadata_ok"] = False
            elif etype == "session.updated":
                needed += ["session"]
                session = payload.get("session")
                expect = {"voice": "Momo", "mode": "commit",
                          "response_format": "pcm", "sample_rate": 24000}
                if not isinstance(session, dict) or \
                        any(session.get(key) != value for key, value in expect.items()):
                    state["real_metadata_ok"] = False
            elif etype == "input_text_buffer.committed":
                needed += ["item_id", "response_id"]
            elif etype == "response.created":
                needed += ["response"]
            elif etype == "response.output_item.added":
                needed += ["response_id", "output_index", "item"]
            elif etype in ("response.content_part.added", "response.audio.delta",
                           "response.audio.done", "response.content_part.done"):
                needed += ["response_id", "item_id", "output_index", "content_index"]
                if etype == "response.audio.delta":
                    needed += ["delta"]
            elif etype == "response.output_item.done":
                needed += ["response_id", "output_index", "item"]
            elif etype == "response.done":
                needed += ["response"]
                response = payload.get("response")
                if not isinstance(response, dict) or response.get("status") != "completed":
                    state["real_metadata_ok"] = False
            elif etype == "session.finished":
                pass
            if any(key not in payload for key in needed):
                state["real_metadata_ok"] = False
            send_event(payload)

        def send_chunk_list(chunks, interval, extra=b"", on_done=None):
            nonlocal response_active
            response_active = True
            index = 0

            def step():
                nonlocal index
                if index < len(chunks):
                    chunk = chunks[index]
                    index += 1
                    if index == len(chunks):
                        chunk = chunk + extra
                    delta = base64.b64encode(chunk).decode("ascii")
                    state["sent_deltas"] += 1
                    state["sent_bytes"] += len(chunk)
                    self.record({"event": "audio_delta", "id": cid,
                                 "bytes": len(chunk), "total": state["sent_bytes"],
                                 "ts": time.time()})
                    send_event({"type": "response.audio.delta", "delta": delta})
                    schedule(interval if index < len(chunks) else .004, step)
                else:
                    if on_done is not None:
                        on_done()
            schedule(0, step)

        def finish_audio(status="completed", close_immediately=False, include_audio_done=True):
            nonlocal response_active
            response_active = False
            if include_audio_done:
                send_event({"type": "response.audio.done"})
            send_event({"type": "response.done", "response": {"status": status}})
            if close_immediately:
                close_after(.005)

        def fixture_chunks(size):
            return [fixture[i:i + size] for i in range(0, len(fixture), size)]

        def odd_chunks():
            sizes = [1, 3, 5, 7]
            chunks = []
            offset = 0
            for size in sizes:
                if offset >= len(fixture):
                    break
                chunks.append(fixture[offset:offset + size])
                offset += size
            while offset < len(fixture):
                size = min(2047, len(fixture) - offset)
                chunks.append(fixture[offset:offset + size])
                offset += size
            return chunks

        def real_order_chunks():
            data = fixture
            sizes = []
            remaining = len(data)
            pattern = [15360, 23040]
            index = 0
            while remaining > pattern[0]:
                size = pattern[index % 2]
                if remaining - size < 3840:
                    break
                sizes.append(size)
                remaining -= size
                index += 1
            if remaining > 3840:
                sizes.append(remaining - 3840)
                remaining = 3840
            if remaining > 0:
                sizes.append(remaining)
            chunks = []
            offset = 0
            for size in sizes:
                chunks.append(data[offset:offset + size])
                offset += size
            return chunks

        def send_real_order():
            nonlocal response_active
            response_active = True
            send_real("input_text_buffer.committed", item_id=real_item, response_id=real_response)
            send_real("response.created", response={
                "id": real_response, "status": "in_progress"})
            send_real("response.output_item.added", response_id=real_response,
                      output_index=0, item={"id": real_item, "type": "message"})
            send_real("response.content_part.added", response_id=real_response,
                      item_id=real_item, output_index=0, content_index=0,
                      part={"type": "audio"})
            chunks = real_order_chunks()
            index = 0

            def step():
                nonlocal index
                if index < len(chunks):
                    chunk = chunks[index]
                    index += 1
                    state["sent_deltas"] += 1
                    state["sent_bytes"] += len(chunk)
                    self.record({"event": "audio_delta", "id": cid,
                                 "bytes": len(chunk), "total": state["sent_bytes"],
                                 "ts": time.time()})
                    send_real("response.audio.delta", response_id=real_response,
                              item_id=real_item, output_index=0, content_index=0,
                              delta=base64.b64encode(chunk).decode("ascii"))
                    schedule(.008 if index < len(chunks) else .004, step)
                else:
                    response_active = False
                    send_real("response.audio.done", response_id=real_response,
                              item_id=real_item, output_index=0, content_index=0)
                    send_real("response.content_part.done", response_id=real_response,
                              item_id=real_item, output_index=0, content_index=0,
                              part={"type": "audio"})
                    send_real("response.output_item.done", response_id=real_response,
                              output_index=0, item={"id": real_item, "type": "message"})
                    send_real("response.done", response={
                        "id": real_response, "status": "completed"})

            schedule(0, step)

        def open_session():
            if state["closed"]:
                return
            if mode == "real-order":
                send_real("session.created", session={
                    "id": "sess_voice_fixture", "model": "qwen3-tts-flash-realtime",
                    "voice": "Momo"})
            else:
                send_event({"type": "session.created"})

        if mode == "delay":
            schedule(.3, open_session)
        elif mode == "hang-open":
            pass
        else:
            schedule(0, open_session)

        while not state["closed"]:
            now = time.monotonic()
            while pending and pending[0][0] <= now:
                _, _, action = heapq.heappop(pending)
                try:
                    action()
                except Exception:
                    self.record({"event": "closed", "id": cid, "ts": time.time(),
                                 "reason": "send_failed"})
                    state["closed"] = True
                    break
                if state["closed"]:
                    break
                now = time.monotonic()
            if state["closed"]:
                break
            try:
                kind, payload = incoming.get(timeout=.004)
            except queue.Empty:
                continue
            if kind == "close":
                if not state["closed"]:
                    self.record({"event": "closed", "id": cid, "tag": tag, "ts": time.time(),
                                 "reason": payload, "events": state["events"]})
                    state["closed"] = True
                break
            if kind == "ping":
                try:
                    tls.sendall(ws_frame(payload, 10))
                except Exception:
                    state["closed"] = True
                continue
            try:
                obj = json.loads(payload.decode("utf-8"))
            except Exception:
                self.record({"event": "bad_client_frame", "id": cid,
                             "bytes": len(payload), "ts": time.time()})
                send_event({"type": "error", "error": {"code": "bad_json", "message": "fixture"}})
                continue
            if not isinstance(obj, dict):
                continue
            etype = obj.get("type") if isinstance(obj.get("type"), str) else ""
            event_id = obj.get("event_id") if isinstance(obj.get("event_id"), str) else ""
            if not event_id:
                state["missing_event_id"] = True
            elif event_id in state["event_ids"]:
                state["duplicate_event_id"] = True
            else:
                state["event_ids"].add(event_id)
            state["events"].append(etype)
            record = {"event": "client_event", "id": cid, "type": etype,
                      "event_id_ok": bool(event_id), "ts": time.time()}
            if etype == "session.update":
                session = obj.get("session")
                ok = isinstance(session, dict) and session.get("voice") == "Momo" and \
                    session.get("mode") == "commit" and session.get("response_format") == "pcm" and \
                    session.get("sample_rate") == 24000
                state["update_ok"] = ok
                record["update_ok"] = ok
                self.record(record)
                if mode == "early-delta":
                    send_event({"type": "response.audio.delta",
                                "delta": base64.b64encode(b"\x01\x02").decode("ascii")})
                elif mode != "timeout-handshake" and not state["closed"]:
                    if mode == "real-order":
                        send_real("session.updated", session={
                            "id": "sess_voice_fixture", "voice": "Momo", "mode": "commit",
                            "response_format": "pcm", "sample_rate": 24000})
                    else:
                        send_event({"type": "session.updated"})
            elif etype == "input_text_buffer.append":
                text = obj.get("text")
                state["append_len"] = len(text) if isinstance(text, str) else 0
                state["append_ok"] = isinstance(text, str) and text == self.expected_text
                record["append_ok"] = state["append_ok"]
                record["append_len"] = state["append_len"]
                self.record(record)
            elif etype == "input_text_buffer.commit":
                state["commit_seen"] = True
                self.record(record)
                if mode == "normal" or mode == "delay":
                    send_chunk_list(fixture_chunks(2048), .002, on_done=finish_audio)
                elif mode == "done-close":
                    send_chunk_list(fixture_chunks(2048), .002,
                                    on_done=lambda: finish_audio(close_immediately=True))
                elif mode == "done-hang":
                    send_chunk_list(fixture_chunks(2048), .002, on_done=finish_audio)
                elif mode == "done-failed":
                    send_chunk_list(fixture_chunks(4096)[:1], .002,
                                    on_done=lambda: finish_audio(status="failed"))
                elif mode == "done-no-audio-done":
                    send_chunk_list(fixture_chunks(2048), .002,
                                    on_done=lambda: finish_audio(include_audio_done=False))
                elif mode == "bad-done-order":
                    send_event({"type": "response.audio.done"})
                    send_event({"type": "response.done", "response": {"status": "completed"}})
                elif mode == "early-delta":
                    pass
                elif mode == "real-order":
                    send_real_order()
                elif mode == "gap-ok":
                    send_chunk_list(fixture_chunks((len(fixture) + 2) // 3), .5,
                                    on_done=finish_audio)
                elif mode == "single":
                    send_chunk_list([fixture], .002, on_done=finish_audio)
                elif mode == "slow":
                    send_chunk_list(fixture_chunks(1024), .06, on_done=finish_audio)
                elif mode == "odd":
                    send_chunk_list(odd_chunks(), .002, on_done=finish_audio)
                elif mode == "odd-tail":
                    send_chunk_list(odd_chunks(), .002, extra=b"\x7f", on_done=finish_audio)
                elif mode == "timeout-stream":
                    send_chunk_list(fixture_chunks(4096)[:1], .002)
                elif mode == "error":
                    send_event({"type": "error", "error": {"code": "mock_error", "message": "fixture"}})
                elif mode == "error-mid":
                    response_active = True
                    send_chunk_list(fixture_chunks(4096)[:1], .002)
                    schedule(.02, lambda: send_event(
                        {"type": "error", "error": {"code": "mock_mid_error", "message": "fixture"}}))
                elif mode == "abort":
                    send_chunk_list(fixture_chunks(4096)[:1], .002)
                    schedule(.02, lambda: (tls.shutdown(socket.SHUT_RDWR), tls.close(),
                                           state.__setitem__("closed", True),
                                           self.record({"event": "closed", "id": cid,
                                                        "ts": time.time(),
                                                        "reason": "abort_mid_stream"})))
                elif mode == "badjson":
                    schedule(.01, lambda: send_text(tls, b"{"))
                elif mode == "badaudio":
                    schedule(.01, lambda: send_event({"type": "response.audio.delta", "delta": "!!!"}))
                elif mode == "timeout-handshake":
                    pass
                else:
                    send_chunk_list(fixture_chunks(2048), .002, on_done=finish_audio)
            elif etype == "session.finish":
                state["finish_seen"] = True
                self.record(record)
                if mode not in ("error", "error-mid", "abort", "badaudio", "badjson",
                                "done-close", "done-hang") and \
                        not response_failed:
                    if mode == "real-order":
                        send_real("session.finished")
                    else:
                        send_event({"type": "session.finished"})
                    close_after(.02)
            else:
                self.record(record)
        if not state["closed"]:
            self.record({"event": "closed", "id": cid, "tag": tag, "ts": time.time(),
                         "reason": "loop_exit", "events": state["events"]})
        else:
            self.record({"event": "summary", "id": cid, "mode": mode, "tag": tag,
                         "events": state["events"], "update_ok": state["update_ok"],
                         "append_ok": state["append_ok"], "append_len": state["append_len"],
                         "commit_seen": state["commit_seen"], "finish_seen": state["finish_seen"],
                         "duplicate_event_id": state["duplicate_event_id"],
                         "missing_event_id": state["missing_event_id"],
                         "real_metadata_ok": state["real_metadata_ok"],
                         "sent_deltas": state["sent_deltas"], "sent_bytes": state["sent_bytes"],
                         "ts": time.time()})
        try:
            tls.close()
        except Exception:
            pass

    def serve(self):
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(32)
        self.port = listener.getsockname()[1]
        info = {"port": self.port, "host": "127.0.0.1"}
        with open(self.args.info, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(info))
            handle.flush()
        while True:
            try:
                conn, address = listener.accept()
            except OSError:
                break
            threading.Thread(target=self.handle, args=(conn, address), daemon=True).start()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--cert", required=True)
    parser.add_argument("--keyfile", required=True)
    parser.add_argument("--info", required=True)
    parser.add_argument("--log", required=True)
    parser.add_argument("--key-env", default="AETHERIA_VOICE_TEST_KEY")
    parser.add_argument("--text-env", default="AETHERIA_VOICE_FIXTURE_TEXT")
    args = parser.parse_args()
    Server(args).serve()


if __name__ == "__main__":
    main()
