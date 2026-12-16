import unittest
from simulated_transport import SimulatedTransport
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    EngineClosedError,
    EngineReentrancyError,
    PcmFormat,
    PlaybackEngine,
    PlaybackTransport,
    SegmentSpec,
    SynthesisRequest,
    TransportEvent,
    pcm_rms_and_openness,
)

FMT = PcmFormat()
# 10 ms at 24000 Hz = 240 frames = 480 bytes
TICK_BYTES = 480


def _tone(ms=20, freq=440.0, amplitude=0.5):
    return tone_pcm(ms, freq_hz=freq, amplitude=amplitude)


def _harness(*, plan_on_start=False, audio_factory=None, block_ms=10, max_buffer=4 * 1024 * 1024):
    sim = SimulatedTransport(
        chunk_ms=20,
        audio_factory=audio_factory,
        plan_on_start=plan_on_start,
    )
    sink = DeterministicSilentSink(FMT)
    engine = PlaybackEngine(
        sim,
        sink,
        block_ms=block_ms,
        max_buffered_bytes_per_segment=max_buffer,
    )
    return sim, sink, engine


def _segments(*texts):
    return [SegmentSpec(i, text, f"seg-{i}") for i, text in enumerate(texts)]


def _terminal_segment_receipts(engine, playback_id=None):
    result = []
    for receipt in engine.segment_receipts:
        if not receipt.terminal:
            continue
        if playback_id is not None and receipt.playback_id != playback_id:
            continue
        result.append(receipt)
    return result


def assert_unique_terminals(testcase, engine):
    seg_keys = [r for r in engine.segment_receipts if r.terminal]
    key_counts = {}
    for receipt in seg_keys:
        key = (receipt.playback_id, receipt.seq)
        key_counts[key] = key_counts.get(key, 0) + 1
        testcase.assertTrue(receipt.state in ("completed", "interrupted", "cancelled", "failed"))
    testcase.assertTrue(all(count == 1 for count in key_counts.values()), key_counts)
    testcase.assertEqual(
        [r.playback_id for r in engine.turn_receipts],
        sorted({r.playback_id for r in engine.turn_receipts}),
    )
    testcase.assertEqual(
        len(engine.turn_receipts),
        len({r.playback_id for r in engine.turn_receipts}),
    )


