import base64
from collections import deque
import json
import unittest
from unittest import mock

import dashscope_asr
from dashscope_asr import (
    AsrCredentialRequiredError,
    AsrTransportDisabledError,
    DASHSCOPE_ASR_INPUT_AUDIO_FORMAT,
    DASHSCOPE_ASR_LANGUAGE,
    DASHSCOPE_ASR_MODEL,
    DASHSCOPE_ASR_REALTIME_URL,
    DASHSCOPE_ASR_SAMPLE_RATE,
    DASHSCOPE_ASR_SERVICE,
    DashScopeAsrConnectError,
    DashScopeAsrError,
    DashScopeAsrRealtimeTransport,
)
from streaming_asr import (
    AsrConfig,
    AsrRequest,
    AsrScript,
    AsrSession,
    AsrTransportEvent,
    ScriptedAsrTransport,
    StreamingAsrTransport,
)
from voice_engine import PcmFormat
from ws_client import WebSocketClosedError, WebSocketConnectionError, WebSocketHandshakeError

FMT16 = PcmFormat(sample_rate=16000)
FMT24 = PcmFormat(sample_rate=24000)
REF_TEXT = "你好，今天阳光很好。我们出发吧。"


class FakeAsrWs:
    def __init__(self):
        self.incoming = deque()
        self.sent = []
        self.close_calls = []
        self.closed_flag = False
        self.peer_closed = False
        self.send_error = None
        self.recv_error = None

    def push(self, item):
        if isinstance(item, str):
            self.incoming.append(item)
        else:
            self.incoming.append(json.dumps(item, ensure_ascii=False))
        return self

    def send_text(self, text):
        if self.send_error is not None:
            raise self.send_error
        self.sent.append(json.loads(text))

    def recv_text(self, timeout=0.0):
        if self.recv_error is not None:
            raise self.recv_error
        if self.incoming:
            return self.incoming.popleft()
        if self.peer_closed:
            raise WebSocketClosedError("peer closed")
        return None

    def close(self, code=1000, reason=""):
        self.close_calls.append((code, reason))
        self.closed_flag = True


class FakeAsrFactory:
    def __init__(self, sockets=None):
        self.sockets = list(sockets or [])
        self.calls = []
        self.error = None
        self.return_object = None

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        if self.error is not None:
            raise self.error
        if self.return_object is not None:
            return self.return_object
        if self.sockets:
            return self.sockets.pop(0)
        raise AssertionError("no fake socket provided")


def _session_created(**overrides):
    session = {
        "id": "sess_sentinel_id",
        "object": "realtime.session",
        "model": DASHSCOPE_ASR_MODEL,
        "input_audio_format": "pcm",
        "sample_rate": 16000,
        "turn_detection": None,
        "input_audio_transcription": {"language": "zh"},
    }
    session.update(overrides)
    return {
        "event_id": "evt_sentinel_created",
        "type": "session.created",
        "session": session,
    }


def _session_updated(**overrides):
    event = _session_created(**overrides)
    event["type"] = "session.updated"
    return event


def _request(gen=1):
    return AsrRequest(
        recognition_generation=gen,
        turn_id="synthetic-turn",
        utterance_id=0,
        start_sample=0,
        end_sample=320,
        start_ms=0.0,
        end_ms=20.0,
        pcm_format=FMT16,
    )


def _make(observer=None, ws_list=None, *, enabled=True, max_buffered_audio_bytes=4 * 1024 * 1024):
    ws = FakeAsrWs()
    factory = FakeAsrFactory(ws_list or [ws])
    adapter = DashScopeAsrRealtimeTransport(
        enabled=enabled,
        websocket_factory=factory,
        observer=observer,
        max_buffered_audio_bytes=max_buffered_audio_bytes,
    )
    events = []
    return adapter, ws, factory, events


def _open(adapter, ws, events, gen=1, credential="sk-synthetic-test-credential"):
    request = _request(gen)
    adapter.open(request, events.append, credential=credential)
    return request


def _handshake(adapter, ws, events, gen=1, credential="sk-synthetic-test-credential"):
    request = _open(adapter, ws, events, gen, credential)
    ws.push(_session_created())
    adapter.poll()
    ws.push(_session_updated())
    adapter.poll()
    return request


class _OrderLog:
    def __init__(self):
        self.entries = []

    def observer(self, event):
        kind = event.get("kind")
        if kind == "server_event":
            self.entries.append("server:" + str(event.get("name")))
        elif kind == "client_event":
            self.entries.append("client:" + str(event.get("name")))
        elif kind == "handshake":
            self.entries.append("handshake:" + str(event.get("state")))
        elif kind == "abort":
            self.entries.append("abort:" + str(event.get("code")))
        elif kind == "cancel":
            self.entries.append("cancel:" + str(event.get("reason")))

    def emit(self, event):
        self.entries.append("emit:" + event.type)


