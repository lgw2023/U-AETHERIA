import unittest

from dashscope_realtime import DashScopeRealtimeTransport, DashScopeTransportError
from simulated_transport import SimulatedTransport
from synthetic import tone_pcm
from test_dashscope_realtime import (
    FMT,
    SECRET,
    TICK_BYTES,
    FakeFactory,
    FakeWebSocket,
    _assert_no_secret,
    _audio_done,
    _response_created,
    _response_done,
    _sent_types,
    _session_created,
    _session_updated,
)
from voice_engine import (
    DeterministicSilentSink,
    IncrementalStreamError,
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
    StalePlaybackError,
    SynthesisRequest,
)


def _setup(*, websockets=None, **engine_kwargs):
    if websockets is None:
        websockets = [FakeWebSocket([_session_created()])]
    factory = FakeFactory(*websockets)
    adapter = DashScopeRealtimeTransport(enabled=True, websocket_factory=factory)
    sink = DeterministicSilentSink(FMT)
    engine = PlaybackEngine(adapter, sink, block_ms=10, **engine_kwargs)
    return factory, adapter, sink, engine, websockets


def _open(engine, turn_id="turn-inc"):
    return engine.open_turn(turn_id, transport_credential=SECRET)


def _step(engine):
    engine.advance(0)


def _handshake(ws, engine, *, with_created=True):
    if with_created:
        _step(engine)  # session.created -> session.update
    ws.push(_session_updated())
    _step(engine)


def _push_response(ws, response_id, pcm, *, voice=None):
    event_created = _response_created(response_id)
    if voice is not None:
        event_created["response"]["voice"] = voice
    ws.push(event_created)
    ws.push_audio(pcm, response_id=response_id)
    ws.push(_audio_done(response_id))
    ws.push(_response_done(response_id))


def _append_events(ws):
    return [e for e in ws.sent if e["type"] == "input_text_buffer.append"]


def _finish_count(ws):
    return sum(1 for e in ws.sent if e["type"] == "session.finish")


def _all_event_ids_unique(ws):
    ids = [e["event_id"] for e in ws.sent]
    return len(ids) == len(set(ids))