class EarlyPlaybackAndOrderingTests(unittest.TestCase):
    def test_first_chunk_plays_before_segment_end(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("hello"))
        sim.emit_chunk(handle.playback_id, 0, _tone(20))
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(_terminal_segment_receipts(engine), [])

        engine.advance(10)

        self.assertEqual(sink.pending_bytes(), TICK_BYTES)
        self.assertNotIn("completed", [r.state for r in engine.segment_receipts])
        latest = engine.segment_receipts[-1]
        self.assertEqual(latest.state, "playing")
        self.assertFalse(latest.terminal)
        self.assertEqual(latest.consumed_bytes, TICK_BYTES)
        self.assertAlmostEqual(latest.position_ms, 10.0)
        self.assertEqual(engine.turn_receipts, [])
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "audio")
        self.assertGreater(engine.lipsync_timeline[-1].openness, 0.0)

    def test_late_events_after_completed_turn_are_dropped(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("x"))
        pb = handle.playback_id
        sim.emit_chunk(pb, 0, _tone(10))
        sim.emit_end(pb, 0)
        engine.advance(10)
        self.assertEqual(engine.turn_receipts[0].state, "completed")
        receipt_count = len(engine.segment_receipts)
        turn_count = len(engine.turn_receipts)
        cue_count = len(engine.lipsync_timeline)
        dropped = engine.diagnostics().dropped_events
        sim.emit_chunk(pb, 0, _tone(20))
        sim.emit_end(pb, 0)
        sim.emit_error(pb, "late", "late")
        engine.advance(20)
        self.assertEqual(engine.diagnostics().dropped_events, dropped + 3)
        self.assertEqual(len(engine.segment_receipts), receipt_count)
        self.assertEqual(len(engine.turn_receipts), turn_count)
        self.assertEqual(len(engine.lipsync_timeline), cue_count)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        assert_unique_terminals(self, engine)

    def test_received_is_distinct_from_playback_completed(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("hello"))
        sim.emit_chunk(handle.playback_id, 0, _tone(20))
        sim.emit_end(handle.playback_id, 0, )
        received = engine.segment_receipts[-1]
        self.assertEqual(received.state, "received")
        self.assertFalse(received.terminal)
        self.assertTrue(received.received_complete)
        self.assertFalse(received.playback_complete)
        self.assertEqual(received.received_bytes, 2 * TICK_BYTES)
        self.assertEqual(received.consumed_bytes, 0)
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(sink.pending_bytes(), 2 * TICK_BYTES)
        self.assertFalse(any(r.terminal for r in engine.segment_receipts))

        engine.advance(10)
        self.assertEqual([r for r in engine.segment_receipts if r.terminal], [])
        self.assertFalse(engine.turn_receipts)
        self.assertEqual(engine.segment_receipts[-1].consumed_frames, 240)

        engine.advance(10)
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual(len(terminals), 1)
        terminal = terminals[0]
        self.assertEqual(terminal.state, "completed")
        self.assertTrue(terminal.playback_complete)
        self.assertTrue(terminal.received_complete)
        self.assertEqual(terminal.consumed_bytes, terminal.received_bytes)
        self.assertAlmostEqual(terminal.position_ms, terminal.received_ms)
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "completed")
        self.assertTrue(turn.terminal)
        self.assertEqual(turn.consumed_bytes, 2 * TICK_BYTES)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(engine.lipsync_timeline[-1].openness, 0.0)
        self.assertEqual(engine.current_mouth, 0.0)
        assert_unique_terminals(self, engine)

    def test_multi_segment_strict_order_and_early_future_buffering(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("zero", "one", "two"))
        pb = handle.playback_id
        pcm0, pcm1, pcm2 = _tone(20, 300), _tone(10, 500), _tone(20, 700)
        # Deliver segments out of order: future segments arrive first and end.
        sim.emit_chunk(pb, 2, pcm2)
        sim.emit_end(pb, 2)
        sim.emit_chunk(pb, 1, pcm1)
        sim.emit_end(pb, 1)
        # Future audio is held by the engine, not pushed into the sink.
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, len(pcm1) + len(pcm2))
        self.assertEqual(engine.segment_receipts[-1].seq, 1)
        self.assertEqual(engine.segment_receipts[-1].state, "received")

        sim.emit_chunk(pb, 0, pcm0)
        sim.emit_end(pb, 0)
        self.assertEqual(sink.pending_bytes(), len(pcm0))
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, len(pcm1) + len(pcm2))

        engine.advance(10)
        audio_cues = [c for c in engine.lipsync_timeline if c.kind == "audio"]
        self.assertEqual([c.seq for c in audio_cues], [0])
        self.assertEqual([r.seq for r in _terminal_segment_receipts(engine)], [])

        engine.advance(10)
        # Segment 0 just completed; segment 1 was activated and moved to sink.
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual([(r.seq, r.state) for r in terminals], [(0, "completed")])
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, len(pcm2))
        self.assertEqual(sink.pending_bytes(), len(pcm1))

        engine.advance(10)
        audio_cues = [c for c in engine.lipsync_timeline if c.kind == "audio"]
        self.assertEqual([c.seq for c in audio_cues], [0, 0, 1])
        self.assertEqual(
            [(r.seq, r.state) for r in _terminal_segment_receipts(engine)],
            [(0, "completed"), (1, "completed")],
        )
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, 0)
        self.assertEqual(sink.pending_bytes(), len(pcm2))

        engine.advance(10)
        audio_cues = [c for c in engine.lipsync_timeline if c.kind == "audio"]
        self.assertEqual([c.seq for c in audio_cues], [0, 0, 1, 2])
        self.assertEqual(sink.pending_bytes(), len(pcm2) // 2)

        engine.advance(10)
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual(
            [(r.seq, r.state) for r in terminals],
            [(0, "completed"), (1, "completed"), (2, "completed")],
        )
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(engine.turn_receipts[0].state, "completed")
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.received_bytes, len(pcm0) + len(pcm1) + len(pcm2))
        self.assertEqual(turn.consumed_bytes, turn.received_bytes)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, 0)
        self.assertEqual(engine.diagnostics().sink_pending_bytes, 0)
        self.assertEqual(sim.active_playbacks, frozenset())
        self.assertEqual(sim.stops, ((pb, "completed"),))
        assert_unique_terminals(self, engine)

    def test_planned_streaming_transport_end_to_end(self):
        sim, sink, engine = _harness(plan_on_start=True)
        handle = engine.start_turn("planned", _segments("first segment", "second"))
        pb = handle.playback_id
        self.assertGreater(sim.pending_event_count, 0)

        # Deliver only the first planned 20 ms chunk, then advance one 10 ms tick.
        self.assertTrue(sim.deliver_next())
        engine.advance(10)
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, TICK_BYTES)
        self.assertFalse(any(r.terminal for r in engine.segment_receipts))
        self.assertEqual(engine.turn_receipts, [])

        delivered = 1 + sim.deliver_all()
        self.assertGreater(delivered, 2)
        while engine.diagnostics().active:
            engine.advance(10)
            self.assertLess(engine.now_ms, 10000)

        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "completed")
        self.assertEqual(turn.playback_id, pb)
        self.assertEqual(turn.consumed_bytes, turn.received_bytes)
        self.assertGreater(turn.consumed_bytes, 0)
        completed = _terminal_segment_receipts(engine)
        self.assertEqual([r.state for r in completed], ["completed", "completed"])
        self.assertEqual([r.seq for r in completed], [0, 1])
        audio_seqs = [c.seq for c in engine.lipsync_timeline if c.kind == "audio"]
        self.assertEqual(audio_seqs, sorted(audio_seqs))
        self.assertEqual(sim.stops, ((pb, "completed"),))
        self.assertEqual(sim.pending_event_count, 0)
        assert_unique_terminals(self, engine)