class AdapterConfigAndSecurityTests(unittest.TestCase):
    def test_fixed_constants_default_disabled_repr_and_properties(self):
        self.assertEqual(DASHSCOPE_ASR_SERVICE, "dashscope-cn-beijing")
        self.assertEqual(DASHSCOPE_ASR_MODEL, "qwen3-asr-flash-realtime")
        self.assertEqual(
            DASHSCOPE_ASR_REALTIME_URL,
            "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime",
        )
        self.assertEqual(DASHSCOPE_ASR_SAMPLE_RATE, 16000)
        self.assertEqual(DASHSCOPE_ASR_LANGUAGE, "zh")
        self.assertEqual(DASHSCOPE_ASR_INPUT_AUDIO_FORMAT, "pcm")
        ws = FakeAsrWs()
        factory = FakeAsrFactory([ws])
        adapter = DashScopeAsrRealtimeTransport(websocket_factory=factory)
        self.assertFalse(adapter.enabled)
        self.assertEqual(adapter.model, "qwen3-asr-flash-realtime")
        self.assertEqual(adapter.endpoint, DASHSCOPE_ASR_REALTIME_URL)
        self.assertEqual(adapter.service, "dashscope-cn-beijing")
        self.assertEqual(adapter.sample_rate, 16000)
        self.assertEqual(adapter.language, "zh")
        self.assertTrue(adapter.accepts_call_credential)
        with self.assertRaises(AsrTransportDisabledError):
            adapter.open(_request(), lambda e: None, credential="sk-x")
        self.assertEqual(factory.calls, [])
        self.assertNotIn("sk-", repr(adapter))
        self.assertIn("qwen3-asr-flash-realtime", repr(adapter))
        with self.assertRaises(AsrTransportDisabledError):
            DashScopeAsrRealtimeTransport(enabled=False).open(
                _request(), lambda e: None, credential="sk-x"
            )
        with self.assertRaises(ValueError):
            DashScopeAsrRealtimeTransport(enabled="yes")
        with self.assertRaises(TypeError):
            DashScopeAsrRealtimeTransport(observer=object())
        with self.assertRaises(ValueError):
            DashScopeAsrRealtimeTransport(max_buffered_audio_bytes=0)

    def test_open_validation_credentials_headers_and_sanitized_factory_errors(self):
        adapter, ws, factory, events = _make()
        for bad_fmt in (
            FMT24,
            PcmFormat(sample_rate=48000),
            PcmFormat(sample_rate=8000),
        ):
            req = AsrRequest(1, "t", 0, 0, 320, 0.0, 20.0, bad_fmt)
            with self.assertRaises(DashScopeAsrError):
                adapter.open(req, events.append, credential="sk-test")
        self.assertEqual(factory.calls, [])
        with self.assertRaises(DashScopeAsrError):
            adapter.open(object(), events.append, credential="sk-test")
        with self.assertRaises(DashScopeAsrError):
            adapter.open(_request(), object(), credential="sk-test")
        for bad_cred in (None, "", "   ", "a\nb", "a\rb", 123):
            with self.assertRaises(AsrCredentialRequiredError):
                adapter.open(_request(), events.append, credential=bad_cred)
        self.assertEqual(factory.calls, [])

        secret = "sk-test-secret-value-0123456789"
        ws2 = FakeAsrWs()
        factory2 = FakeAsrFactory([ws2])
        factory2.error = RuntimeError(f"Bearer {secret} rejected")
        adapter2 = DashScopeAsrRealtimeTransport(enabled=True, websocket_factory=factory2)
        with self.assertRaises(DashScopeAsrError) as ctx:
            adapter2.open(_request(), events.append, credential=secret)
        self.assertNotIn(secret, str(ctx.exception))
        self.assertNotIn("Bearer", str(ctx.exception))
        self.assertNotIn(secret, repr(adapter2))
        self.assertEqual(len(factory2.calls), 1)
        url, headers = factory2.calls[0]
        self.assertEqual(url, DASHSCOPE_ASR_REALTIME_URL)
        self.assertEqual(headers["Authorization"], f"Bearer {secret}")
        self.assertIn("User-Agent", headers)

        invalid_factory = FakeAsrFactory()
        invalid_factory.return_object = object()
        adapter3 = DashScopeAsrRealtimeTransport(enabled=True, websocket_factory=invalid_factory)
        with self.assertRaises(DashScopeAsrError):
            adapter3.open(_request(), events.append, credential=secret)

        # Invalid websocket object with close method gets a 1002 close attempt.
        class NoMethods:
            def __init__(self):
                self.closed = []
            def close(self, code, reason):
                self.closed.append((code, reason))
        bad_ws = NoMethods()
        f4 = FakeAsrFactory()
        f4.return_object = bad_ws
        adapter4 = DashScopeAsrRealtimeTransport(enabled=True, websocket_factory=f4)
        with self.assertRaises(DashScopeAsrError):
            adapter4.open(_request(), events.append, credential=secret)
        self.assertEqual(bad_ws.closed, [(1002, "invalid_websocket")])

    def test_default_factory_uses_stdlib_websocket_fixed_url_and_bearer_header(self):
        secret = "sk-default-factory-secret"
        ws = FakeAsrWs()
        adapter = DashScopeAsrRealtimeTransport(enabled=True)
        with mock.patch.object(
            dashscope_asr.StdlibWebSocket, "connect", return_value=ws
        ) as connect:
            adapter.open(_request(), lambda e: None, credential=secret)
        self.assertEqual(connect.call_count, 1)
        args, kwargs = connect.call_args
        self.assertEqual(args[0], DASHSCOPE_ASR_REALTIME_URL)
        self.assertEqual(args[1]["Authorization"], f"Bearer {secret}")
        adapter.close()
        self.assertTrue(ws.closed_flag)

    def test_observer_exceptions_are_swallowed_and_facts_never_include_raw_values(self):
        def bad_observer(event):
            raise RuntimeError("observer must not break adapter")

        ws = FakeAsrWs()
        factory = FakeAsrFactory([ws])
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=factory, observer=bad_observer
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.push(_session_created())
        adapter.poll()
        self.assertEqual([e["type"] for e in ws.sent], ["session.update"])

        observed = []
        ws2 = FakeAsrWs()
        factory2 = FakeAsrFactory([ws2])
        adapter2 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=factory2, observer=observed.append
        )
        events2 = []
        adapter2.open(_request(), events2.append, credential="sk-x")
        ws2.push(_session_created()).push(_session_updated())
        adapter2.poll()
        adapter2.send_audio(1, b"\x00\x01" * 320)
        adapter2.end_audio(1)
        ws2.push(
            {
                "type": "input_audio_buffer.committed",
                "item_id": "RAW_ITEM_SENTINEL",
            }
        ).push(
            {
                "type": "conversation.item.created",
                "item": {"id": "RAW_ITEM_SENTINEL", "type": "message"},
            }
        ).push(
            {
                "type": "conversation.item.input_audio_transcription.text",
                "item_id": "RAW_ITEM_SENTINEL",
                "text": "RAW_TEXT_SENTINEL",
                "stash": "RAW_STASH_SENTINEL",
            }
        ).push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "item_id": "RAW_ITEM_SENTINEL",
                "transcript": "RAW_TRANSCRIPT_SENTINEL",
            }
        ).push({"type": "session.finished"})
        adapter2.poll()
        text = json.dumps(observed, ensure_ascii=False)
        for forbidden in (
            "RAW_ITEM_SENTINEL",
            "RAW_TEXT_SENTINEL",
            "RAW_STASH_SENTINEL",
            "RAW_TRANSCRIPT_SENTINEL",
            "sk-x",
        ):
            self.assertNotIn(forbidden, text)
        for event in observed:
            if event.get("kind") == "server_event":
                for key, value in event["facts"]["fields"].items():
                    self.assertIsInstance(value, bool, (event.get("name"), key))
                for key, value in event["facts"]["enums"].items():
                    self.assertTrue(
                        isinstance(value, bool)
                        or (isinstance(value, str) and len(value) <= 32),
                        (event.get("name"), key, value),
                    )