class IncrementalDashScopeFlowTests(unittest.TestCase):
    def test_engine_incremental_first_segment_plays_before_second_append_and_finish_once(self):
        ws = FakeWebSocket([_session_created()])
        factory, adapter, sink, engine, _ = _setup(websockets=[ws])
        handle = _open(engine)
        self.assertTrue(engine.diagnostics().incremental)
        self.assertFalse(engine.diagnostics().sealed)
        _step(engine)  # session.created -> session.update
        self.assertEqual(_sent_types(ws), ["session.update"])
        ws.push(_session_updated())
        _step(engine)
        self.assertEqual(_sent_types(ws), ["session.update"])  # no input yet

        engine.append_segment(handle, 0, "first 你好", "s0")
        self.assertEqual(_sent_types(ws), ["session.update", "input_text_buffer.append", "input_text_buffer.commit"])
        self.assertEqual(ws.sent[1]["text"], "first 你好")

        pcm0 = tone_pcm(20, freq_hz=440, amplitude=0.5)
        ws.push(_response_created("resp_1"))
        ws.push_audio(pcm0[:TICK_BYTES], response_id="resp_1")
        _step(engine)
        engine.advance(10)  # first segment plays before it ends / before second append
        self.assertEqual(engine.segment_receipts[-1].state, "playing")
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, TICK_BYTES)
        self.assertEqual(engine.diagnostics().segment_count, 1)
        self.assertEqual(_finish_count(ws), 0)

        ws.push_audio(pcm0[TICK_BYTES:], response_id="resp_1")
        ws.push(_audio_done("resp_1"))
        ws.push(_response_done("resp_1"))
        _step(engine)
        self.assertEqual(_finish_count(ws), 0)  # unsealed: no finish
        self.assertNotIn("input_text_buffer.append", _sent_types(ws)[3:])
        engine.advance(10)  # seg0 completed; turn remains open/unsealed
        self.assertEqual(engine.turn_receipts, [])
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
        self.assertEqual(sink.pending_bytes(), 0)

        # Append second segment only after previous response.done/playback done.
        engine.append_segment(handle, 1, "second", "s1")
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
        self.assertEqual([e["text"] for e in _append_events(ws)], ["first 你好", "second"])
        self.assertEqual(_finish_count(ws), 0)

        pcm1 = tone_pcm(10, freq_hz=660, amplitude=0.25)
        _push_response(ws, "resp_2", pcm1)
        _step(engine)
        self.assertEqual(_finish_count(ws), 0)  # still unsealed
        self.assertEqual(engine.diagnostics().segment_count, 2)
        engine.advance(10)  # seg1 completed but turn still unsealed
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
        self.assertEqual(_finish_count(ws), 0)

        # Sealing after all responses completed sends session.finish once.
        self.assertTrue(engine.end_input(handle))
        self.assertEqual(_finish_count(ws), 1)
        self.assertEqual(ws.sent[-1]["type"], "session.finish")
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "completed")
        self.assertEqual(turn.segment_states, ("completed", "completed"))
        self.assertEqual(turn.consumed_bytes, len(pcm0) + len(pcm1))
        self.assertEqual([r.segment_id for r in engine.segment_receipts if r.terminal], ["s0", "s1"])
        self.assertEqual(ws.close_calls[-1][0], 1000)
        self.assertEqual(ws.close_calls[-1][1], "completed")
        self.assertTrue(_all_event_ids_unique(ws))
        _assert_no_secret(self, SECRET, adapter, engine, engine.turn_receipts)

    def test_appends_and_seal_before_session_updated_are_queued_once(self):
        ws = FakeWebSocket([_session_created()])
        factory, adapter, sink, engine, _ = _setup(websockets=[ws])
        handle = _open(engine)
        # All input arrives before session.created/session.updated are processed.
        engine.append_segment(handle, 0, "alpha", "s0")
        engine.append_segment(handle, 1, "beta", "s1")
        self.assertTrue(engine.end_input(handle))
        self.assertEqual(ws.sent, [])
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_first_audio")

        _step(engine)  # processes session.created -> sends only session.update
        self.assertEqual(_sent_types(ws), ["session.update"])
        ws.push(_session_updated())
        _step(engine)
        # Only first queued segment is committed (serial); no finish yet.
        self.assertEqual(
            _sent_types(ws),
            ["session.update", "input_text_buffer.append", "input_text_buffer.commit"],
        )
        self.assertEqual([e["text"] for e in _append_events(ws)], ["alpha"])
        self.assertEqual(_finish_count(ws), 0)

        pcm0 = tone_pcm(10, freq_hz=300, amplitude=0.3)
        _push_response(ws, "resp_1", pcm0)
        _step(engine)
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
        self.assertEqual([e["text"] for e in _append_events(ws)], ["alpha", "beta"])
        self.assertEqual(_finish_count(ws), 0)
        engine.advance(10)  # drain segment 0 while segment 1 response pending

        pcm1 = tone_pcm(10, freq_hz=500, amplitude=0.3)
        _push_response(ws, "resp_2", pcm1)
        ws.push({"event_id": "evt_finished", "type": "session.finished"})
        _step(engine)
        self.assertEqual(_finish_count(ws), 1)
        self.assertEqual(ws.sent[-1]["type"], "session.finish")
        self.assertEqual(ws.close_calls[-1], (1000, "finished"))
        self.assertTrue(engine.diagnostics().active)  # seg1 audio still draining
        engine.advance(10)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(engine.turn_receipts[0].state, "completed")
        self.assertEqual(engine.turn_receipts[0].consumed_bytes, len(pcm0) + len(pcm1))
        self.assertEqual([e["text"] for e in _append_events(ws)], ["alpha", "beta"])
        self.assertEqual(_finish_count(ws), 1)
        self.assertTrue(_all_event_ids_unique(ws))
        self.assertEqual(sink.pending_bytes(), 0)
        _assert_no_secret(self, SECRET, adapter, engine)

    def test_append_and_seal_during_inflight_response(self):
        ws = FakeWebSocket([_session_created()])
        factory, adapter, sink, engine, _ = _setup(websockets=[ws])
        handle = _open(engine)
        _step(engine)
        ws.push(_session_updated())
        _step(engine)
        engine.append_segment(handle, 0, "one", "s0")
        self.assertEqual([e["text"] for e in _append_events(ws)], ["one"])
        # Append and seal while response 0 is still in flight: queue only.
        engine.append_segment(handle, 1, "two", "s1")
        self.assertTrue(engine.end_input(handle))
        self.assertEqual([e["text"] for e in _append_events(ws)], ["one"])
        self.assertEqual(_finish_count(ws), 0)

        pcm0 = tone_pcm(10, freq_hz=400, amplitude=0.3)
        _push_response(ws, "resp_1", pcm0)
        _step(engine)
        self.assertEqual([e["text"] for e in _append_events(ws)], ["one", "two"])
        self.assertEqual(_finish_count(ws), 0)  # second response not done yet
        engine.advance(10)

        pcm1 = tone_pcm(10, freq_hz=600, amplitude=0.3)
        _push_response(ws, "resp_2", pcm1)
        _step(engine)
        self.assertEqual(_finish_count(ws), 1)
        self.assertEqual(ws.sent[-1]["type"], "session.finish")
        self.assertEqual([e["text"] for e in _append_events(ws)], ["one", "two"])
        engine.advance(10)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(engine.turn_receipts[-1].segment_states, ("completed", "completed"))
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(_finish_count(ws), 1)
        self.assertTrue(_all_event_ids_unique(ws))
        _assert_no_secret(self, SECRET, adapter, engine)

    def test_seal_after_last_response_done_while_sink_draining_sends_finish_once(self):
        ws = FakeWebSocket([_session_created()])
        factory, adapter, sink, engine, _ = _setup(websockets=[ws])
        handle = _open(engine)
        _step(engine)
        ws.push(_session_updated())
        _step(engine)
        engine.append_segment(handle, 0, "long", "s0")
        pcm = tone_pcm(40, freq_hz=440, amplitude=0.4)
        _push_response(ws, "resp_1", pcm)
        _step(engine)
        self.assertEqual(_finish_count(ws), 0)
        self.assertEqual(engine.diagnostics().wait_phase, "draining")
        engine.advance(10)  # still draining buffered audio
        self.assertTrue(engine.diagnostics().active)
        self.assertTrue(engine.end_input(handle))
        self.assertEqual(_finish_count(ws), 1)
        self.assertTrue(engine.diagnostics().active)
        # session.finished arrives while playback is still draining.
        ws.push({"event_id": "evt_finished", "type": "session.finished"})
        engine.advance(10)
        self.assertTrue(engine.diagnostics().active)
        self.assertTrue(ws.closed)
        engine.advance(20)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(engine.turn_receipts[-1].consumed_bytes, len(pcm))
        self.assertEqual(_finish_count(ws), 1)
        self.assertEqual(ws.close_calls, [(1000, "finished")])
        self.assertEqual(sink.pending_bytes(), 0)

    def test_unsealed_peer_close_fails_but_sealed_finished_drain_completes(self):
        with self.subTest("unsealed_peer_close_fails_and_late_events_drop"):
            first_ws = FakeWebSocket([_session_created()])
            second_ws = FakeWebSocket([_session_created()])
            factory, adapter, sink, engine, _ = _setup(websockets=[first_ws, second_ws])
            handle = _open(engine, "unsealed-close")
            _step(engine)
            first_ws.push(_session_updated())
            _step(engine)
            engine.append_segment(handle, 0, "one", "s0")
            _push_response(first_ws, "resp_1", tone_pcm(10))
            _step(engine)
            engine.advance(10)  # seg0 done unsealed, waiting input
            self.assertTrue(engine.diagnostics().active)
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
            self.assertEqual(_finish_count(first_ws), 0)
            first_ws.peer_closed = True
            engine.advance(10)
            self.assertFalse(engine.diagnostics().active)
            turn = engine.turn_receipts[-1]
            self.assertEqual(turn.state, "failed")
            self.assertEqual(turn.error_code, "connection_closed")
            self.assertEqual(turn.segment_states, ("completed",))
            self.assertTrue(first_ws.closed)
            receipt_count = len(engine.segment_receipts)
            # Late events from the failed socket are never polled; old-gen callbacks drop.
            first_ws.push(_response_created("resp_old"))
            engine.advance(10)
            self.assertEqual(len(engine.segment_receipts), receipt_count)
            self.assertEqual(len(engine.turn_receipts), 1)

            # Same adapter can open a new generation with a fresh socket.
            nxt = _open(engine, "unsealed-recovery")
            self.assertGreater(nxt.playback_id, handle.playback_id)
            _step(engine)
            self.assertEqual(len(factory.calls), 2)
            second_ws.push(_session_updated())
            _step(engine)
            engine.append_segment(nxt, 0, "two", "s0")
            _push_response(second_ws, "resp_2", tone_pcm(10))
            _step(engine)
            engine.advance(10)
            engine.end_input(nxt)
            self.assertEqual(engine.turn_receipts[-1].playback_id, nxt.playback_id)
            self.assertEqual(engine.turn_receipts[-1].state, "completed")
            self.assertEqual(len(engine.turn_receipts), 2)

        with self.subTest("peer_close_after_sealed_finish_allows_drain"):
            ws = FakeWebSocket([_session_created()])
            factory, adapter, sink, engine, _ = _setup(websockets=[ws])
            handle = _open(engine, "sealed-close")
            _step(engine)
            ws.push(_session_updated())
            _step(engine)
            engine.append_segment(handle, 0, "one", "s0")
            self.assertTrue(engine.end_input(handle))
            _push_response(ws, "resp_1", tone_pcm(20))
            _step(engine)
            self.assertEqual(_finish_count(ws), 1)
            self.assertEqual(engine.diagnostics().wait_phase, "draining")
            ws.peer_closed = True
            engine.advance(20)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].state, "completed")
            self.assertEqual(sink.pending_bytes(), 0)

    def test_empty_incremental_stream_seal_fails_after_single_finish_when_ready(self):
        ws = FakeWebSocket([_session_created()])
        factory, adapter, sink, engine, _ = _setup(websockets=[ws])
        handle = _open(engine, "empty-adapter")
        _step(engine)
        ws.push(_session_updated())
        _step(engine)
        self.assertTrue(engine.end_input(handle))
        self.assertEqual(_finish_count(ws), 1)
        self.assertEqual(ws.sent[-1]["type"], "session.finish")
        self.assertFalse(engine.diagnostics().active)
        turn = engine.turn_receipts[-1]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "empty_stream")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(ws.close_calls[-1], (1000, "empty_stream"))
        self.assertEqual(len(engine.turn_receipts), 1)
        late_before = len(engine.segment_receipts)
        ws.push(_response_created("resp_late"))
        adapter.poll()
        engine.advance(10)
        self.assertEqual(len(engine.segment_receipts), late_before)
        self.assertEqual(len(engine.turn_receipts), 1)
        _assert_no_secret(self, SECRET, adapter, engine)

    def test_engine_timeout_with_adapter_cleans_up_and_accepts_new_turn(self):
        first_ws = FakeWebSocket([_session_created()])
        second_ws = FakeWebSocket([_session_created()])
        factory, adapter, sink, engine, _ = _setup(
            websockets=[first_ws, second_ws],
            first_audio_timeout_ms=30,
            input_idle_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = _open(engine, "timeout")
        _step(engine)
        first_ws.push(_session_updated())
        _step(engine)
        engine.append_segment(handle, 0, "one", "s0")
        self.assertEqual(_append_events(first_ws)[-1]["text"], "one")
        engine.advance(30)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].error_code, "first_audio_timeout")
        self.assertEqual(first_ws.close_calls[-1], (1000, "first_audio_timeout"))
        # Late server messages on old socket are harmless.
        _push_response(first_ws, "resp_late", tone_pcm(10))
        first_ws.incoming.append("not-json")
        adapter.poll()
        engine.advance(10)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)

        nxt = _open(engine, "after-timeout")
        _step(engine)
        self.assertEqual(len(factory.calls), 2)
        second_ws.push(_session_updated())
        _step(engine)
        engine.append_segment(nxt, 0, "two", "s0")
        _push_response(second_ws, "resp_2", tone_pcm(10))
        _step(engine)
        engine.advance(10)
        engine.end_input(nxt)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(len(engine.turn_receipts), 2)
        _assert_no_secret(self, SECRET, adapter, engine)