class InterruptCancelAndIsolationTests(unittest.TestCase):
    def test_interrupt_stops_immediately_clears_buffers_and_drops_late_events(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("one", "two"))
        pb = handle.playback_id
        pcm = _tone(40)
        sim.emit_chunk(pb, 0, pcm)
        engine.advance(10)
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, TICK_BYTES)
        self.assertEqual(sink.pending_bytes(), len(pcm) - TICK_BYTES)
        before_receipts = len(engine.segment_receipts)
        before_cues = len(engine.lipsync_timeline)

        self.assertTrue(engine.interrupt("user_barge_in", playback_id=pb))

        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().sink_pending_bytes, 0)
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual([(r.seq, r.state) for r in terminals], [(0, "interrupted"), (1, "interrupted")])
        self.assertEqual(terminals[0].consumed_bytes, TICK_BYTES)
        self.assertEqual(terminals[0].consumed_frames, 240)
        self.assertFalse(terminals[0].playback_complete)
        self.assertEqual(terminals[1].consumed_bytes, 0)
        self.assertEqual(terminals[1].received_bytes, 0)
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "interrupted")
        self.assertEqual(turn.reason, "user_barge_in")
        self.assertEqual(turn.consumed_frames, 240)
        reset = engine.lipsync_timeline[-1]
        self.assertEqual(reset.kind, "reset")
        self.assertEqual(reset.openness, 0.0)
        self.assertEqual(reset.start_ms, reset.end_ms)
        self.assertEqual(reset.start_ms, 10)
        self.assertEqual(sim.stops, ((pb, "user_barge_in"),))
        self.assertEqual(sim.active_playbacks, frozenset())

        # Late chunk, end, and error from the cancelled transport callback.
        dropped_before = engine.diagnostics().dropped_events
        sim.emit_chunk(pb, 0, _tone(20, 880))
        sim.emit_end(pb, 0)
        sim.emit_error(pb, "late_error", "late")
        receipt_count = len(engine.segment_receipts)
        turn_count = len(engine.turn_receipts)
        cue_count = len(engine.lipsync_timeline)
        engine.advance(30)
        self.assertEqual(engine.diagnostics().dropped_events, dropped_before + 3)
        self.assertEqual(len(engine.segment_receipts), receipt_count)
        self.assertEqual(len(engine.turn_receipts), turn_count)
        self.assertEqual(len(engine.lipsync_timeline), cue_count)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertFalse(engine.interrupt(playback_id=pb))
        self.assertFalse(engine.cancel(playback_id=pb))
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(len(engine.segment_receipts), receipt_count)
        assert_unique_terminals(self, engine)

    def test_new_turn_supersedes_and_reused_business_ids_are_isolated(self):
        sim, sink, engine = _harness()
        first = engine.start_turn("reused-turn", [SegmentSpec(0, "same text", "reused-seg")])
        old_pb = first.playback_id
        sim.emit_chunk(old_pb, 0, _tone(40))
        engine.advance(10)
        old_consumed = TICK_BYTES

        second = engine.start_turn("reused-turn", [SegmentSpec(0, "same text", "reused-seg")])
        new_pb = second.playback_id
        self.assertGreater(new_pb, old_pb)
        old_terminals = [r for r in _terminal_segment_receipts(engine) if r.playback_id == old_pb]
        self.assertEqual(len(old_terminals), 1)
        self.assertEqual(old_terminals[0].state, "interrupted")
        self.assertEqual(old_terminals[0].reason, "superseded")
        self.assertEqual(old_terminals[0].consumed_bytes, old_consumed)
        self.assertEqual(sim.stops[0], (old_pb, "superseded"))
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.turn_receipts[-1].reason, "superseded")

        # A stale control carrying the old playback_id must not cancel the new turn.
        self.assertFalse(engine.cancel("stale_cancel", playback_id=old_pb))
        self.assertFalse(engine.interrupt("stale_interrupt", turn_id="other-turn"))

        # Old-generation callbacks reuse the same turn_id/segment_id but old token.
        sim.emit_chunk(old_pb, 0, _tone(20, 999))
        sim.emit_end(old_pb, 0)
        sim.emit_error(old_pb, "stale", "stale error")
        self.assertEqual(engine.active_handle, second)
        self.assertFalse(any(r.playback_id == old_pb and r.state == "failed" for r in engine.turn_receipts))

        sim.emit_chunk(new_pb, 0, _tone(20, 440))
        sim.emit_end(new_pb, 0)
        engine.advance(10)
        engine.advance(10)
        self.assertEqual(engine.turn_receipts[-1].playback_id, new_pb)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        new_terminals = [r for r in _terminal_segment_receipts(engine) if r.playback_id == new_pb]
        self.assertEqual([(r.state, r.consumed_bytes) for r in new_terminals], [("completed", 2 * TICK_BYTES)])
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(sim.stops, ((old_pb, "superseded"), (new_pb, "completed")))
        assert_unique_terminals(self, engine)

    def test_cancel_active_and_before_audio(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("one", "two"))
        pb = handle.playback_id
        sim.emit_chunk(pb, 1, _tone(20, 700))  # early future audio
        sim.emit_chunk(pb, 0, _tone(40))
        engine.advance(10)
        self.assertGreater(engine.diagnostics().engine_buffered_bytes, 0)
        self.assertTrue(engine.cancel("user_cancel", playback_id=pb))
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual([r.state for r in terminals], ["cancelled", "cancelled"])
        self.assertEqual(terminals[0].consumed_bytes, TICK_BYTES)
        self.assertEqual(terminals[1].consumed_bytes, 0)
        self.assertEqual(terminals[1].received_bytes, 2 * TICK_BYTES)
        self.assertEqual(engine.turn_receipts[-1].state, "cancelled")
        self.assertEqual(engine.turn_receipts[-1].reason, "user_cancel")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, 0)
        self.assertEqual(sim.stops, ((pb, "user_cancel"),))
        self.assertFalse(engine.cancel(playback_id=pb))
        self.assertFalse(engine.interrupt(playback_id=pb))
        # Late audio after cancel is rejected without resurrecting playback.
        sim.emit_chunk(pb, 1, _tone(20))
        sim.emit_end(pb, 1)
        engine.advance(20)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(engine.lipsync_timeline[-1].openness, 0.0)

        # Cancel before any audio arrives: every segment gets one terminal receipt.
        second = engine.start_turn("t2", _segments("a", "b", "c"))
        engine.advance(10)  # active but no audio -> underrun cue
        self.assertTrue(engine.cancel(playback_id=second.playback_id))
        new_terminals = [r for r in _terminal_segment_receipts(engine) if r.playback_id == second.playback_id]
        self.assertEqual([r.state for r in new_terminals], ["cancelled"] * 3)
        self.assertTrue(all(r.consumed_bytes == 0 and r.received_bytes == 0 for r in new_terminals))
        self.assertEqual(engine.turn_receipts[-1].state, "cancelled")
        self.assertEqual(sink.pending_bytes(), 0)
        assert_unique_terminals(self, engine)

    def test_planned_events_are_reclaimed_on_cancel(self):
        sim, sink, engine = _harness(plan_on_start=True)
        handle = engine.start_turn("planned", _segments("first segment", "second"))
        self.assertGreater(sim.pending_event_count, 0)
        self.assertTrue(sim.deliver_next())
        engine.advance(10)
        self.assertTrue(engine.cancel(playback_id=handle.playback_id))
        self.assertEqual(sim.pending_event_count, 0)
        self.assertEqual(sim.active_playbacks, frozenset())
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.diagnostics().sink_pending_bytes, 0)
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, 0)