class AdapterProtocolTests(unittest.TestCase):
    def test_handshake_queue_flush_order_commit_finish_once(self):
        observed = []
        ws = FakeAsrWs()
        factory = FakeAsrFactory([ws])
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=factory, observer=observed.append
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        self.assertEqual(ws.sent, [])
        adapter.send_audio(1, b"\x01\x00" * 160)
        adapter.send_audio(1, b"\x02\x00" * 160)
        adapter.end_audio(1)
        self.assertEqual(ws.sent, [])  # nothing before session.created/updated
        ws.push(_session_created())
        adapter.poll()
        self.assertEqual([e["type"] for e in ws.sent], ["session.update"])
        update = ws.sent[0]
        self.assertEqual(
            update["session"],
            {
                "input_audio_format": "pcm",
                "sample_rate": 16000,
                "input_audio_transcription": {"language": "zh"},
                "turn_detection": None,
            },
        )
        self.assertNotIn("prompt", json.dumps(update))
        self.assertNotIn(REF_TEXT, json.dumps(update, ensure_ascii=False))
        ws.push(_session_updated())
        adapter.poll()
        self.assertEqual(
            [e["type"] for e in ws.sent],
            [
                "session.update",
                "input_audio_buffer.append",
                "input_audio_buffer.append",
                "input_audio_buffer.commit",
                "session.finish",
            ],
        )
        appends = [e for e in ws.sent if e["type"] == "input_audio_buffer.append"]
        self.assertEqual(
            [base64.b64decode(e["audio"], validate=True) for e in appends],
            [b"\x01\x00" * 160, b"\x02\x00" * 160],
        )
        event_ids = [e["event_id"] for e in ws.sent]
        self.assertEqual(len(event_ids), len(set(event_ids)))
        # Duplicate end_audio is idempotent: no duplicate commit/finish.
        adapter.end_audio(1)
        self.assertEqual([e["type"] for e in ws.sent].count("input_audio_buffer.commit"), 1)
        self.assertEqual([e["type"] for e in ws.sent].count("session.finish"), 1)
        client_events = [e["name"] for e in observed if e.get("kind") == "client_event"]
        self.assertEqual(
            client_events,
            [
                "session.update",
                "input_audio_buffer.append",
                "input_audio_buffer.append",
                "input_audio_buffer.commit",
                "session.finish",
            ],
        )
        handshake_states = {
            e["state"] for e in observed if e.get("kind") == "handshake"
        }
        self.assertTrue(
            {
                "websocket_connected",
                "session_created",
                "session_updated",
                "commit_sent",
                "session_finish_sent",
            }.issubset(handshake_states)
        )

    def test_previews_text_plus_stash_not_accumulated_and_final_deferred_until_session_finished(self):
        log = _OrderLog()
        ws = FakeAsrWs()
        factory = FakeAsrFactory([ws])
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=factory, observer=log.observer
        )
        events = []
        adapter.open(_request(), lambda e: (events.append(e), log.emit(e)), credential="sk-x")
        ws.push(_session_created())
        adapter.poll()
        ws.push(_session_updated())
        adapter.poll()
        adapter.send_audio(1, b"\x03\x00" * 320)
        adapter.end_audio(1)
        ws.push(
            {
                "type": "input_audio_buffer.committed",
                "item_id": "item_1",
            }
        ).push(
            {
                "type": "conversation.item.created",
                "item": {"id": "item_1", "type": "message"},
            }
        ).push(
            {
                "type": "conversation.item.input_audio_transcription.text",
                "item_id": "item_1",
                "text": "你好，",
                "stash": "今天",
            }
        ).push(
            {
                "type": "conversation.item.input_audio_transcription.text",
                "item_id": "item_1",
                "text": "你好，今天",
                "stash": "阳光很好。",
            }
        ).push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "item_id": "item_1",
                "transcript": REF_TEXT,
            }
        )
        adapter.poll()
        partials = [e for e in events if e.type == "partial"]
        self.assertEqual(
            [e.text for e in partials], ["你好，今天", "你好，今天阳光很好。"]
        )
        self.assertEqual([e.type for e in events], ["partial", "partial"])
        self.assertFalse(ws.closed_flag)
        log.entries.clear()
        # session.finished arrives in a later poll; final must wait and only
        # follow the observed server end event + socket close.
        ws.push({"type": "session.finished"})
        adapter.poll()
        finals = [e for e in events if e.type == "final"]
        self.assertEqual(len(finals), 1)
        self.assertEqual(finals[0].text, REF_TEXT)
        self.assertEqual(
            log.entries,
            [
                "server:session.finished",
                "handshake:session_finished",
                "handshake:websocket_closed",
                "emit:final",
            ],
        )
        self.assertEqual(ws.close_calls, [(1000, "finished")])
        self.assertEqual(len(partials), 2)
        self.assertEqual(partials[0].sequence + 1, partials[1].sequence)
        self.assertGreater(finals[0].sequence, partials[1].sequence)
        # No duplicate events after final/session close.
        adapter.poll()
        ws.push({"type": "session.finished"})
        adapter.poll()
        self.assertEqual(len([e for e in events if e.type == "final"]), 1)

    def test_session_created_defaults_tolerated_and_missing_updated_fields_compatible(self):
        # Pre-update server defaults (different language/turn detection/format/
        # sample rate) must not abort before session.update; only model identity
        # is checked on session.created.
        ws = FakeAsrWs()
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws])
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.push(
            _session_created(
                input_audio_format="mp3",
                sample_rate=8000,
                turn_detection={"type": "server_vad"},
                input_audio_transcription={"language": "en"},
            )
        )
        adapter.poll()
        self.assertEqual(events, [])
        self.assertEqual([e["type"] for e in ws.sent], ["session.update"])
        # session.updated with only the model field present is accepted
        # (missing optional config fields are tolerated, mismatches rejected).
        ws.push({"type": "session.updated", "session": {"model": DASHSCOPE_ASR_MODEL}})
        adapter.poll()
        adapter.send_audio(1, b"\x00\x00" * 320)
        adapter.end_audio(1)
        ws.push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": REF_TEXT,
            }
        ).push({"type": "session.finished"})
        adapter.poll()
        self.assertEqual([e.type for e in events], ["final"])
        self.assertEqual(events[0].text, REF_TEXT)

    def test_preview_without_stash_defaults_empty_and_missing_both_fails(self):
        ws = FakeAsrWs()
        factory = FakeAsrFactory([ws])
        adapter = DashScopeAsrRealtimeTransport(enabled=True, websocket_factory=factory)
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.push(_session_created()).push(_session_updated())
        adapter.poll()
        adapter.send_audio(1, b"\x00\x00" * 320)
        adapter.end_audio(1)
        ws.push(
            {
                "type": "conversation.item.input_audio_transcription.text",
                "text": "only-text",
            }
        ).push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": "only-text",
            }
        ).push({"type": "session.finished"})
        adapter.poll()
        self.assertEqual([e.text for e in events if e.type == "partial"], ["only-text"])
        self.assertEqual([e.text for e in events if e.type == "final"], ["only-text"])

        ws2 = FakeAsrWs()
        adapter2 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws2])
        )
        events2 = []
        adapter2.open(_request(), events2.append, credential="sk-x")
        ws2.push(_session_created()).push(_session_updated())
        adapter2.poll()
        adapter2.send_audio(1, b"\x00\x00" * 320)
        adapter2.end_audio(1)
        ws2.push(
            {"type": "conversation.item.input_audio_transcription.text", "item_id": "x"}
        )
        adapter2.poll()
        self.assertEqual([e.type for e in events2], ["error"])
        self.assertEqual(events2[0].code, "protocol_error")
        self.assertEqual(ws2.close_calls[-1][0], 1011)

    def test_audio_buffer_limit_empty_end_invalid_pcm_and_send_after_end(self):
        # Pending-buffer limit before session.updated.
        ws = FakeAsrWs()
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True,
            websocket_factory=FakeAsrFactory([ws]),
            max_buffered_audio_bytes=4,
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        adapter.send_audio(1, b"\x01\x00\x02\x00")  # 4 bytes queued
        with self.assertRaises(DashScopeAsrError):
            adapter.send_audio(1, b"\x03\x00")
        self.assertEqual([e.type for e in events], ["error"])
        self.assertEqual(events[0].code, "audio_buffer_limit_exceeded")
        self.assertEqual(ws.close_calls[-1][0], 1011)
        self.assertEqual(ws.sent, [])

        # Empty end_audio.
        ws2 = FakeAsrWs()
        adapter2 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws2])
        )
        events2 = []
        adapter2.open(_request(), events2.append, credential="sk-x")
        with self.assertRaises(DashScopeAsrError):
            adapter2.end_audio(1)
        self.assertEqual([e.code for e in events2], ["empty_audio"])
        self.assertEqual(ws2.sent, [])
        self.assertEqual(ws2.close_calls[-1][0], 1011)

        # Invalid odd PCM chunk does not send; send after end aborts.
        ws3 = FakeAsrWs()
        adapter3 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws3])
        )
        events3 = []
        adapter3.open(_request(), events3.append, credential="sk-x")
        with self.assertRaises(DashScopeAsrError):
            adapter3.send_audio(1, b"\x01\x02\x03")
        ws3.push(_session_created()).push(_session_updated())
        adapter3.poll()
        adapter3.send_audio(1, b"\x00\x00" * 320)
        adapter3.end_audio(1)
        with self.assertRaises(DashScopeAsrError):
            adapter3.send_audio(1, b"\x00\x00" * 320)
        self.assertEqual([e.code for e in events3], ["audio_sent_after_end"])
        self.assertEqual(ws3.close_calls[-1][0], 1011)

    def test_server_error_and_transcription_failed_sanitized(self):
        secret_message = "SECRET_UPSTREAM_MESSAGE sk-live-secret"
        ws = FakeAsrWs()
        observer = []
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True,
            websocket_factory=FakeAsrFactory([ws]),
            observer=observer.append,
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.push(_session_created()).push(_session_updated())
        adapter.poll()
        adapter.send_audio(1, b"\x00\x00" * 320)
        adapter.end_audio(1)
        ws.push(
            {
                "event_id": "RAW_EVENT_SENTINEL",
                "type": "error",
                "error": {"code": "rate_limit_exceeded", "message": secret_message},
            }
        )
        adapter.poll()
        self.assertEqual([e.type for e in events], ["error"])
        self.assertEqual(events[0].code, "rate_limit_exceeded")
        self.assertEqual(events[0].text, "")
        self.assertEqual(ws.close_calls[-1][0], 1011)
        serialized = json.dumps(events, default=lambda o: o.__dict__) + json.dumps(observer)
        self.assertNotIn(secret_message, serialized)
        self.assertNotIn("RAW_EVENT_SENTINEL", serialized)
        abort_codes = [e["code"] for e in observer if e.get("kind") == "abort"]
        self.assertEqual(abort_codes, ["other"])

        # Unsafe code normalizes to server_error; message discarded.
        ws2 = FakeAsrWs()
        adapter2 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws2])
        )
        events2 = []
        adapter2.open(_request(), events2.append, credential="sk-x")
        ws2.push(_session_created()).push(_session_updated())
        adapter2.poll()
        adapter2.send_audio(1, b"\x00\x00" * 320)
        adapter2.end_audio(1)
        ws2.push(
            {
                "type": "error",
                "error": {"code": "bad code! <x>", "message": secret_message},
            }
        )
        adapter2.poll()
        self.assertEqual(events2[0].code, "server_error")
        self.assertNotIn(secret_message, repr(events2))

        # transcription.failed becomes error without raw message/transcript.
        ws3 = FakeAsrWs()
        adapter3 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws3])
        )
        events3 = []
        adapter3.open(_request(), events3.append, credential="sk-x")
        ws3.push(_session_created()).push(_session_updated())
        adapter3.poll()
        adapter3.send_audio(1, b"\x00\x00" * 320)
        adapter3.end_audio(1)
        ws3.push(
            {
                "type": "conversation.item.input_audio_transcription.failed",
                "error": {"code": "transcription_failed", "message": secret_message},
            }
        )
        adapter3.poll()
        self.assertEqual([(e.type, e.code) for e in events3], [("error", "transcription_failed")])
        self.assertNotIn(secret_message, repr(events3))

    def test_protocol_mismatches_and_unexpected_events(self):
        def run_case(prepare, push_events, expected_code):
            ws = FakeAsrWs()
            adapter = DashScopeAsrRealtimeTransport(
                enabled=True, websocket_factory=FakeAsrFactory([ws])
            )
            events = []
            adapter.open(_request(), events.append, credential="sk-x")
            if prepare:
                prepare(ws, adapter)
            for event in push_events:
                ws.push(event)
            adapter.poll()
            self.assertEqual(
                [e.type for e in events].count("error"),
                1,
                (expected_code, events),
            )
            self.assertEqual(events[-1].code, expected_code)
            self.assertTrue(ws.closed_flag)
            self.assertTrue(any(code == 1011 for code, _ in ws.close_calls))

        run_case(None, [_session_created(model="wrong-model")], "model_mismatch")
        run_case(
            None,
            [_session_created(), _session_created()],
            "duplicate_session_created",
        )
        run_case(
            None,
            [_session_updated()],
            "session_updated_before_update",
        )

        def created(ws, adapter):
            ws.push(_session_created())
            adapter.poll()

        run_case(created, [_session_updated(), _session_updated()], "duplicate_session_updated")
        run_case(created, [_session_updated(input_audio_format="mp3")], "format_mismatch")
        run_case(created, [_session_updated(sample_rate=8000)], "sample_rate_mismatch")
        run_case(created, [_session_updated(turn_detection={})], "turn_detection_mismatch")
        run_case(
            created,
            [_session_updated(input_audio_transcription=["zh"])],
            "transcription_config_mismatch",
        )
        run_case(
            created,
            [_session_updated(input_audio_transcription={"language": "en"})],
            "language_mismatch",
        )
        run_case(
            created,
            [{"type": "input_audio_buffer.committed"}],
            "protocol_error",
        )
        run_case(
            None,
            [_session_created(), {"type": "session.finished"}],
            "protocol_error",  # not updated -> generic protocol guard before finished
        )
        run_case(created, ["not json"], "invalid_json")
        run_case(created, [{"no_type": True}], "protocol_error")

        def ready(ws, adapter):
            ws.push(_session_created())
            adapter.poll()
            ws.push(_session_updated())
            adapter.poll()

        run_case(
            ready,
            [{"type": "response.created"}],
            "unexpected_server_event",
        )
        run_case(
            ready,
            [{"type": "session.finished"}],
            "session_finished_before_finish",
        )
        run_case(
            ready,
            [{"type": "input_audio_buffer.committed"}],
            "protocol_error",
        )
        run_case(
            ready,
            [{"type": "conversation.item.input_audio_transcription.completed", "transcript": "x"}],
            "completed_before_commit",
        )

        def ended(ws, adapter):
            ws.push(_session_created())
            adapter.poll()
            ws.push(_session_updated())
            adapter.poll()
            adapter.send_audio(1, b"\x00\x00" * 320)
            adapter.end_audio(1)

        run_case(
            ended,
            [{"type": "input_audio_buffer.committed", "item_id": "i"}]
            + [{"type": "input_audio_buffer.committed", "item_id": "i"}],
            "duplicate_committed",
        )
        run_case(
            ended,
            [{"type": "conversation.item.input_audio_transcription.completed"}],
            "protocol_error",
        )
        run_case(
            ended,
            [
                {"type": "conversation.item.input_audio_transcription.completed", "transcript": "a"},
                {"type": "conversation.item.input_audio_transcription.completed", "transcript": "b"},
            ],
            "duplicate_completed",
        )
        run_case(
            ended,
            [
                {"type": "conversation.item.input_audio_transcription.completed", "transcript": "a"},
                {"type": "conversation.item.input_audio_transcription.text", "text": "late"},
            ],
            "preview_after_completed",
        )
        run_case(
            ended,
            [{"type": "session.finished"}],
            "session_finished_before_completed",
        )

    def test_completed_without_session_finished_then_peer_close_is_not_success(self):
        ws = FakeAsrWs()
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws])
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.push(_session_created()).push(_session_updated())
        adapter.poll()
        adapter.send_audio(1, b"\x00\x00" * 320)
        adapter.end_audio(1)
        ws.push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": REF_TEXT,
            }
        )
        adapter.poll()
        self.assertEqual([e.type for e in events], [])
        self.assertFalse(ws.closed_flag)
        ws.peer_closed = True
        adapter.poll()
        self.assertEqual([(e.type, e.code) for e in events], [("error", "connection_closed")])
        self.assertEqual([e.type for e in events].count("final"), 0)

    def test_send_receive_peer_errors_are_sanitized_and_close_socket(self):
        secret = "sk-send-secret-sentinel"
        ws = FakeAsrWs()
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws])
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.send_error = RuntimeError(f"send failed Bearer {secret}")
        ws.push(_session_created())
        adapter.poll()
        self.assertEqual([(e.type, e.code) for e in events], [("error", "websocket_send_failed")])
        self.assertNotIn(secret, repr(events))
        self.assertTrue(ws.closed_flag)

        ws2 = FakeAsrWs()
        adapter2 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws2])
        )
        events2 = []
        adapter2.open(_request(), events2.append, credential="sk-x")
        ws2.recv_error = RuntimeError(f"recv failed Bearer {secret}")
        adapter2.poll()
        self.assertEqual([(e.type, e.code) for e in events2], [("error", "websocket_receive_failed")])
        self.assertNotIn(secret, repr(events2))
        self.assertTrue(ws2.closed_flag)

        ws3 = FakeAsrWs()
        adapter3 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws3])
        )
        events3 = []
        adapter3.open(_request(), events3.append, credential="sk-x")
        ws3.peer_closed = True
        adapter3.poll()
        self.assertEqual([(e.type, e.code) for e in events3], [("error", "connection_closed")])
        self.assertTrue(ws3.closed_flag)

    def test_cancel_close_late_events_and_cross_generation_isolation(self):
        ws1, ws2 = FakeAsrWs(), FakeAsrWs()
        observer = []
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True,
            websocket_factory=FakeAsrFactory([ws1, ws2]),
            observer=observer.append,
        )
        events = []
        adapter.open(_request(1), events.append, credential="sk-one")
        ws1.push(_session_created())
        adapter.poll()
        adapter.cancel(1, "user_cancel")
        self.assertEqual(ws1.close_calls, [(1000, "user_cancel")])
        self.assertIn("cancel", [e.get("kind") for e in observer])
        self.assertEqual(events, [])
        # Late events on generation 1 are never delivered or polled.
        ws1.push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": "LATE_SHOULD_NOT_DELIVER",
            }
        ).push({"type": "session.finished"})
        adapter.poll()
        self.assertEqual(events, [])
        # Stale cancel of generation 1 must not affect new generation 2.
        adapter.open(_request(2), events.append, credential="sk-two")
        adapter.cancel(1, "stale_cancel")
        adapter.cancel("bad", "stale_cancel")
        ws2.push(_session_created()).push(_session_updated())
        adapter.poll()
        adapter.send_audio(2, b"\x00\x00" * 320)
        adapter.end_audio(2)
        ws2.push(
            {"type": "conversation.item.input_audio_transcription.completed", "transcript": "gen2"}
        ).push({"type": "session.finished"})
        adapter.poll()
        finals = [e for e in events if e.type == "final"]
        self.assertEqual([(e.recognition_generation, e.text) for e in finals], [(2, "gen2")])
        adapter.close()
        self.assertTrue(ws2.closed_flag)
        ws2.push({"type": "conversation.item.input_audio_transcription.text", "text": "after-close"})
        adapter.poll()
        self.assertEqual([e for e in events if e.type == "partial"], [])
        with self.assertRaises(DashScopeAsrError):
            adapter.open(_request(3), events.append, credential="sk-three")


