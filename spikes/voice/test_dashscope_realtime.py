import base64
from collections import deque
import json
import os
import unittest
from unittest import mock

from dashscope_realtime import (
    DASHSCOPE_COMPATIBLE_BASE_URL,
    DASHSCOPE_MODEL,
    DASHSCOPE_REALTIME_URL,
    DASHSCOPE_SERVICE,
    DASHSCOPE_VOICE,
    CredentialRequiredError,
    DashScopeRealtimeTransport,
    DashScopeTransportError,
    TransportDisabledError,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
    SynthesisRequest,
)
from ws_client import WebSocketClosedError

FMT = PcmFormat()
SECRET = "sk-test-offline-secret-123"
TICK_BYTES = 480


class FakeWebSocket:
    def __init__(self, incoming=()):
        self.incoming = deque()
        for item in incoming:
            self.push(item)
        self.sent = []
        self.sent_raw = []
        self.close_calls = []
        self.closed = False
        self.peer_closed = False
        self.send_error = None

    def push(self, item):
        if isinstance(item, str):
            self.incoming.append(item)
        else:
            self.incoming.append(json.dumps(item, ensure_ascii=False))

    def send_text(self, text):
        if self.send_error is not None:
            raise self.send_error
        if self.closed:
            raise WebSocketClosedError("fake websocket closed")
        self.sent_raw.append(text)
        self.sent.append(json.loads(text))

    def recv_text(self, timeout=0.0):
        if self.incoming:
            return self.incoming.popleft()
        if self.peer_closed:
            raise WebSocketClosedError("fake peer closed")
        return None

    def close(self, code=1000, reason=""):
        self.close_calls.append((code, reason))
        self.closed = True

    def push_audio(self, pcm, response_id="resp_1"):
        self.push(
            {
                "type": "response.audio.delta",
                "response_id": response_id,
                "delta": base64.b64encode(pcm).decode("ascii"),
            }
        )


class FakeFactory:
    def __init__(self, *websockets, error=None):
        self.websockets = list(websockets)
        self.error = error
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        if self.error is not None:
            raise self.error
        if not self.websockets:
            raise AssertionError("factory called more times than expected")
        return self.websockets.pop(0)


def _session_created(model=DASHSCOPE_MODEL, voice="Cherry"):
    return {
        "event_id": "evt_created",
        "type": "session.created",
        "session": {
            "id": "sess_1",
            "object": "realtime.session",
            "mode": "server_commit",
            "model": model,
            "voice": voice,
            "response_format": "pcm",
            "sample_rate": 24000,
        },
    }


def _session_updated(
    model=DASHSCOPE_MODEL,
    voice=DASHSCOPE_VOICE,
    mode="commit",
    response_format="pcm",
    sample_rate=24000,
):
    return {
        "event_id": "evt_updated",
        "type": "session.updated",
        "session": {
            "id": "sess_1",
            "object": "realtime.session",
            "mode": mode,
            "model": model,
            "voice": voice,
            "response_format": response_format,
            "sample_rate": sample_rate,
            "language_type": "Auto",
        },
    }


def _response_created(response_id="resp_1", voice=DASHSCOPE_VOICE):
    return {
        "event_id": "evt_resp_created",
        "type": "response.created",
        "response": {
            "id": response_id,
            "object": "realtime.response",
            "status": "in_progress",
            "voice": voice,
            "output": [],
        },
    }


def _response_done(response_id="resp_1", status="completed", voice=DASHSCOPE_VOICE):
    return {
        "event_id": "evt_resp_done",
        "type": "response.done",
        "response": {
            "id": response_id,
            "object": "realtime.response",
            "status": status,
            "voice": voice,
            "output": [],
            "usage": {"characters": 5},
        },
    }


def _audio_done(response_id="resp_1"):
    return {
        "event_id": "evt_audio_done",
        "type": "response.audio.done",
        "response_id": response_id,
        "item_id": "item_1",
        "output_index": 0,
        "content_index": 0,
    }


def _request(playback_id=1, text="hello"):
    return SynthesisRequest(
        playback_id=playback_id,
        turn_id="t1",
        segments=(SegmentSpec(0, text, "s0"),),
        pcm_format=FMT,
    )