class CallbackReentrancyTests(unittest.TestCase):
    def _make_engine(self, **callbacks):
        sim = SimulatedTransport(plan_on_start=False)
        sink = DeterministicSilentSink(FMT)
        engine = PlaybackEngine(sim, sink, **callbacks)
        return sim, sink, engine

    def test_start_turn_inside_replaced_turn_terminal_callbacks_is_rejected(self):
        attempts = []
        saw_turn_receipt = []

        def on_segment(receipt):
            if receipt.terminal and receipt.turn_id == "old":
                try:
                    engine.start_turn("inner-seg", _segments("inner"))
                    attempts.append("started-seg")
                except Exception as exc:
                    attempts.append(exc)

        def on_turn(receipt):
            saw_turn_receipt.append(receipt)
            if receipt.turn_id == "old":
                try:
                    engine.start_turn("inner-turn", _segments("inner"))
                    attempts.append("started-turn")
                except Exception as exc:
                    attempts.append(exc)

        sim, sink, engine = self._make_engine(
            on_segment_receipt=on_segment, on_turn_receipt=on_turn
        )
        old = engine.start_turn("old", _segments("old"))
        sim.emit_chunk(old.playback_id, 0, _tone(20))
        engine.advance(10)

        outer = engine.start_turn("outer", _segments("outer"))

        self.assertEqual(len(attempts), 2)
        self.assertTrue(all(isinstance(a, EngineReentrancyError) for a in attempts), attempts)
        self.assertEqual(engine.diagnostics().callback_errors, 0)
        self.assertEqual(engine.active_handle, outer)
        self.assertEqual(engine.diagnostics().active, True)
        self.assertEqual(sim.started_playbacks, (old.playback_id, outer.playback_id))
        self.assertEqual(sim.active_playbacks, frozenset({outer.playback_id}))
        self.assertEqual(sim.stops, ((old.playback_id, "superseded"),))
        self.assertFalse(any(r.turn_id.startswith("inner") for r in engine.turn_receipts))
        old_turn = [r for r in engine.turn_receipts if r.playback_id == old.playback_id]
        self.assertEqual(len(old_turn), 1)
        self.assertEqual(old_turn[0].state, "interrupted")
        old_segment_terminals = [
            r for r in _terminal_segment_receipts(engine, old.playback_id)
        ]
        self.assertEqual([r.state for r in old_segment_terminals], ["interrupted"])

        # The outer replacement is healthy and can still complete normally.
        sim.emit_chunk(outer.playback_id, 0, _tone(10))
        sim.emit_end(outer.playback_id, 0)
        engine.advance(10)
        self.assertEqual(engine.turn_receipts[-1].playback_id, outer.playback_id)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(sim.stops[-1], (outer.playback_id, "completed"))
        assert_unique_terminals(self, engine)

    def test_uncaught_reentrant_start_is_counted_and_outer_turn_survives(self):
        def on_turn(receipt):
            if receipt.turn_id == "old":
                engine.start_turn("inner", _segments("inner"))  # deliberately uncaught

        sim, sink, engine = self._make_engine(on_turn_receipt=on_turn)
        old = engine.start_turn("old", _segments("old"))
        outer = engine.start_turn("outer", _segments("outer"))
        self.assertEqual(engine.active_handle, outer)
        self.assertEqual(engine.diagnostics().callback_errors, 1)
        self.assertEqual(sim.started_playbacks, (old.playback_id, outer.playback_id))
        self.assertEqual(sim.active_playbacks, frozenset({outer.playback_id}))
        self.assertEqual(len([r for r in engine.turn_receipts if r.playback_id == old.playback_id]), 1)
        self.assertFalse(any(r.turn_id == "inner" for r in engine.turn_receipts))
        self.assertEqual(sink.pending_bytes(), 0)

    def test_close_terminal_callback_cannot_start_or_advance_closed_engine(self):
        attempts = []

        def on_turn(receipt):
            if receipt.turn_id == "old":
                for label, operation in (
                    ("start", lambda: engine.start_turn("late", _segments("late"))),
                    ("advance", lambda: engine.advance(10)),
                ):
                    try:
                        operation()
                        attempts.append((label, "ok"))
                    except Exception as exc:
                        attempts.append((label, exc))

        sim, sink, engine = self._make_engine(on_turn_receipt=on_turn)
        old = engine.start_turn("old", _segments("old"))
        sim.emit_chunk(old.playback_id, 0, _tone(20))
        engine.advance(10)

        engine.close()

        self.assertEqual([label for label, _ in attempts], ["start", "advance"])
        self.assertTrue(all(isinstance(exc, EngineClosedError) for _, exc in attempts), attempts)
        self.assertTrue(engine.closed)
        self.assertIsNone(engine.active_handle)
        self.assertFalse(engine.diagnostics().active)
        self.assertTrue(engine.diagnostics().closed)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertTrue(sim.closed)
        self.assertEqual(sim.started_playbacks, (old.playback_id,))
        self.assertEqual(sim.active_playbacks, frozenset())
        self.assertEqual(sim.stops, ((old.playback_id, "engine_closed"),))
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(engine.turn_receipts[0].state, "cancelled")
        self.assertEqual(engine.turn_receipts[0].reason, "engine_closed")
        self.assertEqual(
            [r.state for r in _terminal_segment_receipts(engine)],
            ["cancelled"],
        )
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(engine.current_mouth, 0.0)
        with self.assertRaises(EngineClosedError):
            engine.start_turn("after-close", _segments("x"))

    def test_close_inside_callback_is_rejected_and_normal_interrupt_still_works(self):
        state = {"engine": None}
        attempts = []

        def on_segment(receipt):
            if receipt.state == "playing" and receipt.turn_id == "bar":
                try:
                    state["engine"].interrupt("reentrant")
                    attempts.append("interrupted")
                except Exception as exc:
                    attempts.append(exc)

        def on_turn(receipt):
            if receipt.turn_id == "bar":
                try:
                    state["engine"].close()
                    attempts.append("closed")
                except Exception as exc:
                    attempts.append(exc)

        sim, sink, engine = self._make_engine(
            on_segment_receipt=on_segment, on_turn_receipt=on_turn
        )
        state["engine"] = engine
        handle = engine.start_turn("bar", _segments("bar"))
        sim.emit_chunk(handle.playback_id, 0, _tone(20))
        engine.advance(10)  # playing receipt callback cannot interrupt
        self.assertEqual(len(attempts), 1)
        self.assertIsInstance(attempts[0], EngineReentrancyError)
        self.assertEqual(engine.active_handle, handle)
        self.assertFalse(engine.closed)

        # External interrupt remains fully functional.
        self.assertTrue(engine.interrupt("user_barge_in", playback_id=handle.playback_id))
        self.assertIsInstance(attempts[-1], EngineReentrancyError)
        self.assertFalse(engine.closed)
        self.assertIsNone(engine.active_handle)
        self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
        self.assertEqual(engine.turn_receipts[-1].reason, "user_barge_in")
        self.assertEqual(sim.stops, ((handle.playback_id, "user_barge_in"),))
        self.assertEqual(engine.diagnostics().callback_errors, 0)

        # After the outer call returns, starting and closing work normally.
        second = engine.start_turn("second", _segments("second"))
        self.assertEqual(engine.active_handle, second)
        engine.close()
        self.assertTrue(engine.closed)
        self.assertIsNone(engine.active_handle)
        self.assertEqual(engine.turn_receipts[-1].playback_id, second.playback_id)
        self.assertEqual(engine.turn_receipts[-1].state, "cancelled")
        assert_unique_terminals(self, engine)