class AsrSessionAdapterReuseTests(unittest.TestCase):
    def test_asr_session_queue_limit_overload_with_adapter(self):
        ws1 = FakeAsrWs()
        factory = FakeAsrFactory([ws1])
        adapter = DashScopeAsrRealtimeTransport(enabled=True, websocket_factory=factory)
        session = AsrSession(
            adapter,
            FMT16,
            config=AsrConfig(
                audio_chunk_ms=20,
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=0,
            ),
        )
        gen1 = session.open_utterance(
            turn_id="t",
            utterance_id=0,
            start_sample=0,
            transport_credential="sk-first-secret",
        )
        self.assertEqual(gen1, 1)
        self.assertEqual(len(factory.calls), 1)
        gen2 = session.open_utterance(turn_id="t2", utterance_id=1, start_sample=0)
        results = session.poll_results()
        self.assertEqual(gen2, 2)
        self.assertEqual(len(factory.calls), 1)
        terminal = [r for r in session.results if r.terminal]
        self.assertEqual(len(terminal), 1)
        self.assertEqual((terminal[0].recognition_generation, terminal[0].state, terminal[0].error_code), (2, "failed", "overload"))
        self.assertNotIn("sk-first-secret", repr(session.results))
        self.assertNotIn("sk-first-secret", repr(session.diagnostics()))
        session.cancel_all("done")
        session.close()
        self.assertTrue(ws1.closed_flag)

    def test_asr_session_final_timeout_cancels_adapter_and_closes_socket(self):
        ws = FakeAsrWs()
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws])
        )
        session = AsrSession(
            adapter,
            FMT16,
            config=AsrConfig(
                audio_chunk_ms=20,
                final_timeout_ms=40,
                max_active_recognitions=1,
                max_pending_utterances=0,
            ),
        )
        gen = session.open_utterance(
            turn_id="t",
            utterance_id=0,
            start_sample=0,
            transport_credential="sk-timeout-secret",
        )
        ws.push(_session_created()).push(_session_updated())
        self.assertEqual(session.poll_results(), [])
        chunk = b"\x01\x00" * 320
        self.assertTrue(session.send_audio_chunk(gen, chunk))
        self.assertTrue(session.end_utterance_audio(gen, end_sample=320))
        # Wait 20ms then 20ms; final_timeout fires at 40ms of deterministic advance.
        self.assertEqual(session.advance(20), [])
        results = session.advance(20)
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].terminal)
        self.assertEqual((results[0].state, results[0].error_code), ("failed", "asr_timeout"))
        self.assertTrue(ws.closed_flag)
        self.assertEqual(ws.close_calls[-1], (1000, "asr_timeout"))
        # Late server events after cancel/timeout are ignored and cannot complete.
        ws.push(
            {"type": "conversation.item.input_audio_transcription.completed", "transcript": "late"}
        ).push({"type": "session.finished"})
        session.poll_results()
        self.assertEqual(len([r for r in session.results if r.terminal]), 1)
        session.close()

    def test_asr_session_forwards_call_credential_once_without_storing(self):
        class RecordingTransport(StreamingAsrTransport):
            accepts_call_credential = True

            def __init__(self):
                self.open_calls = []
                self.emitters = {}
                self.sent = []
                self.ended = []
                self.closed_flag = False

            def open(self, request, emit, *, credential=None):
                self.open_calls.append((request.recognition_generation, credential))
                self.emitters[request.recognition_generation] = emit

            def send_audio(self, generation, pcm):
                self.sent.append((generation, bytes(pcm)))

            def end_audio(self, generation):
                self.ended.append(generation)

            def poll(self):
                return None

            def cancel(self, generation, reason):
                return None

            def close(self):
                self.closed_flag = True

            def finish(self, generation, text):
                self.emitters[generation](
                    AsrTransportEvent(
                        type="final",
                        recognition_generation=generation,
                        text=text,
                        sequence=1,
                    )
                )

        transport = RecordingTransport()
        session = AsrSession(
            transport,
            FMT16,
            config=AsrConfig(
                audio_chunk_ms=20,
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=2,
            ),
        )
        gen1 = session.open_utterance(
            turn_id="t1",
            utterance_id=0,
            start_sample=0,
            transport_credential="cred-one",
        )
        gen2 = session.open_utterance(
            turn_id="t2",
            utterance_id=0,
            start_sample=0,
            transport_credential="cred-two",
        )
        self.assertEqual(transport.open_calls, [(gen1, "cred-one")])
        self.assertTrue(session.send_audio_chunk(gen1, b"\x00\x00" * 320))
        self.assertTrue(session.end_utterance_audio(gen1, end_sample=320))
        transport.finish(gen1, "done")
        results = session.poll_results()
        self.assertEqual([r.text for r in results if r.terminal], ["done"])
        self.assertEqual(
            transport.open_calls, [(gen1, "cred-one"), (gen2, "cred-two")]
        )
        # Credentials never appear in requests/results/diagnostics/repr.
        for obj in (session.results, session.diagnostics(), transport.open_calls[0][0]):
            self.assertNotIn("cred-one", repr(obj))
            self.assertNotIn("cred-two", repr(obj))
        request = AsrRequest(1, "t", 0, 0, 2, 0.0, 1.0, FMT16)
        self.assertFalse(hasattr(request, "credential"))

        # A transport without accepts_call_credential rejects call-time creds.
        plain = ScriptedAsrTransport([AsrScript(final="x")])
        plain_session = AsrSession(plain, FMT16)
        with self.assertRaises(TypeError):
            plain_session.open_utterance(
                turn_id="t",
                utterance_id=0,
                start_sample=0,
                transport_credential="cred-plain",
            )
        self.assertEqual(plain.opened_generations, ())
        plain_session.close()
        session.close()