def _make_harness(ws=None, factory=None):
    if factory is None:
        factory = FakeFactory(ws if ws is not None else FakeWebSocket())
    adapter = DashScopeRealtimeTransport(enabled=True, websocket_factory=factory)
    sink = DeterministicSilentSink(FMT)
    engine = PlaybackEngine(adapter, sink, block_ms=10)
    return adapter, sink, engine, factory


def _start(engine, segments=None, turn_id="turn-1"):
    if segments is None:
        segments = [SegmentSpec(0, "hello", "s0")]
    return engine.start_turn(turn_id, segments, transport_credential=SECRET)


def _step(engine):
    engine.advance(0)


def _sent_types(ws):
    return [event["type"] for event in ws.sent]


def _assert_no_secret(testcase, secret, *objects):
    for obj in objects:
        testcase.assertNotIn(secret, repr(obj))


class DashScopeAdapterBoundaryTests(unittest.TestCase):
    def test_fixed_constants_and_compatible_base_is_not_realtime_endpoint(self):
        self.assertEqual(DASHSCOPE_SERVICE, "dashscope-cn-beijing")
        self.assertEqual(DASHSCOPE_MODEL, "qwen3-tts-flash-realtime")
        self.assertEqual(DASHSCOPE_VOICE, "Momo")
        self.assertEqual(
            DASHSCOPE_REALTIME_URL,
            "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime",
        )
        self.assertIn("compatible-mode", DASHSCOPE_COMPATIBLE_BASE_URL)
        self.assertNotIn("compatible-mode", DASHSCOPE_REALTIME_URL)
        adapter = DashScopeRealtimeTransport()
        self.assertEqual(adapter.model, DASHSCOPE_MODEL)
        self.assertEqual(adapter.voice, DASHSCOPE_VOICE)
        self.assertEqual(adapter.endpoint, DASHSCOPE_REALTIME_URL)
        self.assertFalse(adapter.enabled)

    def test_disabled_by_default_never_calls_factory(self):
        fake = FakeWebSocket()
        factory = FakeFactory(fake)
        adapter = DashScopeRealtimeTransport(websocket_factory=factory)
        self.assertFalse(adapter.enabled)
        with self.assertRaises(TransportDisabledError):
            adapter.start(_request(), lambda event: None, credential=SECRET)
        self.assertEqual(factory.calls, [])
        self.assertEqual(fake.sent, [])
        _assert_no_secret(self, SECRET, adapter)

    def test_credential_is_required_at_call_time_and_never_read_from_env(self):
        fake = FakeWebSocket()
        factory = FakeFactory(fake)
        adapter = DashScopeRealtimeTransport(enabled=True, websocket_factory=factory)
        with mock.patch.dict(os.environ, {"DASHSCOPE_API_KEY": SECRET}):
            with self.assertRaises(CredentialRequiredError):
                adapter.start(_request(), lambda event: None)
            with self.assertRaises(CredentialRequiredError):
                adapter.start(_request(), lambda event: None, credential="   ")
        self.assertEqual(factory.calls, [])
        self.assertEqual(fake.sent, [])
        _assert_no_secret(self, SECRET, adapter)

        adapter.start(_request(), lambda event: None, credential=SECRET)
        self.assertEqual(len(factory.calls), 1)
        url, headers = factory.calls[0]
        self.assertEqual(url, DASHSCOPE_REALTIME_URL)
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
        _assert_no_secret(self, SECRET, adapter, repr(vars(adapter)))
        adapter.close()
        self.assertEqual(fake.close_calls[-1][0], 1001)
        _assert_no_secret(self, SECRET, adapter, repr(vars(adapter)))

    def test_factory_failure_does_not_leak_credential(self):
        factory = FakeFactory(error=RuntimeError(f"handshake failed with {SECRET}"))
        adapter = DashScopeRealtimeTransport(enabled=True, websocket_factory=factory)
        with self.assertRaises(DashScopeTransportError) as ctx:
            adapter.start(_request(), lambda event: None, credential=SECRET)
        self.assertNotIn(SECRET, str(ctx.exception))
        self.assertIn("RuntimeError", str(ctx.exception))
        self.assertEqual(len(factory.calls), 1)

    def test_unsupported_pcm_format_rejected_before_factory(self):
        fake = FakeWebSocket()
        factory = FakeFactory(fake)
        adapter = DashScopeRealtimeTransport(enabled=True, websocket_factory=factory)
        bad_request = SynthesisRequest(
            playback_id=1,
            turn_id="t1",
            segments=(SegmentSpec(0, "hello", "s0"),),
            pcm_format=PcmFormat(sample_rate=44100, channels=1, sample_width=2),
        )
        with self.assertRaises(DashScopeTransportError):
            adapter.start(bad_request, lambda event: None, credential=SECRET)
        self.assertEqual(factory.calls, [])
        _assert_no_secret(self, SECRET, adapter)