class FailureAndCleanupTests(unittest.TestCase):
    def test_transport_error_event_fails_once_and_cleans_up(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("one", "two"))
        pb = handle.playback_id
        sim.emit_chunk(pb, 0, _tone(40))
        engine.advance(10)
        sim.emit_error(pb, "provider_down", "synthesis failed")
        sim.emit_chunk(pb, 0, _tone(20))
        sim.emit_end(pb, 0)
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual([r.state for r in terminals], ["failed", "failed"])
        self.assertTrue(all(r.terminal and not r.playback_complete for r in terminals))
        self.assertEqual(terminals[0].consumed_bytes, TICK_BYTES)
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "provider_down")
        self.assertEqual(turn.error_message, "synthesis failed")
        self.assertEqual(turn.reason, "transport_error")
        self.assertEqual(engine.diagnostics().last_error_code, "provider_down")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(sim.stops, ((pb, "transport_error"),))
        self.assertEqual(engine.diagnostics().dropped_events, 2)
        assert_unique_terminals(self, engine)
        # Late error/end after terminal does not overwrite the terminal receipt.
        sim.emit_error(pb, "again", "again")
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertFalse(engine.diagnostics().active)

    def test_empty_segment_end_fails(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("x"))
        sim.emit_end(handle.playback_id, 0)
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual([(r.state, r.reason) for r in terminals], [("failed", "empty_segment")])
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "empty_segment")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(sim.stops, ((handle.playback_id, "empty_segment"),))
        assert_unique_terminals(self, engine)

    def test_odd_pcm_byte_count_fails_and_flushes(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("x"))
        sim.emit_chunk(handle.playback_id, 0, b"\x01\x00\x02")
        sim.emit_end(handle.playback_id, 0)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "odd_pcm_byte_count")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        assert_unique_terminals(self, engine)

    def test_chunk_after_end_and_duplicate_end_fail(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("x"))
        pb = handle.playback_id
        sim.emit_chunk(pb, 0, _tone(20))
        sim.emit_end(pb, 0)
        sim.emit_chunk(pb, 0, _tone(20))  # not consumed yet; segment already ended
        self.assertEqual(engine.turn_receipts[0].error_code, "chunk_after_end")
        self.assertEqual(sink.pending_bytes(), 0)
        assert_unique_terminals(self, engine)

        sim2, sink2, engine2 = _harness()
        h2 = engine2.start_turn("t2", _segments("x"))
        sim2.emit_chunk(h2.playback_id, 0, _tone(20))
        sim2.emit_end(h2.playback_id, 0)
        sim2.emit_end(h2.playback_id, 0)
        self.assertEqual(engine2.turn_receipts[0].error_code, "duplicate_end")
        self.assertEqual(sink2.pending_bytes(), 0)
        assert_unique_terminals(self, engine2)

    def test_invalid_seq_unknown_event_and_buffer_limit_fail(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("x"))
        sim.emit_chunk(handle.playback_id, 5, _tone(20))
        self.assertEqual(engine.turn_receipts[0].error_code, "protocol_error")
        assert_unique_terminals(self, engine)

        sim2, sink2, engine2 = _harness()
        h2 = engine2.start_turn("t2", _segments("x"))
        sim2.emit_event(TransportEvent("mystery", h2.playback_id, seq=0))
        self.assertEqual(engine2.turn_receipts[0].error_code, "protocol_error")

        sim3, sink3, engine3 = _harness(max_buffer=1000)
        h3 = engine3.start_turn("t3", _segments("a", "b"))
        sim3.emit_chunk(h3.playback_id, 1, _tone(20))  # 960 bytes -> under limit
        self.assertTrue(engine3.diagnostics().active)
        sim3.emit_chunk(h3.playback_id, 1, _tone(20))  # exceeds 1000 bytes
        self.assertEqual(engine3.turn_receipts[0].error_code, "buffer_limit_exceeded")
        self.assertEqual(engine3.diagnostics().engine_buffered_bytes, 0)
        self.assertEqual(sink3.pending_bytes(), 0)
        self.assertFalse(engine3.diagnostics().active)

    def test_transport_start_failure_redacts_credential(self):
        class SecretFailingTransport(PlaybackTransport):
            def __init__(self):
                self.stops = []
                self.closed = False

            def start(self, request, emit, *, credential=None):
                raise RuntimeError(f"handshake rejected for {credential}")

            def stop(self, playback_id, reason):
                self.stops.append((playback_id, reason))

            def close(self):
                self.closed = True

        transport = SecretFailingTransport()
        sink = DeterministicSilentSink(FMT)
        engine = PlaybackEngine(transport, sink)
        secret = "sk-offline-secret-value"
        handle = engine.start_turn("t1", _segments("x"), transport_credential=secret)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.turn_receipts[0].state, "failed")
        self.assertEqual(engine.turn_receipts[0].error_code, "transport_start_failed")
        self.assertIn("[redacted]", engine.turn_receipts[0].error_message)
        self.assertNotIn(secret, engine.turn_receipts[0].error_message)
        self.assertNotIn(secret, repr(engine.turn_receipts))
        self.assertNotIn(secret, repr(engine.segment_receipts))
        self.assertNotIn(secret, repr(engine.diagnostics()))
        self.assertNotIn(secret, vars(engine))
        self.assertEqual(transport.stops, [(handle.playback_id, "transport_start_failed")])
        self.assertEqual(engine.diagnostics().active, False)
        # Engine never retains the credential.
        for value in vars(engine).values():
            self.assertNotEqual(value, secret)
        assert_unique_terminals(self, engine)

    def test_sink_failure_fails_turn_and_cleans_resources(self):
        class FailingSink(DeterministicSilentSink):
            def __init__(self):
                super().__init__(FMT)
                self.fail_enqueue = False
                self.flushed = 0

            def enqueue(self, playback_id, seq, pcm):
                if self.fail_enqueue:
                    raise OSError("output device unavailable")
                super().enqueue(playback_id, seq, pcm)

            def flush(self):
                self.flushed += 1
                return super().flush()

        sim = SimulatedTransport(plan_on_start=False)
        sink = FailingSink()
        engine = PlaybackEngine(sim, sink)
        handle = engine.start_turn("t1", _segments("x"))
        sink.fail_enqueue = True
        sim.emit_chunk(handle.playback_id, 0, _tone(20))
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "audio_output_error")
        self.assertIn("output device unavailable", turn.error_message)
        self.assertGreaterEqual(sink.flushed, 1)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(sim.stops, ((handle.playback_id, "audio_output_error"),))
        assert_unique_terminals(self, engine)

    def test_sink_advance_failure_fails_turn_and_cleans_up(self):
        class FailingAdvanceSink(DeterministicSilentSink):
            def __init__(self):
                super().__init__(FMT)
                self.fail_advance = False

            def advance(self, ms):
                if self.fail_advance:
                    raise OSError("clock device lost")
                return super().advance(ms)

        sim = SimulatedTransport(plan_on_start=False)
        sink = FailingAdvanceSink()
        engine = PlaybackEngine(sim, sink)
        handle = engine.start_turn("t1", _segments("x"))
        sim.emit_chunk(handle.playback_id, 0, _tone(20))
        sink.fail_advance = True
        engine.advance(10)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "audio_output_error")
        self.assertIn("clock device lost", turn.error_message)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(sim.stops, ((handle.playback_id, "audio_output_error"),))
        assert_unique_terminals(self, engine)

    def test_close_cancels_and_releases_resources_idempotently(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("one", "two"))
        pb = handle.playback_id
        sim.emit_chunk(pb, 1, _tone(20, 700))
        sim.emit_chunk(pb, 0, _tone(20))
        engine.advance(10)
        self.assertTrue(engine.diagnostics().active)

        engine.close()
        self.assertTrue(engine.closed)
        self.assertFalse(engine.diagnostics().active)
        terminals = _terminal_segment_receipts(engine)
        self.assertEqual([r.state for r in terminals], ["cancelled", "cancelled"])
        self.assertEqual(engine.turn_receipts[0].reason, "engine_closed")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertTrue(sim.closed)
        self.assertEqual(sim.active_playbacks, frozenset())
        self.assertTrue(engine.diagnostics().closed)
        self.assertEqual(engine.diagnostics().last_error_code, None)

        engine.close()  # idempotent
        self.assertEqual(len(engine.turn_receipts), 1)
        with self.assertRaises(EngineClosedError):
            engine.start_turn("t2", _segments("x"))
        with self.assertRaises(EngineClosedError):
            engine.advance(10)
        self.assertFalse(engine.interrupt())
        self.assertFalse(engine.cancel())
        assert_unique_terminals(self, engine)

    def test_validation_errors_do_not_disturb_active_turn(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("ok"))
        bad_cases = [
            ("", _segments("x")),
            ("t2", []),
            ("t2", [SegmentSpec(1, "x")]),
            ("t2", [SegmentSpec(0, "")]),
            ("t2", [SegmentSpec(0, "a", "dup"), SegmentSpec(1, "b", "dup")]),
        ]
        for turn_id, segments in bad_cases:
            with self.assertRaises((ValueError, TypeError)):
                engine.start_turn(turn_id, segments)
            self.assertEqual(engine.active_handle, handle)
            self.assertFalse(any(r.turn_id == "t2" for r in engine.turn_receipts))
        with self.assertRaises(ValueError):
            engine.advance(-1)
        with self.assertRaises(ValueError):
            engine.advance(True)
        with self.assertRaises(TypeError):
            engine.start_turn("t2", [(0, "x")])
        engine.cancel(playback_id=handle.playback_id)
        self.assertFalse(engine.diagnostics().active)