class AdapterConnectAndPrecommitTests(unittest.TestCase):
    def test_connect_failure_categories_observer_privacy_and_cleanup_error(self):
        cases = [
            (WebSocketHandshakeError("raw 401 SECRET", http_status=401), "http_401", "authentication_failed", 401),
            (WebSocketHandshakeError("raw 403 SECRET", http_status=403), "http_403", "forbidden", 403),
            (WebSocketHandshakeError("raw 429 SECRET", http_status=429), "http_429", "rate_limited", 429),
            (WebSocketHandshakeError("raw 500 SECRET", http_status=500), "http_500", "http_error", 500),
            (WebSocketHandshakeError("raw handshake SECRET"), "handshake_failed", "handshake_failed", None),
            (WebSocketConnectionError("raw tls SECRET", kind="tls"), "tls_error", "tls_error", None),
            (WebSocketConnectionError("raw conn SECRET", kind="connection"), "connection_error", "connection_error", None),
            (RuntimeError("Bearer sk-secret CONNECT_RAW"), "connection_error", "connection_error", None),
            (TimeoutError("raw timeout SECRET"), "connection_timeout", "connection_timeout", None),
        ]
        for error, expected_code, expected_category, expected_status in cases:
            with self.subTest(code=expected_code):
                observer_events = []
                factory = FakeAsrFactory()
                factory.error = error
                adapter = DashScopeAsrRealtimeTransport(
                    enabled=True,
                    websocket_factory=factory,
                    observer=observer_events.append,
                )
                events = []
                with self.assertRaises(DashScopeAsrConnectError) as ctx:
                    adapter.open(_request(), events.append, credential="sk-secret-value")
                exc = ctx.exception
                self.assertEqual(exc.error_code, expected_code)
                self.assertEqual(exc.category, expected_category)
                self.assertEqual(exc.http_status, expected_status)
                self.assertEqual(events, [])
                self.assertEqual(len(observer_events), 1)
                event = observer_events[0]
                self.assertEqual(
                    set(event), {"kind", "code", "category", "http_status"}
                )
                self.assertEqual(event["kind"], "connection_error")
                self.assertEqual(event["code"], expected_code)
                self.assertEqual(event["category"], expected_category)
                self.assertEqual(event["http_status"], expected_status)
                for forbidden in (
                    "SECRET",
                    "sk-secret",
                    "Bearer",
                    "RuntimeError",
                    "TimeoutError",
                    "WebSocketHandshakeError",
                    "WebSocketConnectionError",
                ):
                    self.assertNotIn(forbidden, str(exc))
                    self.assertNotIn(forbidden, repr(exc))
                    self.assertNotIn(forbidden, repr(observer_events))
                adapter.close()

        # Cleanup failure on close is observed as safe cleanup_error, not as a
        # successful websocket_closed event.
        class CloseFailWs(FakeAsrWs):
            def close(self, code=1000, reason=""):
                self.close_calls.append((code, reason))
                raise RuntimeError("SECRET_CLOSE_RAW")

        observer_events = []
        ws = CloseFailWs()
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True,
            websocket_factory=FakeAsrFactory([ws]),
            observer=observer_events.append,
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.push(_session_created()).push(_session_updated())
        adapter.poll()
        adapter.close()
        handshake_states = [
            e.get("state") for e in observer_events if e.get("kind") == "handshake"
        ]
        self.assertNotIn("websocket_closed", handshake_states)
        cleanup_events = [
            e for e in observer_events if e.get("kind") == "cleanup_error"
        ]
        self.assertEqual(cleanup_events, [{"kind": "cleanup_error", "code": "websocket_close_failed"}])
        self.assertNotIn("SECRET_CLOSE_RAW", repr(observer_events))
        self.assertTrue(ws.close_calls)

    def test_precommit_text_is_temporary_partial_never_final(self):
        ws = FakeAsrWs()
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws])
        )
        events = []
        adapter.open(_request(), events.append, credential="sk-x")
        ws.push(_session_created()).push(_session_updated())
        adapter.poll()
        adapter.send_audio(1, b"\x00\x00" * 320)
        # Manual-mode server sends .text before client commit/end_audio.
        ws.push(
            {
                "type": "conversation.item.input_audio_transcription.text",
                "item_id": "item-early",
                "text": "你好，",
                "stash": "今天",
            }
        )
        adapter.poll()
        self.assertEqual([(e.type, e.text) for e in events], [("partial", "你好，今天")])
        self.assertFalse(any(e.type in ("final", "error") for e in events))
        self.assertFalse(ws.closed_flag)
        self.assertFalse(adapter.commit_sent if hasattr(adapter, "commit_sent") else False)
        self.assertEqual(ws.sent[-1]["type"], "input_audio_buffer.append")

        adapter.end_audio(1)
        self.assertEqual(
            [e["type"] for e in ws.sent],
            ["session.update", "input_audio_buffer.append", "input_audio_buffer.commit", "session.finish"],
        )
        ws.push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": REF_TEXT,
            }
        )
        adapter.poll()
        self.assertEqual([e.type for e in events], ["partial"])
        ws.push({"type": "session.finished"})
        adapter.poll()
        self.assertEqual([e.type for e in events], ["partial", "final"])
        self.assertEqual(events[-1].text, REF_TEXT)
        self.assertTrue(ws.closed_flag)

        # completed before commit is still rejected (cannot finalize early);
        # blank completed still requires probe validation, not implicit success.
        ws2 = FakeAsrWs()
        adapter2 = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=FakeAsrFactory([ws2])
        )
        events2 = []
        adapter2.open(_request(), events2.append, credential="sk-x")
        ws2.push(_session_created()).push(_session_updated())
        adapter2.poll()
        ws2.push(
            {
                "type": "conversation.item.input_audio_transcription.completed",
                "transcript": REF_TEXT,
            }
        )
        adapter2.poll()
        self.assertEqual([(e.type, e.code) for e in events2], [("error", "completed_before_commit")])
        self.assertTrue(ws2.closed_flag)

    def test_adapter_supports_only_one_active_recognition_with_asr_session(self):
        ws = FakeAsrWs()
        factory = FakeAsrFactory([ws])
        adapter = DashScopeAsrRealtimeTransport(
            enabled=True, websocket_factory=factory
        )
        session = AsrSession(
            adapter,
            FMT16,
            config=AsrConfig(
                audio_chunk_ms=20,
                final_timeout_ms=None,
                max_active_recognitions=2,
                max_pending_utterances=2,
            ),
        )
        gen1 = session.open_utterance(
            turn_id="t1",
            utterance_id=0,
            start_sample=0,
            transport_credential="sk-test-1",
        )
        ws.push(_session_created()).push(_session_updated())
        session.poll_results()
        # A second concurrent open against the same adapter is rejected; the
        # recommended AsrConfig(max_active_recognitions=1) prevents this.
        gen2 = session.open_utterance(
            turn_id="t2",
            utterance_id=1,
            start_sample=0,
            transport_credential="sk-test-2",
        )
        self.assertNotEqual(gen1, gen2)
        self.assertEqual(len(factory.calls), 1)
        failed = [
            r for r in session.results if r.terminal and r.state == "failed"
        ]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0].error_code, "transport_error")
        self.assertTrue(
            any(
                r.recognition_generation == gen2 and r.error_code == "transport_error"
                for r in failed
            )
        )
        session.cancel(gen1, reason="done")
        session.close()

    def test_transport_credential_repr_and_queue_termination_do_not_leak(self):
        class RecordingTransport(StreamingAsrTransport):
            accepts_call_credential = True

            def __init__(self):
                self.open_calls = []
                self.emitters = {}

            def open(self, request, emit, *, credential=None):
                self.open_calls.append((request.recognition_generation, credential))
                self.emitters[request.recognition_generation] = emit

            def send_audio(self, generation, pcm):
                pass

            def end_audio(self, generation):
                pass

            def poll(self):
                return None

            def cancel(self, generation, reason):
                return None

            def close(self):
                pass

        transport = RecordingTransport()
        session = AsrSession(
            transport,
            FMT16,
            config=AsrConfig(
                audio_chunk_ms=20,
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=2,
            ),
        )
        gen_active = session.open_utterance(
            turn_id="t-active",
            utterance_id=0,
            start_sample=0,
            transport_credential="ACTIVE_CRED_SECRET",
        )
        gen_pending = session.open_utterance(
            turn_id="t-pending",
            utterance_id=1,
            start_sample=0,
            transport_credential="PENDING_CRED_SECRET",
        )
        self.assertEqual(transport.open_calls, [(gen_active, "ACTIVE_CRED_SECRET")])
        # Active credential was cleared after open; pending credential is hidden
        # from repr and diagnostics while waiting.
        active_rec = session._active[gen_active]
        pending_rec = session._pending[0]
        self.assertIsNone(active_rec.transport_credential)
        self.assertEqual(pending_rec.transport_credential, "PENDING_CRED_SECRET")
        combined_repr = repr(session._pending) + repr(pending_rec) + repr(session.diagnostics())
        self.assertNotIn("PENDING_CRED_SECRET", combined_repr)
        self.assertNotIn("ACTIVE_CRED_SECRET", combined_repr)
        self.assertNotIn("transport_credential", repr(pending_rec))
        # Cancelling a queued item terminates it and clears the credential
        # without ever opening/calling transport with it.
        cancelled = session.cancel(gen_pending, reason="cancelled")
        self.assertTrue(cancelled)
        self.assertIsNone(pending_rec.transport_credential)
        self.assertEqual(transport.open_calls, [(gen_active, "ACTIVE_CRED_SECRET")])
        self.assertNotIn("PENDING_CRED_SECRET", repr(session.results))
        self.assertNotIn("PENDING_CRED_SECRET", repr(session.diagnostics()))
        # Terminating the active item also clears any queue storage and closes.
        session.cancel(gen_active, reason="stop")
        self.assertEqual(session.diagnostics().pending_utterances, 0)
        session.close()
        self.assertNotIn("ACTIVE_CRED_SECRET", repr(session.results))
        self.assertNotIn("PENDING_CRED_SECRET", repr(session.results))


if __name__ == "__main__":
    unittest.main()