class DashScopeProtocolTests(unittest.TestCase):
    def test_full_protocol_flow_pcm_receipts_and_cleanup(self):
        ws = FakeWebSocket([_session_created(voice="Cherry")])
        adapter, sink, engine, factory = _make_harness(ws=ws)
        segments = [
            SegmentSpec(0, "first 你好", "s0"),
            SegmentSpec(1, "second 再见", "s1"),
        ]
        handle = _start(engine, segments)
        self.assertEqual(handle.playback_id, 1)
        self.assertEqual(len(factory.calls), 1)
        url, headers = factory.calls[0]
        self.assertEqual(url, DASHSCOPE_REALTIME_URL)
        self.assertEqual(headers["Authorization"], f"Bearer {SECRET}")
        self.assertEqual(headers.get("User-Agent"), "U-AETHERIA-V01-Voice/0.1")
        self.assertEqual(ws.sent, [])
        _assert_no_secret(self, SECRET, adapter, engine, engine.diagnostics())

        _step(engine)  # receive session.created -> send session.update
        self.assertEqual(_sent_types(ws), ["session.update"])
        update = ws.sent[0]
        self.assertTrue(update["event_id"])
        self.assertEqual(update["session"]["voice"], "Momo")
        self.assertEqual(update["session"]["mode"], "commit")
        self.assertEqual(update["session"]["response_format"], "pcm")
        self.assertEqual(update["session"]["sample_rate"], 24000)

        ws.push(_session_updated())
        _step(engine)
        self.assertEqual(
            _sent_types(ws),
            ["session.update", "input_text_buffer.append", "input_text_buffer.commit"],
        )
        self.assertEqual(ws.sent[1]["text"], "first 你好")
        self.assertEqual(ws.sent[2]["type"], "input_text_buffer.commit")

        first_pcm = tone_pcm(20, freq_hz=440, amplitude=0.5)
        ws.push(
            {
                "event_id": "evt_committed",
                "type": "input_text_buffer.committed",
                "item_id": "item_1",
            }
        )
        ws.push(_response_created("resp_1"))
        ws.push_audio(first_pcm[:TICK_BYTES], response_id="resp_1")
        _step(engine)  # first chunk arrives; no end yet
        self.assertEqual(sink.pending_bytes(), TICK_BYTES)
        self.assertFalse(any(r.terminal for r in engine.segment_receipts))
        self.assertEqual(engine.turn_receipts, [])
        engine.advance(10)  # first chunk plays before segment end
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, TICK_BYTES)
        self.assertAlmostEqual(engine.lipsync_timeline[-1].openness, 0.353553, delta=0.01)

        ws.push_audio(first_pcm[TICK_BYTES:], response_id="resp_1")
        ws.push(
            {
                "type": "response.audio.done",
                "response_id": "resp_1",
                "item_id": "item_1",
                "output_index": 0,
                "content_index": 0,
            }
        )
        ws.push(_response_done("resp_1"))
        _step(engine)
        # Segment 0 end emitted; adapter commits segment 1 immediately.
        self.assertEqual(
            _sent_types(ws),
            [
                "session.update",
                "input_text_buffer.append",
                "input_text_buffer.commit",
                "input_text_buffer.append",
                "input_text_buffer.commit",
            ],
        )
        self.assertEqual(ws.sent[3]["text"], "second 再见")
        self.assertFalse(any(r.terminal for r in engine.segment_receipts))
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(sink.pending_bytes(), TICK_BYTES)

        second_pcm = tone_pcm(20, freq_hz=660, amplitude=0.25)
        ws.push(_response_created("resp_2"))
        ws.push({"type": "response.output_item.added", "response_id": "resp_2"})
        ws.push({"type": "response.content_part.added", "response_id": "resp_2"})
        ws.push_audio(second_pcm, response_id="resp_2")
        ws.push(_audio_done("resp_2"))
        ws.push({"type": "response.content_part.done", "response_id": "resp_2"})
        ws.push({"type": "response.output_item.done", "response_id": "resp_2"})
        ws.push(_response_done("resp_2"))
        ws.push({"event_id": "evt_finished", "type": "session.finished"})
        _step(engine)
        self.assertEqual(ws.sent[-1]["type"], "session.finish")
        self.assertEqual(
            len({event["event_id"] for event in ws.sent}), len(ws.sent)
        )
        self.assertEqual(ws.close_calls, [(1000, "finished")])
        # Both segments received, but audio has not all been consumed yet.
        self.assertEqual(len([r for r in engine.segment_receipts if r.state == "received"]), 2)
        self.assertFalse(any(r.terminal for r in engine.segment_receipts))
        self.assertEqual(engine.turn_receipts, [])

        engine.advance(100)
        self.assertEqual(engine.diagnostics().active, False)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.diagnostics().sink_pending_bytes, 0)
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "completed")
        self.assertEqual(turn.turn_id, "turn-1")
        self.assertEqual(turn.consumed_bytes, len(first_pcm) + len(second_pcm))
        self.assertEqual(turn.received_bytes, len(first_pcm) + len(second_pcm))
        self.assertEqual([r.state for r in engine.turn_receipts], ["completed"])
        completed = [r for r in engine.segment_receipts if r.terminal]
        self.assertEqual([(r.seq, r.state, r.segment_id) for r in completed], [(0, "completed", "s0"), (1, "completed", "s1")])
        self.assertEqual(completed[0].received_bytes, len(first_pcm))
        self.assertEqual(completed[0].consumed_bytes, len(first_pcm))
        self.assertEqual(completed[1].received_bytes, len(second_pcm))
        self.assertEqual(completed[1].consumed_bytes, len(second_pcm))
        self.assertIn("session.finish", _sent_types(ws))
        self.assertNotIn("input_text_buffer.clear", _sent_types(ws))
        _assert_no_secret(self, SECRET, adapter, engine, engine.segment_receipts, engine.turn_receipts)
        _assert_no_secret(self, SECRET, repr(vars(engine)))

    def test_server_error_event_fails_turn_once_and_closes(self):
        ws = FakeWebSocket([_session_created()])
        adapter, sink, engine, _ = _make_harness(ws=ws)
        handle = _start(engine)
        _step(engine)
        ws.push(_session_updated())
        _step(engine)
        private_detail = f"private upstream prompt detail {SECRET}"
        ws.push(
            {
                "event_id": "evt_err",
                "type": "error",
                "error": {
                    "code": "invalid_value",
                    "message": private_detail,
                },
            }
        )
        _step(engine)
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "invalid_value")
        self.assertEqual(turn.error_message, "")
        self.assertEqual(turn.reason, "transport_error")
        self.assertEqual(engine.diagnostics().last_error_message, "")
        self.assertNotIn(private_detail, repr(engine.turn_receipts))
        self.assertNotIn(private_detail, repr(engine.segment_receipts))
        self.assertNotIn(private_detail, repr(engine.diagnostics()))
        self.assertNotIn(private_detail, repr(vars(engine)))
        self.assertNotIn(private_detail, repr(vars(adapter)))
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(adapter._active, None)
        self.assertEqual(ws.close_calls, [(1000, "transport_error")])
        self.assertTrue(ws.closed)
        _assert_no_secret(self, SECRET, adapter, engine)
        # Late server events are never polled after failure.
        sent_before = list(ws.sent)
        ws.incoming.append(json.dumps({"type": "response.done"}))
        adapter.poll()
        engine.advance(0)
        self.assertEqual(ws.sent, sent_before)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(handle.playback_id, turn.playback_id)

    def test_voice_and_model_mismatch_fail_loudly_without_silent_switch(self):
        with self.subTest("voice_mismatch_in_session_updated"):
            ws = FakeWebSocket([_session_created()])
            adapter, sink, engine, factory = _make_harness(ws=ws)
            _start(engine)
            _step(engine)
            ws.push(_session_updated(voice="Cherry"))
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "voice_mismatch")
            self.assertNotIn("input_text_buffer.append", _sent_types(ws))
            self.assertEqual(ws.close_calls[0][0], 1000)
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("model_mismatch_in_session_created"):
            ws = FakeWebSocket([_session_created(model="qwen-other-model")])
            adapter, sink, engine, factory = _make_harness(ws=ws)
            _start(engine)
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "model_mismatch")
            self.assertEqual(ws.sent, [])
            self.assertTrue(ws.closed)

        with self.subTest("voice_mismatch_in_response_created"):
            ws = FakeWebSocket([_session_created()])
            adapter, sink, engine, factory = _make_harness(ws=ws)
            _start(engine)
            _step(engine)
            ws.push(_session_updated())
            _step(engine)
            ws.push(_response_created("resp_1", voice="Cherry"))
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "voice_mismatch")
            self.assertNotIn("response.audio.delta", _sent_types(ws))
            self.assertEqual(sink.pending_bytes(), 0)

    def test_protocol_errors_invalid_base64_bad_json_and_failed_response(self):
        cases = [
            (
                "invalid_base64",
                True,
                lambda ws: ws.push(
                    {
                        "type": "response.audio.delta",
                        "response_id": "resp_1",
                        "delta": "!!!not-base64!!!",
                    }
                ),
                "invalid_audio_chunk",
            ),
            ("invalid_json", True, lambda ws: ws.push("{not json"), "invalid_json"),
            (
                "unexpected_event",
                True,
                lambda ws: ws.push({"type": "response.unknown"}),
                "unexpected_server_event",
            ),
            (
                "response_failed",
                True,
                lambda ws: ws.push(_response_done("resp_1", status="failed")),
                "response_failed",
            ),
            (
                "audio_before_response",
                False,
                lambda ws: ws.push_audio(tone_pcm(10)),
                "protocol_error",
            ),
            (
                "mismatched_response_id",
                True,
                lambda ws: ws.push_audio(tone_pcm(10), response_id="resp_other"),
                "protocol_error",
            ),
        ]
        for name, create_response, trigger, expected_code in cases:
            with self.subTest(name):
                ws = FakeWebSocket([_session_created()])
                adapter, sink, engine, _ = _make_harness(ws=ws)
                _start(engine)
                _step(engine)
                ws.push(_session_updated())
                _step(engine)
                if create_response:
                    ws.push(_response_created("resp_1"))
                    _step(engine)
                trigger(ws)
                _step(engine)
                self.assertEqual(len(engine.turn_receipts), 1)
                turn = engine.turn_receipts[0]
                self.assertEqual(turn.state, "failed")
                self.assertEqual(turn.error_code, expected_code)
                self.assertEqual(sink.pending_bytes(), 0)
                self.assertFalse(engine.diagnostics().active)
                self.assertTrue(ws.closed)
                _assert_no_secret(self, SECRET, adapter, engine)

    def test_audio_attribution_and_audio_done_ordering(self):
        pcm = tone_pcm(20, freq_hz=440, amplitude=0.5)

        def setup(segments=None):
            ws = FakeWebSocket([_session_created()])
            adapter, sink, engine, _ = _make_harness(ws=ws)
            _start(engine, segments)
            _step(engine)
            ws.push(_session_updated())
            _step(engine)
            ws.push(_response_created("resp_1"))
            _step(engine)
            return ws, adapter, sink, engine

        with self.subTest("missing_response_id_delta"):
            ws, adapter, sink, engine = setup()
            ws.push(
                {
                    "type": "response.audio.delta",
                    "delta": base64.b64encode(pcm).decode("ascii"),
                }
            )
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "protocol_error")
            self.assertEqual(turn.received_bytes, 0)
            self.assertEqual(sink.pending_bytes(), 0)
            self.assertFalse(any(r.state == "received" for r in engine.segment_receipts))
            self.assertTrue(ws.closed)

        with self.subTest("empty_response_id_delta"):
            ws, adapter, sink, engine = setup()
            ws.push(
                {
                    "type": "response.audio.delta",
                    "response_id": "",
                    "delta": base64.b64encode(pcm).decode("ascii"),
                }
            )
            _step(engine)
            self.assertEqual(engine.turn_receipts[0].state, "failed")
            self.assertEqual(engine.turn_receipts[0].error_code, "protocol_error")
            self.assertEqual(engine.turn_receipts[0].received_bytes, 0)
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("delta_after_audio_done_not_counted"):
            ws, adapter, sink, engine = setup()
            ws.push_audio(pcm[:TICK_BYTES], response_id="resp_1")
            ws.push(_audio_done("resp_1"))
            ws.push_audio(pcm[TICK_BYTES:], response_id="resp_1")  # must be rejected
            ws.push(_response_done("resp_1"))
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "protocol_error")
            terminal = [r for r in engine.segment_receipts if r.terminal]
            self.assertEqual(len(terminal), 1)
            self.assertEqual(terminal[0].received_bytes, TICK_BYTES)
            self.assertEqual(terminal[0].consumed_bytes, 0)
            self.assertEqual(terminal[0].received_complete, False)
            self.assertEqual(turn.received_bytes, TICK_BYTES)
            self.assertEqual(sink.pending_bytes(), 0)
            self.assertTrue(ws.closed)

        with self.subTest("missing_response_id_audio_done"):
            ws, adapter, sink, engine = setup()
            ws.push_audio(pcm[:TICK_BYTES], response_id="resp_1")
            ws.push({"type": "response.audio.done"})
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "protocol_error")
            self.assertEqual(turn.received_bytes, TICK_BYTES)
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("mismatched_audio_done_response_id"):
            ws, adapter, sink, engine = setup()
            ws.push(_audio_done("resp_other"))
            _step(engine)
            self.assertEqual(engine.turn_receipts[0].state, "failed")
            self.assertEqual(engine.turn_receipts[0].error_code, "protocol_error")
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("duplicate_audio_done"):
            ws, adapter, sink, engine = setup()
            ws.push(_audio_done("resp_1"))
            ws.push(_audio_done("resp_1"))
            _step(engine)
            self.assertEqual(engine.turn_receipts[0].state, "failed")
            self.assertEqual(engine.turn_receipts[0].error_code, "protocol_error")
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("audio_done_before_response_created"):
            ws = FakeWebSocket([_session_created()])
            adapter, sink, engine, _ = _make_harness(ws=ws)
            _start(engine)
            _step(engine)
            ws.push(_session_updated())
            _step(engine)
            ws.push(_audio_done("resp_1"))
            _step(engine)
            self.assertEqual(engine.turn_receipts[0].state, "failed")
            self.assertEqual(engine.turn_receipts[0].error_code, "protocol_error")
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("response_done_before_audio_done"):
            ws, adapter, sink, engine = setup()
            ws.push_audio(pcm[:TICK_BYTES], response_id="resp_1")
            ws.push(_response_done("resp_1"))
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "protocol_error")
            self.assertEqual(turn.received_bytes, TICK_BYTES)
            self.assertFalse(any(r.state == "received" for r in engine.segment_receipts))
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("response_done_missing_or_mismatched_response_id"):
            for bad_response in (
                {"status": "completed", "voice": DASHSCOPE_VOICE},
                {"id": "resp_other", "status": "completed", "voice": DASHSCOPE_VOICE},
            ):
                ws, adapter, sink, engine = setup()
                ws.push_audio(pcm[:TICK_BYTES], response_id="resp_1")
                ws.push(_audio_done("resp_1"))
                ws.push({"type": "response.done", "response": bad_response})
                _step(engine)
                turn = engine.turn_receipts[0]
                self.assertEqual(turn.state, "failed")
                self.assertEqual(turn.error_code, "protocol_error")
                self.assertEqual(turn.received_bytes, TICK_BYTES)
                self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("structural_event_mismatched_response_id"):
            ws, adapter, sink, engine = setup()
            ws.push(
                {
                    "type": "response.content_part.added",
                    "response_id": "resp_other",
                }
            )
            _step(engine)
            self.assertEqual(engine.turn_receipts[0].state, "failed")
            self.assertEqual(engine.turn_receipts[0].error_code, "protocol_error")
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("old_response_delta_not_counted_for_next_segment"):
            ws, adapter, sink, engine = setup(
                [SegmentSpec(0, "first", "s0"), SegmentSpec(1, "second", "s1")]
            )
            ws.push_audio(pcm[:TICK_BYTES], response_id="resp_1")
            ws.push(_audio_done("resp_1"))
            ws.push(_response_done("resp_1"))
            _step(engine)
            self.assertEqual(sink.pending_bytes(), TICK_BYTES)
            self.assertIn("input_text_buffer.append", _sent_types(ws))
            # Segment 1 is active but has no response.created yet; an old
            # response_id delta must not be credited to it.
            ws.push_audio(tone_pcm(10), response_id="resp_1")
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "protocol_error")
            seg0 = [r for r in engine.segment_receipts if r.seq == 0 and r.terminal]
            self.assertEqual(seg0[0].received_bytes, TICK_BYTES)
            seg1 = [r for r in engine.segment_receipts if r.seq == 1 and r.terminal]
            self.assertEqual(seg1[0].received_bytes, 0)
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("server_error_code_normalized_and_message_dropped"):
            ws = FakeWebSocket([_session_created()])
            adapter, sink, engine, _ = _make_harness(ws=ws)
            _start(engine)
            _step(engine)
            ws.push(_session_updated())
            _step(engine)
            ws.push(
                {
                    "type": "error",
                    "error": {
                        "code": "bad code with spaces sk-secret",
                        "message": f"PRIVATE {SECRET}",
                    },
                }
            )
            _step(engine)
            turn = engine.turn_receipts[0]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "server_error")
            self.assertEqual(turn.error_message, "")
            self.assertNotIn("PRIVATE", repr(engine.turn_receipts))
            self.assertNotIn(SECRET, repr(engine.turn_receipts))
            self.assertNotIn(SECRET, repr(engine.diagnostics()))

    def test_peer_close_before_completion_fails(self):
        ws = FakeWebSocket([_session_created()])
        adapter, sink, engine, _ = _make_harness(ws=ws)
        _start(engine)
        _step(engine)
        ws.push(_session_updated())
        _step(engine)
        ws.peer_closed = True
        _step(engine)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "connection_closed")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertTrue(ws.closed)
        terminal = [r for r in engine.segment_receipts if r.terminal]
        self.assertEqual([(r.state, r.reason) for r in terminal], [("failed", "transport_error")])

    def test_peer_close_after_all_segment_ends_allows_drain_to_complete(self):
        ws = FakeWebSocket([_session_created()])
        adapter, sink, engine, _ = _make_harness(ws=ws)
        _start(engine)
        _step(engine)
        ws.push(_session_updated())
        _step(engine)
        ws.push(_response_created("resp_1"))
        pcm = tone_pcm(20)
        ws.push_audio(pcm)
        ws.push(_audio_done("resp_1"))
        ws.push(_response_done("resp_1"))
        _step(engine)
        self.assertIn("session.finish", _sent_types(ws))
        self.assertEqual([r.state for r in engine.segment_receipts if r.state == "received"], ["received"])
        ws.peer_closed = True
        engine.advance(20)  # poll sees peer close; end already emitted -> nonfatal; drains
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(ws.close_calls[-1][0], 1000)

    def test_interrupt_and_cancel_close_socket_without_further_segment_events(self):
        for control, expected_reason, expected_state in (
            ("interrupt", "user_barge_in", "interrupted"),
            ("cancel", "user_cancel", "cancelled"),
        ):
            with self.subTest(control):
                ws = FakeWebSocket([_session_created()])
                adapter, sink, engine, factory = _make_harness(ws=ws)
                handle = _start(engine, [SegmentSpec(0, "a", "s0"), SegmentSpec(1, "b", "s1")])
                _step(engine)
                ws.push(_session_updated())
                _step(engine)
                ws.push(_response_created("resp_1"))
                ws.push_audio(tone_pcm(20), response_id="resp_1")
                _step(engine)
                engine.advance(10)
                sent_before = list(ws.sent)
                self.assertTrue(getattr(engine, control)(expected_reason, playback_id=handle.playback_id))
                self.assertEqual(ws.sent, sent_before)
                self.assertEqual(ws.close_calls, [(1000, expected_reason)])
                self.assertEqual(engine.turn_receipts[-1].state, expected_state)
                self.assertEqual(engine.turn_receipts[-1].reason, expected_reason)
                self.assertFalse(any(r.terminal and r.state == "completed" for r in engine.segment_receipts))
                self.assertEqual(sink.pending_bytes(), 0)
                _assert_no_secret(self, SECRET, adapter, engine)
                # Late events from the stopped socket must not be polled or resurrect the turn.
                ws.push(_response_done("resp_1"))
                ws.push_audio(tone_pcm(20), response_id="resp_1")
                adapter.poll()
                engine.advance(0)
                self.assertEqual(len(engine.turn_receipts), 1)
                self.assertFalse(engine.diagnostics().active)

    def test_send_failure_sanitized_and_resources_closed(self):
        ws = FakeWebSocket([_session_created()])
        adapter, sink, engine, _ = _make_harness(ws=ws)
        _start(engine)
        ws.send_error = WebSocketClosedError(f"send failed {SECRET}")
        _step(engine)  # poll tries session.update; send fails
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "websocket_send_failed")
        self.assertNotIn(SECRET, turn.error_message or "")
        self.assertEqual(turn.error_message, "WebSocketClosedError")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertFalse(engine.diagnostics().active)
        self.assertTrue(ws.closed)
        _assert_no_secret(self, SECRET, adapter, engine, engine.turn_receipts)

    def test_new_turn_on_same_adapter_after_cancel_uses_new_socket(self):
        first_ws = FakeWebSocket([_session_created()])
        second_ws = FakeWebSocket([_session_created()])
        factory = FakeFactory(first_ws, second_ws)
        adapter, sink, engine, _ = _make_harness(factory=factory)
        first = _start(engine, [SegmentSpec(0, "first", "s0")], turn_id="reused")
        _step(engine)
        first_ws.push(_session_updated())
        _step(engine)
        self.assertTrue(engine.cancel(playback_id=first.playback_id))
        self.assertEqual(first_ws.close_calls[-1][0], 1000)
        first_ws.push(_response_done("resp_1"))

        second = _start(engine, [SegmentSpec(0, "second", "s0")], turn_id="reused")
        self.assertGreater(second.playback_id, first.playback_id)
        self.assertEqual(len(factory.calls), 2)
        _step(engine)
        second_ws.push(_session_updated())
        _step(engine)
        second_ws.push(_response_created("resp_2"))
        second_ws.push_audio(tone_pcm(10), response_id="resp_2")
        second_ws.push(_audio_done("resp_2"))
        second_ws.push(_response_done("resp_2"))
        _step(engine)
        engine.advance(20)
        self.assertEqual(engine.turn_receipts[-1].playback_id, second.playback_id)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertFalse(any(r.playback_id == first.playback_id and r.state == "completed" for r in engine.turn_receipts))
        self.assertEqual(len(engine.turn_receipts), 2)
        self.assertEqual(second_ws.close_calls[-1][0], 1000)

    def test_engine_stop_reason_completed_and_start_failure_redaction(self):
        factory = FakeFactory(error=RuntimeError(f"factory boom {SECRET}"))
        adapter = DashScopeRealtimeTransport(enabled=True, websocket_factory=factory)
        sink = DeterministicSilentSink(FMT)
        engine = PlaybackEngine(adapter, sink)
        handle = engine.start_turn(
            "t1", [SegmentSpec(0, "hello", "s0")], transport_credential=SECRET
        )
        self.assertGreater(handle.playback_id, 0)
        self.assertEqual(engine.turn_receipts[0].state, "failed")
        self.assertEqual(engine.turn_receipts[0].error_code, "transport_start_failed")
        self.assertNotIn(SECRET, engine.turn_receipts[0].error_message or "")
        self.assertNotIn(SECRET, repr(engine.turn_receipts))
        self.assertNotIn(SECRET, repr(vars(engine)))
        self.assertNotIn(SECRET, repr(vars(adapter)))
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertFalse(engine.diagnostics().active)


if __name__ == "__main__":
    unittest.main()