class SinkGranularityTests(unittest.TestCase):
    def test_ten_one_ms_chunks_consumed_in_one_10ms_advance(self):
        sink = DeterministicSilentSink(FMT)
        ten_ms = tone_pcm(10, freq_hz=440, amplitude=0.5)
        self.assertEqual(len(ten_ms), 480)
        for offset in range(0, len(ten_ms), 48):  # 1 ms = 48 bytes
            sink.enqueue(7, 0, ten_ms[offset : offset + 48])
        self.assertEqual(sink.pending_bytes(), 480)
        blocks = sink.advance(10)
        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        self.assertEqual((block.playback_id, block.seq), (7, 0))
        self.assertEqual(block.frames, 240)
        self.assertEqual(block.pcm, ten_ms)
        self.assertEqual((block.clock_start_ms, block.clock_end_ms), (0, 10))
        self.assertEqual(sink.now_ms, 10)
        self.assertEqual(sink.pending_bytes(), 0)

    def test_odd_byte_split_chunks_are_coalesced_into_complete_frames(self):
        sink = DeterministicSilentSink(FMT)
        ten_ms = tone_pcm(10, freq_hz=300, amplitude=0.4)
        for piece in (ten_ms[:3], ten_ms[3:5], ten_ms[5:97], ten_ms[97:]):
            sink.enqueue(1, 0, piece)
        blocks = sink.advance(10)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].pcm, ten_ms)
        self.assertEqual(blocks[0].frames, 240)
        self.assertEqual(sink.pending_bytes(), 0)

    def test_same_pcm_different_granularity_same_receipts_and_lipsync(self):
        ten_ms = tone_pcm(10, freq_hz=440, amplitude=0.5)

        def run(granularities, ticks):
            sim, sink, engine = _harness()
            handle = engine.start_turn("granularity", [SegmentSpec(0, "x", "s0")])
            pb = handle.playback_id
            cursor = 0
            for size in granularities:
                self.assertGreater(size, 0)
                sim.emit_chunk(pb, 0, ten_ms[cursor : cursor + size])
                cursor += size
            self.assertEqual(cursor, len(ten_ms))
            sim.emit_end(pb, 0)
            for tick in ticks:
                engine.advance(tick)
            return sink, engine

        sink_single, engine_single = run([len(ten_ms)], [10])
        sink_chunked, engine_chunked = run([48] * 10, [10])
        self.assertEqual(sink_single.now_ms, sink_chunked.now_ms)
        self.assertEqual(sink_single.pending_bytes(), 0)
        self.assertEqual(sink_chunked.pending_bytes(), 0)
        self.assertEqual(engine_single.turn_receipts[-1], engine_chunked.turn_receipts[-1])
        seg_single = _terminal_segment_receipts(engine_single)
        seg_chunked = _terminal_segment_receipts(engine_chunked)
        self.assertEqual(seg_single, seg_chunked)
        cues_single = [c for c in engine_single.lipsync_timeline if c.kind == "audio"]
        cues_chunked = [c for c in engine_chunked.lipsync_timeline if c.kind == "audio"]
        self.assertEqual(cues_single, cues_chunked)
        self.assertEqual(len(cues_chunked), 1)
        self.assertEqual((cues_chunked[0].start_ms, cues_chunked[0].end_ms), (0, 10))
        self.assertAlmostEqual(cues_chunked[0].openness, 0.353553, delta=0.01)
        self.assertEqual(engine_chunked.now_ms, 10)

        # Partial advances must also match for both granularities.
        sink_a, engine_a = run([len(ten_ms)], [5, 5])
        sink_b, engine_b = run([48] * 10, [5, 5])
        cues_a = [c for c in engine_a.lipsync_timeline if c.kind == "audio"]
        cues_b = [c for c in engine_b.lipsync_timeline if c.kind == "audio"]
        self.assertEqual(cues_a, cues_b)
        self.assertEqual(sink_a.now_ms, sink_b.now_ms)
        self.assertEqual(sink_a.pending_bytes(), 0)
        self.assertEqual(sink_b.pending_bytes(), 0)
        self.assertEqual([(c.start_ms, c.end_ms) for c in cues_b], [(0, 5), (5, 10)])
        self.assertTrue(all(c.openness > 0.3 for c in cues_b))

    def test_engine_advance_10ms_consumes_ten_queued_chunks_before_end(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("chunks", [SegmentSpec(0, "x", "s0")])
        pb = handle.playback_id
        ten_ms = tone_pcm(10, freq_hz=440, amplitude=0.5)
        for offset in range(0, len(ten_ms), 48):
            sim.emit_chunk(pb, 0, ten_ms[offset : offset + 48])
        sim.emit_end(pb, 0)
        self.assertEqual(sink.pending_bytes(), 480)
        engine.advance(10)
        terminal = _terminal_segment_receipts(engine)
        self.assertEqual([r.state for r in terminal], ["completed"])
        self.assertEqual(terminal[0].consumed_frames, 240)
        self.assertEqual(terminal[0].consumed_bytes, 480)
        self.assertAlmostEqual(terminal[0].position_ms, 10.0)
        cues = [c for c in engine.lipsync_timeline if c.kind == "audio"]
        self.assertEqual(len(cues), 1)
        self.assertEqual((cues[0].start_ms, cues[0].end_ms), (0, 10))
        self.assertEqual(engine.now_ms, 10)
        self.assertEqual(sink.pending_bytes(), 0)


class LipSyncTests(unittest.TestCase):
    def test_rms_openness_units_silence_and_reset(self):
        rms, openness = pcm_rms_and_openness(_tone(10, amplitude=0.5))
        self.assertAlmostEqual(rms, 0.5 / (2 ** 0.5), delta=0.01)
        self.assertAlmostEqual(openness, rms)
        self.assertEqual(pcm_rms_and_openness(b"")[0], 0.0)
        self.assertEqual(pcm_rms_and_openness(b"\x00\x00" * 10), (0.0, 0.0))
        rms_max, openness_max = pcm_rms_and_openness(b"\x00\x80" * 10, openness_gain=2.0)
        self.assertEqual(rms_max, 1.0)
        self.assertEqual(openness_max, 1.0)

        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("audio", "quiet"))
        pb = handle.playback_id
        # Tick 0-10 ms: loud audio. Tick 10-20 ms: silent PCM. Tick 20-30 ms: underrun.
        sim.emit_chunk(pb, 0, _tone(10, amplitude=0.5))
        engine.advance(10)
        loud = engine.lipsync_timeline[-1]
        self.assertEqual(loud.kind, "audio")
        self.assertEqual((loud.start_ms, loud.end_ms), (0, 10))
        self.assertAlmostEqual(loud.openness, 0.353553, delta=0.01)
        self.assertGreater(engine.current_mouth, 0.3)

        sim.emit_chunk(pb, 0, silence_pcm(10))
        engine.advance(10)
        quiet = engine.lipsync_timeline[-1]
        self.assertEqual(quiet.kind, "audio")
        self.assertEqual((quiet.start_ms, quiet.end_ms), (10, 20))
        self.assertEqual(quiet.openness, 0.0)
        self.assertEqual(quiet.rms, 0.0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, 2 * TICK_BYTES)

        engine.advance(10)
        underrun = engine.lipsync_timeline[-1]
        self.assertEqual(underrun.kind, "underrun")
        self.assertEqual((underrun.start_ms, underrun.end_ms), (20, 30))
        self.assertEqual(underrun.openness, 0.0)
        self.assertEqual(engine.current_mouth, 0.0)

        # Leave a loud chunk queued, then stop: immediate zero reset, no stale cue after it.
        sim.emit_chunk(pb, 0, _tone(10, amplitude=0.8))
        self.assertTrue(engine.cancel(playback_id=pb))
        reset = engine.lipsync_timeline[-1]
        self.assertEqual(reset.kind, "reset")
        self.assertEqual(reset.openness, 0.0)
        self.assertEqual(reset.rms, 0.0)
        self.assertEqual(reset.start_ms, reset.end_ms)
        self.assertEqual(reset.start_ms, 30)
        self.assertEqual(reset.reason, "user_cancel")
        self.assertEqual(engine.current_mouth, 0.0)
        cues_before = len(engine.lipsync_timeline)
        sim.emit_chunk(pb, 0, _tone(10, amplitude=1.0))
        engine.advance(50)
        self.assertEqual(len(engine.lipsync_timeline), cues_before)
        self.assertEqual(engine.current_mouth, 0.0)

    def test_lipsync_uses_playback_clock_and_only_consumed_audio(self):
        sim, sink, engine = _harness()
        handle = engine.start_turn("t1", _segments("x"))
        sim.emit_chunk(handle.playback_id, 0, _tone(15, amplitude=0.4))
        # Nothing consumed yet: no audio cue, and no advance means no timeline.
        self.assertEqual(engine.lipsync_timeline, [])
        engine.advance(15)  # 10 ms tick + 5 ms partial tick
        cues = list(engine.lipsync_timeline)
        self.assertEqual(len(cues), 2)
        self.assertEqual((cues[0].start_ms, cues[0].end_ms), (0, 10))
        self.assertEqual((cues[1].start_ms, cues[1].end_ms), (10, 15))
        self.assertTrue(all(c.kind == "audio" and c.seq == 0 for c in cues))
        self.assertEqual(sink.pending_bytes(), 0)
        # Only 20 ms were submitted; next 5 ms is an underrun silence tick.
        engine.advance(5)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "underrun")
        self.assertEqual(engine.lipsync_timeline[-1].openness, 0.0)
        self.assertEqual(engine.lipsync_timeline[-1].start_ms, 15)
        self.assertEqual(engine.lipsync_timeline[-1].end_ms, 20)


if __name__ == "__main__":
    unittest.main()