class IncrementalDashScopeDirectTests(unittest.TestCase):
    def test_adapter_rejects_bad_incremental_controls_and_sends_finish_once(self):
        ws = FakeWebSocket([_session_created(), _session_updated()])
        factory = FakeFactory(ws)
        adapter = DashScopeRealtimeTransport(enabled=True, websocket_factory=factory)
        events = []
        request = SynthesisRequest(
            playback_id=7,
            turn_id="direct",
            segments=(),
            pcm_format=FMT,
            incremental=True,
        )
        adapter.start(request, events.append, credential=SECRET)
        # Append queued before session.updated is processed; nothing sent yet.
        adapter.append_segment(7, SegmentSpec(0, "alpha", "s0"))
        self.assertEqual(ws.sent, [])
        with self.assertRaises(DashScopeTransportError):
            adapter.append_segment(7, SegmentSpec(2, "gap", "s2"))
        with self.assertRaises(DashScopeTransportError):
            adapter.append_segment(7, SegmentSpec(1, "dup", "s0"))
        adapter.poll()  # created + updated -> commits queued segment once
        self.assertEqual(
            _sent_types(ws),
            ["session.update", "input_text_buffer.append", "input_text_buffer.commit"],
        )
        self.assertEqual(ws.sent[1]["text"], "alpha")
        adapter.end_input(7)
        adapter.end_input(7)  # idempotent, no duplicate finish
        self.assertEqual(_finish_count(ws), 0)
        with self.assertRaises(DashScopeTransportError):
            adapter.append_segment(7, SegmentSpec(1, "late", "s1"))

        ws.push(_response_created("resp_1"))
        ws.push_audio(tone_pcm(10), response_id="resp_1")
        ws.push(_audio_done("resp_1"))
        ws.push(_response_done("resp_1"))
        adapter.poll()
        self.assertEqual(_finish_count(ws), 1)
        self.assertEqual(ws.sent[-1]["type"], "session.finish")
        self.assertEqual(len([e for e in ws.sent if e["type"] == "input_text_buffer.append"]), 1)
        self.assertEqual(len([e for e in ws.sent if e["type"] == "input_text_buffer.commit"]), 1)
        self.assertEqual(len([e["event_id"] for e in ws.sent]), len({e["event_id"] for e in ws.sent}))
        self.assertEqual([e.type for e in events], ["audio", "end"])
        adapter.stop(7, "completed")
        self.assertEqual(ws.close_calls[-1], (1000, "completed"))
        self.assertEqual(_finish_count(ws), 1)
        _assert_no_secret(self, SECRET, adapter, events)


if __name__ == "__main__":
    unittest.main()
