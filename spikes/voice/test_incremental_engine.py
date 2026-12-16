import unittest

from simulated_transport import SimulatedTransport
from synthetic import tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    EngineClosedError,
    EngineError,
    EngineReentrancyError,
    IncrementalStreamError,
    PcmFormat,
    PlaybackEngine,
    PlaybackHandle,
    PlaybackTransport,
    SegmentSpec,
    StalePlaybackError,
)

FMT = PcmFormat()
TICK_BYTES = 480


def _tone(ms=10, amplitude=0.4):
    return tone_pcm(ms, freq_hz=440, amplitude=amplitude)


def _make(*, plan_on_start=False, **kwargs):
    sim = SimulatedTransport(chunk_ms=20, plan_on_start=plan_on_start)
    sink = DeterministicSilentSink(FMT)
    engine = PlaybackEngine(sim, sink, block_ms=10, **kwargs)
    return sim, sink, engine


def _terminal_segments(engine, playback_id=None):
    return [
        r
        for r in engine.segment_receipts
        if r.terminal
        and (playback_id is None or r.playback_id == playback_id)
    ]


def _assert_unique_terminals(testcase, engine):
    keys = {}
    for receipt in engine.segment_receipts:
        if not receipt.terminal:
            continue
        key = (receipt.playback_id, receipt.seq)
        keys[key] = keys.get(key, 0) + 1
    testcase.assertTrue(all(count == 1 for count in keys.values()), keys)
    turn_ids = [r.playback_id for r in engine.turn_receipts]
    testcase.assertEqual(len(turn_ids), len(set(turn_ids)))


class IncrementalFlowTests(unittest.TestCase):
    def test_open_append_early_play_wait_and_seal(self):
        sim, sink, engine = _make(plan_on_start=False)
        handle = engine.open_turn("turn-inc")
        self.assertEqual(engine.active_handle, handle)
        self.assertEqual(handle.playback_id, 1)
        diag = engine.diagnostics()
        self.assertTrue(diag.active)
        self.assertTrue(diag.incremental)
        self.assertFalse(diag.sealed)
        self.assertEqual(diag.segment_count, 0)
        self.assertEqual(diag.wait_phase, "awaiting_input")
        self.assertEqual(sim.started_playbacks, (handle.playback_id,))

        spec0 = engine.append_segment(handle, 0, "first", "seg-a")
        self.assertEqual(spec0, SegmentSpec(0, "first", "seg-a"))
        self.assertEqual(sim.appended_segments(handle.playback_id), (spec0,))
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_first_audio")
        self.assertEqual(engine.diagnostics().segment_count, 1)

        sim.emit_chunk(handle.playback_id, 0, _tone(20))
        engine.advance(10)
        self.assertEqual(engine.segment_receipts[-1].state, "playing")
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, TICK_BYTES)
        self.assertFalse(engine.segment_receipts[-1].terminal)
        self.assertEqual(engine.turn_receipts, [])

        sim.emit_end(handle.playback_id, 0)
        engine.advance(10)
        seg_term = _terminal_segments(engine)
        self.assertEqual([(r.seq, r.segment_id, r.state) for r in seg_term], [(0, "seg-a", "completed")])
        # Segment end must not end an unsealed turn.
        self.assertEqual(engine.turn_receipts, [])
        self.assertTrue(engine.diagnostics().active)
        self.assertFalse(engine.diagnostics().sealed)
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "underrun")

        engine.advance(20)  # upstream pause: play already received audio, wait
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")

        spec1 = engine.append_segment(handle, 1, "second", segment_id="seg-b")
        self.assertEqual(spec1.seq, 1)
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_first_audio")
        sim.emit_chunk(handle.playback_id, 1, _tone(10))
        sim.emit_end(handle.playback_id, 1)
        engine.advance(10)
        seg_term = _terminal_segments(engine)
        self.assertEqual(
            [(r.seq, r.segment_id, r.state) for r in seg_term],
            [(0, "seg-a", "completed"), (1, "seg-b", "completed")],
        )
        self.assertEqual(engine.turn_receipts, [])
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(sim.input_end_calls, ())

        self.assertTrue(engine.end_input(handle))
        self.assertEqual(sim.input_end_calls, (handle.playback_id,))
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(len(engine.turn_receipts), 1)
        turn = engine.turn_receipts[0]
        self.assertEqual(turn.state, "completed")
        self.assertEqual(turn.segment_states, ("completed", "completed"))
        self.assertEqual(turn.consumed_bytes, 3 * TICK_BYTES)
        self.assertEqual(turn.position_ms, 30.0)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(sim.stops, ((handle.playback_id, "completed"),))
        self.assertEqual(engine.diagnostics().wait_phase, None)
        self.assertEqual(sim.pending_event_count, 0)
        _assert_unique_terminals(self, engine)

        with self.assertRaises(StalePlaybackError):
            engine.end_input(handle)
        with self.assertRaises(StalePlaybackError):
            engine.append_segment(handle, 2, "late")
        self.assertEqual(len(engine.turn_receipts), 1)

    def test_seal_before_playback_while_draining_and_after_catchup(self):
        with self.subTest("seal_before_playback"):
            sim, sink, engine = _make()
            handle = engine.open_turn("pre-seal")
            engine.append_segment(handle, 0, "one", "s0")
            engine.append_segment(handle, 1, "two", "s1")
            self.assertTrue(engine.end_input(handle))
            self.assertTrue(engine.diagnostics().sealed)
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_first_audio")
            sim.emit_chunk(handle.playback_id, 1, _tone(10))
            sim.emit_end(handle.playback_id, 1)
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            sim.emit_end(handle.playback_id, 0)
            engine.advance(20)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual([r.state for r in engine.turn_receipts], ["completed"])
            self.assertEqual([r.seq for r in _terminal_segments(engine)], [0, 1])
            self.assertEqual(sim.input_end_calls, (handle.playback_id,))
            _assert_unique_terminals(self, engine)

        with self.subTest("seal_while_draining_last_segment"):
            sim, sink, engine = _make()
            handle = engine.open_turn("drain-seal")
            engine.append_segment(handle, 0, "one", "s0")
            sim.emit_chunk(handle.playback_id, 0, _tone(20))
            sim.emit_end(handle.playback_id, 0)
            engine.advance(10)
            self.assertEqual(engine.diagnostics().wait_phase, "draining")
            self.assertEqual(engine.segment_receipts[-1].state, "received")
            self.assertTrue(engine.end_input(handle))
            self.assertFalse(engine.end_input(handle))  # idempotent duplicate seal
            self.assertEqual(sim.input_end_calls, (handle.playback_id,))
            self.assertTrue(engine.diagnostics().active)
            engine.advance(10)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].state, "completed")
            self.assertEqual(engine.turn_receipts[-1].consumed_frames, 480)
            self.assertEqual(sink.pending_bytes(), 0)
            self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")

        with self.subTest("seal_after_playback_caught_up"):
            sim, sink, engine = _make()
            handle = engine.open_turn("post-seal")
            engine.append_segment(handle, 0, "one", "s0")
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            sim.emit_end(handle.playback_id, 0)
            engine.advance(10)
            self.assertTrue(engine.diagnostics().active)
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
            self.assertEqual(engine.turn_receipts, [])
            self.assertTrue(engine.end_input(handle))
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(len(engine.turn_receipts), 1)
            self.assertEqual(engine.turn_receipts[0].state, "completed")
            self.assertEqual(sim.stops, ((handle.playback_id, "completed"),))
            self.assertEqual(engine.current_mouth, 0.0)
            _assert_unique_terminals(self, engine)

    def test_empty_stream_seal_fails_once_and_cleans_up(self):
        sim, sink, engine = _make()
        handle = engine.open_turn("empty")
        self.assertTrue(engine.end_input(handle))
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].state, "failed")
        self.assertEqual(engine.turn_receipts[-1].error_code, "empty_stream")
        self.assertEqual(engine.turn_receipts[-1].segment_states, ())
        self.assertEqual(_terminal_segments(engine), [])
        self.assertEqual(sim.input_end_calls, (handle.playback_id,))
        self.assertEqual(sim.stops, ((handle.playback_id, "empty_stream"),))
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(engine.lipsync_timeline[-1].openness, 0.0)
        dropped = engine.diagnostics().dropped_events
        sim.emit_chunk(handle.playback_id, 0, _tone(10))
        sim.emit_end(handle.playback_id, 0)
        sim.emit_error(handle.playback_id, "late", "late")
        engine.advance(20)
        self.assertEqual(engine.diagnostics().dropped_events, dropped + 3)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        # New incremental turn works on the same engine.
        second = engine.open_turn("empty-recovery")
        engine.append_segment(second, 0, "ok", "s0")
        sim.emit_chunk(second.playback_id, 0, _tone(10))
        sim.emit_end(second.playback_id, 0)
        engine.advance(10)
        engine.end_input(second)
        self.assertEqual(engine.turn_receipts[-1].playback_id, second.playback_id)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(len(engine.turn_receipts), 2)
        _assert_unique_terminals(self, engine)

    def test_planned_incremental_transport_plays_first_chunk_before_second_append(self):
        sim, sink, engine = _make(plan_on_start=True)
        handle = engine.open_turn("planned-inc")
        engine.append_segment(handle, 0, "first", "s0")
        self.assertGreater(sim.pending_event_count, 0)
        self.assertTrue(sim.deliver_next())
        engine.advance(10)
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, TICK_BYTES)
        self.assertFalse(any(r.terminal for r in engine.segment_receipts))
        self.assertEqual(engine.diagnostics().segment_count, 1)

        engine.append_segment(handle, 1, "second", "s1")
        sim.deliver_all()
        self.assertTrue(engine.end_input(handle))
        steps = 0
        while engine.diagnostics().active:
            engine.advance(10)
            steps += 1
            self.assertLess(steps, 1000)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(engine.turn_receipts[-1].segment_states, ("completed", "completed"))
        self.assertEqual(len(_terminal_segments(engine)), 2)
        self.assertEqual(sim.input_end_calls, (handle.playback_id,))
        _assert_unique_terminals(self, engine)


class IncrementalValidationAndIsolationTests(unittest.TestCase):
    def test_invalid_controls_are_rejected_without_mutating_active_turn(self):
        sim, sink, engine = _make()
        handle = engine.open_turn("turn-invalid")
        spec0 = engine.append_segment(handle, 0, "ok", "dup")
        before = engine.diagnostics()
        bad_appends = [
            (2, "gap", None),
            (0, "duplicate-seq", None),
            (-1, "negative", None),
            (True, "bool-seq", None),
            ("1", "str-seq", None),
            (1, "", None),
            (1, 123, None),
            (1, "empty-id", ""),
            (1, "dup-id", "dup"),
        ]
        for seq, text, segment_id in bad_appends:
            with self.subTest(seq=seq, text=text, segment_id=segment_id):
                with self.assertRaises(IncrementalStreamError):
                    engine.append_segment(handle, seq, text, segment_id)
                self.assertEqual(engine.active_handle, handle)
                self.assertEqual(engine.diagnostics().segment_count, 1)
                self.assertEqual(sim.appended_segments(handle.playback_id), (spec0,))
        with self.assertRaises(StalePlaybackError):
            engine.append_segment(PlaybackHandle(handle.playback_id, "wrong-turn"), 1, "x")
        with self.assertRaises(StalePlaybackError):
            engine.append_segment(999, 1, "x")
        with self.assertRaises(IncrementalStreamError):
            engine.append_segment("not-a-handle", 1, "x")
        self.assertEqual(engine.active_handle, handle)
        self.assertEqual(engine.diagnostics().segment_count, 1)
        self.assertEqual(engine.diagnostics().sealed, False)
        self.assertEqual(before.wait_phase, engine.diagnostics().wait_phase)

        self.assertTrue(engine.end_input(handle))
        with self.assertRaises(IncrementalStreamError):
            engine.append_segment(handle, 1, "after-seal", "s1")
        self.assertEqual(sim.appended_segments(handle.playback_id), (spec0,))
        self.assertEqual(engine.diagnostics().segment_count, 1)
        sim.emit_chunk(handle.playback_id, 0, _tone(10))
        sim.emit_end(handle.playback_id, 0)
        engine.advance(10)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual([r.segment_id for r in _terminal_segments(engine)], ["dup"])
        _assert_unique_terminals(self, engine)

    def test_old_generation_controls_are_rejected_and_do_not_touch_new_turn(self):
        sim, sink, engine = _make()
        old = engine.open_turn("reused")
        engine.append_segment(old, 0, "old", "same-id")
        sim.emit_chunk(old.playback_id, 0, _tone(20))
        engine.advance(10)
        new = engine.open_turn("reused")
        self.assertGreater(new.playback_id, old.playback_id)
        self.assertEqual(engine.active_handle, new)
        self.assertEqual(sim.stops[0], (old.playback_id, "superseded"))
        self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
        self.assertEqual(engine.turn_receipts[-1].reason, "superseded")
        self.assertEqual(engine.diagnostics().segment_count, 0)

        dropped = engine.diagnostics().dropped_events
        with self.assertRaises(StalePlaybackError):
            engine.append_segment(old, 1, "stale-append", "s1")
        with self.assertRaises(StalePlaybackError):
            engine.end_input(old)
        with self.assertRaises(StalePlaybackError):
            engine.end_input(old.playback_id)
        sim.emit_chunk(old.playback_id, 0, _tone(20))
        sim.emit_end(old.playback_id, 0)
        sim.emit_error(old.playback_id, "late", "late")
        self.assertEqual(engine.active_handle, new)
        self.assertEqual(engine.diagnostics().segment_count, 0)
        self.assertEqual(engine.diagnostics().dropped_events, dropped + 3)
        self.assertEqual(engine.turn_receipts[-1].state, "interrupted")

        # Same business turn_id and segment_id are valid in the new generation.
        spec = engine.append_segment(new, 0, "new", "same-id")
        self.assertEqual(spec.segment_id, "same-id")
        self.assertEqual(sim.appended_segments(new.playback_id), (spec,))
        sim.emit_chunk(new.playback_id, 0, _tone(10))
        sim.emit_end(new.playback_id, 0)
        engine.advance(10)
        self.assertTrue(engine.end_input(new))
        self.assertEqual(engine.turn_receipts[-1].playback_id, new.playback_id)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(sim.input_end_calls, (new.playback_id,))
        self.assertEqual(sim.active_playbacks, frozenset())
        self.assertEqual(len(engine.turn_receipts), 2)
        _assert_unique_terminals(self, engine)

    def test_backlog_limits_reject_without_harming_turn(self):
        sim, sink, engine = _make(max_incremental_segments=2, max_incremental_text_bytes=100)
        handle = engine.open_turn("cap-segments")
        engine.append_segment(handle, 0, "a", "s0")
        engine.append_segment(handle, 1, "b", "s1")
        with self.assertRaises(IncrementalStreamError) as ctx:
            engine.append_segment(handle, 2, "c", "s2")
        message = str(ctx.exception)
        self.assertIn("cumulative", message)
        self.assertIn("new turn", message)
        self.assertNotIn("wait for playback", message)
        self.assertEqual(engine.diagnostics().segment_count, 2)
        self.assertEqual(len(sim.appended_segments(handle.playback_id)), 2)
        engine.cancel(playback_id=handle.playback_id)

        sim2, sink2, engine2 = _make(max_incremental_segments=10, max_incremental_text_bytes=5)
        h2 = engine2.open_turn("cap-text")
        engine2.append_segment(h2, 0, "abc", "s0")
        with self.assertRaises(IncrementalStreamError) as ctx:
            engine2.append_segment(h2, 1, "def", "s1")
        message = str(ctx.exception)
        self.assertIn("cumulative", message)
        self.assertIn("new turn", message)
        self.assertNotIn("wait for playback", message)
        self.assertEqual(engine2.diagnostics().segment_count, 1)
        engine2.append_segment(h2, 1, "de", "s1")  # total exactly 5 bytes
        engine2.end_input(h2)
        sim2.emit_chunk(h2.playback_id, 0, _tone(10))
        sim2.emit_end(h2.playback_id, 0)
        sim2.emit_chunk(h2.playback_id, 1, _tone(10))
        sim2.emit_end(h2.playback_id, 1)
        engine2.advance(20)
        self.assertEqual(engine2.turn_receipts[-1].state, "completed")
        _assert_unique_terminals(self, engine2)

    def test_unplayed_backlog_limit_current_delivery_cleanup_and_recovery(self):
        sim, sink, engine = _make(
            max_buffered_bytes_per_segment=10_000,
            max_buffered_bytes_total=1000,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.open_turn("cap-current")
        engine.append_segment(handle, 0, "one", "s0")
        sim.emit_chunk(handle.playback_id, 0, _tone(10))  # 480 bytes
        sim.emit_chunk(handle.playback_id, 0, _tone(10))  # 960 bytes total
        diag = engine.diagnostics()
        self.assertTrue(diag.active)
        self.assertEqual(diag.unplayed_audio_bytes, 960)
        self.assertEqual(diag.engine_buffered_bytes, 0)
        self.assertEqual(diag.sink_pending_bytes, 960)
        self.assertEqual(diag.wait_phase, "playing")
        # Third 10 ms chunk would reach 1440 bytes > 1000 total cap.
        sim.emit_chunk(handle.playback_id, 0, _tone(10))
        self.assertFalse(engine.diagnostics().active)
        turn = engine.turn_receipts[-1]
        self.assertEqual((turn.state, turn.error_code), ("failed", "buffer_limit_exceeded"))
        terminals = _terminal_segments(engine)
        self.assertEqual(len(terminals), 1)
        self.assertEqual(terminals[0].state, "failed")
        self.assertEqual(terminals[0].received_bytes, 960)  # rejected chunk not counted
        self.assertEqual(terminals[0].consumed_bytes, 0)
        self.assertEqual(sink.pending_bytes(), 0)
        diag = engine.diagnostics()
        self.assertEqual(diag.unplayed_audio_bytes, 0)
        self.assertEqual(diag.sink_pending_bytes, 0)
        self.assertEqual(diag.engine_buffered_bytes, 0)
        self.assertEqual(diag.wait_phase, None)
        self.assertEqual(sim.stops[-1], (handle.playback_id, "buffer_limit_exceeded"))
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        dropped = diag.dropped_events
        sim.emit_chunk(handle.playback_id, 0, _tone(10))
        sim.emit_end(handle.playback_id, 0)
        engine.advance(10)
        self.assertEqual(engine.diagnostics().dropped_events, dropped + 2)
        self.assertEqual(len(engine.turn_receipts), 1)
        _assert_unique_terminals(self, engine)

        # Next turn starts with a fresh quota and completes normally.
        nxt = engine.open_turn("cap-current-recovery")
        engine.append_segment(nxt, 0, "two", "s0")
        sim.emit_chunk(nxt.playback_id, 0, _tone(10))
        sim.emit_end(nxt.playback_id, 0)
        engine.advance(10)
        engine.end_input(nxt)
        self.assertEqual(engine.turn_receipts[-1].playback_id, nxt.playback_id)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 0)
        self.assertEqual(len(engine.turn_receipts), 2)

    def test_unplayed_backlog_quota_released_by_consumption_not_cumulative_playback(self):
        with self.subTest("quota_released_as_sink_consumes"):
            sim, sink, engine = _make(
                max_buffered_bytes_per_segment=10_000,
                max_buffered_bytes_total=1000,
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=None,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("release")
            engine.append_segment(handle, 0, "one", "s0")
            sim.emit_chunk(handle.playback_id, 0, _tone(20))  # 960 bytes
            self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 960)
            self.assertTrue(engine.end_input(handle))
            engine.advance(10)  # consumes 480, releases 480 bytes of quota
            diag = engine.diagnostics()
            self.assertTrue(diag.active)
            self.assertEqual(diag.unplayed_audio_bytes, 480)
            self.assertEqual(diag.sink_pending_bytes, 480)
            self.assertEqual(diag.wait_phase, "playing")
            sim.emit_chunk(handle.playback_id, 0, _tone(10))  # +480 -> 960 <= 1000
            self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 960)
            self.assertTrue(engine.diagnostics().active)
            sim.emit_end(handle.playback_id, 0)
            engine.advance(20)
            self.assertFalse(engine.diagnostics().active)
            turn = engine.turn_receipts[-1]
            self.assertEqual(turn.state, "completed")
            self.assertEqual(turn.consumed_bytes, 1440)  # cumulative > old cap
            self.assertEqual(turn.position_ms, 30.0)
            self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 0)
            self.assertEqual(sink.pending_bytes(), 0)
            _assert_unique_terminals(self, engine)

        with self.subTest("long_cumulative_playback_never_counts_as_backlog"):
            sim, sink, engine = _make(
                max_buffered_bytes_per_segment=10_000,
                max_buffered_bytes_total=1000,
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=None,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("long-stream")
            engine.append_segment(handle, 0, "long", "s0")
            self.assertTrue(engine.end_input(handle))
            for _ in range(10):  # 4800 cumulative bytes > 1000 cap, 480 unplayed at a time
                sim.emit_chunk(handle.playback_id, 0, _tone(10))
                engine.advance(10)
                self.assertTrue(engine.diagnostics().active)
                self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 0)
                self.assertEqual(engine.turn_receipts, [])
            sim.emit_end(handle.playback_id, 0)  # consumed == received -> completes
            self.assertFalse(engine.diagnostics().active)
            turn = engine.turn_receipts[-1]
            self.assertEqual(turn.state, "completed")
            self.assertEqual(turn.consumed_bytes, 4800)
            self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 0)
            self.assertFalse(any(r.state == "failed" for r in engine.turn_receipts))
            _assert_unique_terminals(self, engine)

    def test_unplayed_backlog_future_to_current_not_double_counted(self):
        sim, sink, engine = _make(
            max_buffered_bytes_per_segment=10_000,
            max_buffered_bytes_total=2000,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.open_turn("transition")
        engine.append_segment(handle, 0, "one", "s0")
        engine.append_segment(handle, 1, "two", "s1")
        sim.emit_chunk(handle.playback_id, 0, _tone(10))  # 480 current -> sink
        sim.emit_chunk(handle.playback_id, 1, _tone(20))  # 960 future -> engine buffer
        diag = engine.diagnostics()
        self.assertTrue(diag.active)
        self.assertEqual(diag.unplayed_audio_bytes, 1440)
        self.assertEqual(diag.sink_pending_bytes, 480)
        self.assertEqual(diag.engine_buffered_bytes, 960)
        sim.emit_end(handle.playback_id, 0)
        engine.advance(10)  # drain seg0; activate seg1, moving buffer into sink
        self.assertTrue(engine.diagnostics().active)
        terminals = _terminal_segments(engine)
        self.assertEqual([(r.seq, r.state) for r in terminals], [(0, "completed")])
        diag = engine.diagnostics()
        self.assertEqual(diag.unplayed_audio_bytes, 960)  # moved, not added again
        self.assertEqual(diag.sink_pending_bytes, 960)
        self.assertEqual(diag.engine_buffered_bytes, 0)
        self.assertEqual(diag.wait_phase, "playing")
        # Additional 960 bytes fit exactly in total 2000 because no double count.
        sim.emit_chunk(handle.playback_id, 1, _tone(20))
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 1920)
        self.assertEqual(engine.diagnostics().sink_pending_bytes, 1920)
        sim.emit_end(handle.playback_id, 1)
        engine.end_input(handle)
        engine.advance(40)
        self.assertFalse(engine.diagnostics().active)
        turn = engine.turn_receipts[-1]
        self.assertEqual(turn.state, "completed")
        self.assertEqual(turn.consumed_bytes, 480 + 960 + 960)
        self.assertEqual(turn.position_ms, 50.0)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 0)
        _assert_unique_terminals(self, engine)

    def test_total_early_audio_buffer_limit_across_segments(self):
        sim, sink, engine = _make(
            max_buffered_bytes_per_segment=10_000,
            max_buffered_bytes_total=1000,
        )
        handle = engine.open_turn("cap-audio")
        engine.append_segment(handle, 0, "one", "s0")
        engine.append_segment(handle, 1, "two", "s1")
        sim.emit_chunk(handle.playback_id, 1, _tone(20))  # 960 bytes buffered <= 1000
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, 960)
        sim.emit_chunk(handle.playback_id, 1, _tone(20))  # would exceed total cap
        self.assertFalse(engine.diagnostics().active)
        turn = engine.turn_receipts[-1]
        self.assertEqual((turn.state, turn.error_code), ("failed", "buffer_limit_exceeded"))
        self.assertEqual(engine.diagnostics().engine_buffered_bytes, 0)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(sim.stops[-1], (handle.playback_id, "buffer_limit_exceeded"))
        _assert_unique_terminals(self, engine)


class IncrementalControlAndReentrancyTests(unittest.TestCase):
    def test_interrupt_cancel_replace_and_close_incremental(self):
        with self.subTest("interrupt_mid_playback"):
            sim, sink, engine = _make()
            handle = engine.open_turn("int")
            engine.append_segment(handle, 0, "one", "s0")
            sim.emit_chunk(handle.playback_id, 0, _tone(30))
            engine.advance(10)
            self.assertTrue(engine.interrupt("barge", playback_id=handle.playback_id))
            self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
            self.assertEqual(engine.turn_receipts[-1].reason, "barge")
            self.assertEqual(_terminal_segments(engine)[0].consumed_bytes, TICK_BYTES)
            self.assertEqual(sink.pending_bytes(), 0)
            self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
            self.assertEqual(sim.active_playbacks, frozenset())
            dropped = engine.diagnostics().dropped_events
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            sim.emit_end(handle.playback_id, 0)
            engine.advance(10)
            self.assertEqual(engine.diagnostics().dropped_events, dropped + 2)
            self.assertEqual(len(engine.turn_receipts), 1)

        with self.subTest("cancel_while_waiting_input"):
            sim, sink, engine = _make()
            handle = engine.open_turn("cancel-wait")
            engine.append_segment(handle, 0, "one", "s0")
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            sim.emit_end(handle.playback_id, 0)
            engine.advance(10)
            self.assertTrue(engine.diagnostics().active)
            self.assertTrue(engine.cancel("user_cancel", playback_id=handle.playback_id))
            self.assertEqual(engine.turn_receipts[-1].state, "cancelled")
            self.assertEqual(engine.turn_receipts[-1].segment_states, ("completed",))
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(sim.stops[-1], (handle.playback_id, "user_cancel"))
            self.assertEqual(engine.current_mouth, 0.0)

        with self.subTest("replace_incremental_with_fixed_and_vice_versa"):
            sim, sink, engine = _make()
            inc = engine.open_turn("inc")
            engine.append_segment(inc, 0, "one", "s0")
            sim.emit_chunk(inc.playback_id, 0, _tone(10))
            sim.emit_end(inc.playback_id, 0)
            engine.advance(10)
            fixed = engine.start_turn("fixed", [SegmentSpec(0, "fixed", "f0")])
            self.assertEqual(engine.turn_receipts[-1].playback_id, inc.playback_id)
            self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
            self.assertEqual(engine.turn_receipts[-1].reason, "superseded")
            self.assertEqual(engine.active_handle, fixed)
            with self.assertRaises(StalePlaybackError):
                engine.append_segment(inc, 1, "late")
            inc2 = engine.open_turn("inc2")
            self.assertEqual(engine.turn_receipts[-1].playback_id, fixed.playback_id)
            self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
            self.assertEqual(engine.turn_receipts[-1].reason, "superseded")
            self.assertEqual(engine.active_handle, inc2)
            with self.assertRaises(StalePlaybackError):
                engine.append_segment(fixed, 1, "late")
            engine.append_segment(inc2, 0, "again", "s0")
            sim.emit_chunk(inc2.playback_id, 0, _tone(10))
            sim.emit_end(inc2.playback_id, 0)
            engine.advance(10)
            engine.end_input(inc2)
            self.assertEqual(engine.turn_receipts[-1].state, "completed")
            _assert_unique_terminals(self, engine)

        with self.subTest("close_while_open_unsealed"):
            sim, sink, engine = _make()
            handle = engine.open_turn("close")
            engine.append_segment(handle, 0, "one", "s0")
            engine.close()
            self.assertTrue(engine.closed)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].state, "cancelled")
            self.assertEqual(engine.turn_receipts[-1].reason, "engine_closed")
            self.assertTrue(sim.closed)
            self.assertEqual(sim.input_end_calls, ())
            with self.assertRaises(EngineClosedError):
                engine.append_segment(handle, 1, "x")
            with self.assertRaises(EngineClosedError):
                engine.end_input(handle)
            with self.assertRaises(EngineClosedError):
                engine.open_turn("after-close")
            _assert_unique_terminals(self, engine)

    def test_transport_append_and_end_failure_fail_turn_cleanly(self):
        class FailingIncrementalTransport(SimulatedTransport):
            def __init__(self):
                super().__init__(plan_on_start=False)
                self.fail_append = False
                self.fail_end = False

            def append_segment(self, playback_id, segment):
                if self.fail_append:
                    raise RuntimeError("append backend failed")
                return super().append_segment(playback_id, segment)

            def end_input(self, playback_id):
                if self.fail_end:
                    raise RuntimeError("end backend failed")
                return super().end_input(playback_id)

        sim = FailingIncrementalTransport()
        sink = DeterministicSilentSink(FMT)
        engine = PlaybackEngine(
            sim,
            sink,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.open_turn("append-fail")
        sim.fail_append = True
        with self.assertRaises(IncrementalStreamError):
            engine.append_segment(handle, 0, "one", "s0")
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].state, "failed")
        self.assertEqual(engine.turn_receipts[-1].error_code, "transport_append_failed")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(sim.stops[-1], (handle.playback_id, "transport_append_failed"))
        self.assertEqual(len(_terminal_segments(engine)), 1)

        sim.fail_append = False
        second = engine.open_turn("end-fail")
        engine.append_segment(second, 0, "two", "s0")
        sim.fail_end = True
        with self.assertRaises(IncrementalStreamError):
            engine.end_input(second)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].state, "failed")
        self.assertEqual(engine.turn_receipts[-1].error_code, "transport_end_input_failed")
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(sim.stops[-1], (second.playback_id, "transport_end_input_failed"))
        _assert_unique_terminals(self, engine)

    def test_incremental_reentrancy_and_unsupported_transport(self):
        class FixedOnlyTransport(PlaybackTransport):
            def __init__(self):
                self.stops = []
                self.closed = False

            def start(self, request, emit, *, credential=None):
                self.request = request

            def stop(self, playback_id, reason):
                self.stops.append((playback_id, reason))

            def close(self):
                self.closed = True

        transport = FixedOnlyTransport()
        engine = PlaybackEngine(transport, DeterministicSilentSink(FMT))
        fixed = engine.start_turn("fixed", [SegmentSpec(0, "x", "s0")])
        with self.assertRaises(IncrementalStreamError):
            engine.open_turn("unsupported")
        self.assertEqual(engine.active_handle, fixed)
        engine.cancel(playback_id=fixed.playback_id)
        self.assertEqual(len(engine.turn_receipts), 1)

        attempts = []

        def on_segment(receipt):
            if receipt.state == "playing":
                for label, fn in (
                    ("append", lambda: engine2.append_segment(handle, 1, "second", "s1")),
                    ("seal", lambda: engine2.end_input(handle)),
                ):
                    try:
                        fn()
                        attempts.append((label, "ok"))
                    except Exception as exc:
                        attempts.append((label, exc))

        sim = SimulatedTransport(plan_on_start=False)
        sink = DeterministicSilentSink(FMT)
        engine2 = PlaybackEngine(sim, sink, on_segment_receipt=on_segment)
        handle = engine2.open_turn("reentrant")
        engine2.append_segment(handle, 0, "first", "s0")
        sim.emit_chunk(handle.playback_id, 0, _tone(20))
        engine2.advance(10)
        self.assertEqual([label for label, _ in attempts], ["append", "seal"])
        self.assertTrue(all(isinstance(exc, EngineReentrancyError) for _, exc in attempts), attempts)
        self.assertEqual(engine2.diagnostics().segment_count, 1)
        self.assertFalse(engine2.diagnostics().sealed)
        self.assertEqual(engine2.active_handle, handle)
        self.assertEqual(engine2.diagnostics().callback_errors, 0)
        # External controls still work after callbacks return.
        engine2.append_segment(handle, 1, "second", "s1")
        sim.emit_end(handle.playback_id, 0)
        engine2.advance(10)
        sim.emit_chunk(handle.playback_id, 1, _tone(10))
        sim.emit_end(handle.playback_id, 1)
        engine2.advance(10)
        engine2.end_input(handle)
        self.assertEqual(engine2.turn_receipts[-1].state, "completed")


class IncrementalTimeoutTests(unittest.TestCase):
    def test_single_byte_chunk_stalls_with_consistent_diagnostics_and_cleans_up(self):
        sim, sink, engine = _make(
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=30,
        )
        handle = engine.open_turn("single-byte")
        engine.append_segment(handle, 0, "one", "s0")
        sim.emit_chunk(handle.playback_id, 0, b"\x01")  # only half a PCM16 frame
        diag = engine.diagnostics()
        self.assertTrue(diag.active)
        self.assertEqual(diag.wait_phase, "awaiting_continuation")
        self.assertEqual(diag.unplayed_audio_bytes, 1)
        self.assertEqual(diag.sink_pending_bytes, 1)
        self.assertEqual(diag.engine_buffered_bytes, 0)
        engine.advance(20)
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_continuation")
        engine.advance(10)
        self.assertFalse(engine.diagnostics().active)
        turn = engine.turn_receipts[-1]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "stall_timeout")
        terminals = _terminal_segments(engine)
        self.assertEqual(len(terminals), 1)
        self.assertEqual(
            (terminals[0].state, terminals[0].received_bytes, terminals[0].consumed_bytes),
            ("failed", 1, 0),
        )
        self.assertEqual(sink.pending_bytes(), 0)
        diag = engine.diagnostics()
        self.assertEqual(diag.unplayed_audio_bytes, 0)
        self.assertEqual(diag.sink_pending_bytes, 0)
        self.assertEqual(diag.wait_phase, None)
        self.assertEqual(sim.stops[-1], (handle.playback_id, "stall_timeout"))
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        dropped = diag.dropped_events
        sim.emit_chunk(handle.playback_id, 0, b"\x00")
        sim.emit_end(handle.playback_id, 0)
        engine.advance(10)
        self.assertEqual(engine.diagnostics().dropped_events, dropped + 2)
        self.assertEqual(len(engine.turn_receipts), 1)
        _assert_unique_terminals(self, engine)

        # New generation works after partial-frame stall cleanup.
        nxt = engine.open_turn("single-byte-recovery")
        engine.append_segment(nxt, 0, "two", "s0")
        sim.emit_chunk(nxt.playback_id, 0, _tone(10))
        sim.emit_end(nxt.playback_id, 0)
        engine.advance(10)
        engine.end_input(nxt)
        self.assertEqual(engine.turn_receipts[-1].playback_id, nxt.playback_id)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")

    def test_whole_frame_consumed_with_trailing_half_frame_stalls(self):
        sim, sink, engine = _make(
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=30,
        )
        handle = engine.open_turn("trailing-half")
        engine.append_segment(handle, 0, "one", "s0")
        sim.emit_chunk(handle.playback_id, 0, b"\x01\x00\x02")  # 1 frame + 1 tail byte
        diag = engine.diagnostics()
        self.assertTrue(diag.active)
        self.assertEqual(diag.unplayed_audio_bytes, 3)
        self.assertEqual(diag.wait_phase, "playing")
        engine.advance(10)  # consumes the complete 2-byte frame, leaves 1 byte
        diag = engine.diagnostics()
        self.assertTrue(diag.active)
        self.assertEqual(diag.unplayed_audio_bytes, 1)
        self.assertEqual(diag.sink_pending_bytes, 1)
        self.assertEqual(diag.wait_phase, "awaiting_continuation")
        self.assertEqual(engine.segment_receipts[-1].consumed_bytes, 2)
        engine.advance(20)
        self.assertTrue(engine.diagnostics().active)
        engine.advance(10)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].error_code, "stall_timeout")
        terminal = _terminal_segments(engine)[0]
        self.assertEqual(
            (terminal.state, terminal.received_bytes, terminal.consumed_bytes),
            ("failed", 3, 2),
        )
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        _assert_unique_terminals(self, engine)

    def test_split_half_frame_resumed_within_timeout_continues_normally(self):
        sim, sink, engine = _make(
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=50,
        )
        handle = engine.open_turn("split-resume")
        engine.append_segment(handle, 0, "one", "s0")
        pcm = _tone(10)
        self.assertEqual(len(pcm), 480)
        sim.emit_chunk(handle.playback_id, 0, pcm[:1])
        engine.advance(20)  # 20 ms partial-frame wait, below 50 ms timeout
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_continuation")
        self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 1)
        sim.emit_chunk(handle.playback_id, 0, pcm[1:])
        self.assertEqual(engine.diagnostics().wait_phase, "playing")
        sim.emit_end(handle.playback_id, 0)
        self.assertEqual(engine.diagnostics().wait_phase, "draining")
        engine.advance(10)
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
        self.assertFalse(any(r.state == "failed" for r in engine.turn_receipts))
        self.assertTrue(engine.end_input(handle))
        turn = engine.turn_receipts[-1]
        self.assertEqual(turn.state, "completed")
        self.assertEqual(turn.consumed_bytes, len(pcm))
        self.assertEqual(sink.pending_bytes(), 0)
        _assert_unique_terminals(self, engine)

    def test_half_frame_end_reports_odd_pcm_byte_count(self):
        for length in (1, 3):
            with self.subTest(length=length):
                sim, sink, engine = _make(
                    input_idle_timeout_ms=None,
                    first_audio_timeout_ms=None,
                    stall_timeout_ms=None,
                )
                handle = engine.open_turn(f"odd-{length}")
                engine.append_segment(handle, 0, "one", "s0")
                sim.emit_chunk(handle.playback_id, 0, b"\x01" * length)
                sim.emit_end(handle.playback_id, 0)
                self.assertFalse(engine.diagnostics().active)
                turn = engine.turn_receipts[-1]
                self.assertEqual(turn.state, "failed")
                self.assertEqual(turn.error_code, "odd_pcm_byte_count")
                terminal = _terminal_segments(engine)[0]
                self.assertEqual(terminal.state, "failed")
                self.assertEqual(terminal.reason, "odd_pcm_byte_count")
                self.assertEqual(terminal.received_bytes, length)
                self.assertEqual(sink.pending_bytes(), 0)
                self.assertEqual(engine.diagnostics().unplayed_audio_bytes, 0)
                self.assertEqual(sim.stops[-1], (handle.playback_id, "odd_pcm_byte_count"))
                _assert_unique_terminals(self, engine)

    def test_input_idle_timeout_open_no_input_and_recovery(self):
        sim, sink, engine = _make(
            input_idle_timeout_ms=50,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.open_turn("idle")
        engine.advance(40)
        self.assertTrue(engine.diagnostics().active)
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
        engine.advance(10)
        self.assertFalse(engine.diagnostics().active)
        turn = engine.turn_receipts[-1]
        self.assertEqual(turn.state, "failed")
        self.assertEqual(turn.error_code, "input_idle_timeout")
        self.assertEqual(turn.reason, "input_idle_timeout")
        self.assertEqual(turn.segment_states, ())
        self.assertEqual(_terminal_segments(engine), [])
        self.assertEqual(sim.stops, ((handle.playback_id, "input_idle_timeout"),))
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(engine.lipsync_timeline[-1].start_ms, 50)
        dropped = engine.diagnostics().dropped_events
        sim.emit_chunk(handle.playback_id, 0, _tone(10))
        sim.emit_end(handle.playback_id, 0)
        sim.emit_error(handle.playback_id, "late", "late")
        engine.advance(20)
        self.assertEqual(engine.diagnostics().dropped_events, dropped + 3)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)

        # New generation gets a fresh timeout budget and works.
        second = engine.open_turn("idle-2")
        engine.append_segment(second, 0, "ok", "s0")
        engine.advance(40)
        self.assertTrue(engine.diagnostics().active)
        sim.emit_chunk(second.playback_id, 0, _tone(10))
        sim.emit_end(second.playback_id, 0)
        engine.advance(10)
        engine.end_input(second)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(len(engine.turn_receipts), 2)
        _assert_unique_terminals(self, engine)

    def test_input_idle_timeout_after_segments_drained_unsealed(self):
        sim, sink, engine = _make(
            input_idle_timeout_ms=50,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.open_turn("idle-after")
        engine.append_segment(handle, 0, "one", "s0")
        sim.emit_chunk(handle.playback_id, 0, _tone(10))
        sim.emit_end(handle.playback_id, 0)
        engine.advance(10)
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
        engine.advance(40)
        self.assertTrue(engine.diagnostics().active)
        engine.advance(10)
        self.assertFalse(engine.diagnostics().active)
        self.assertEqual(engine.turn_receipts[-1].state, "failed")
        self.assertEqual(engine.turn_receipts[-1].error_code, "input_idle_timeout")
        self.assertEqual(engine.turn_receipts[-1].segment_states, ("completed",))
        terminals = _terminal_segments(engine)
        self.assertEqual([(r.state, r.playback_complete) for r in terminals], [("completed", True)])
        self.assertEqual(sim.stops[-1], (handle.playback_id, "input_idle_timeout"))
        self.assertEqual(sink.pending_bytes(), 0)
        _assert_unique_terminals(self, engine)

    def test_first_audio_timeout_before_after_seal_and_progress_reset(self):
        with self.subTest("unsealed_no_audio"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=30,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("first")
            engine.append_segment(handle, 0, "one", "s0")
            engine.advance(20)
            self.assertTrue(engine.diagnostics().active)
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_first_audio")
            engine.advance(10)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].error_code, "first_audio_timeout")
            self.assertEqual(
                [(r.state, r.reason) for r in _terminal_segments(engine)],
                [("failed", "first_audio_timeout")],
            )
            self.assertEqual(sim.stops, ((handle.playback_id, "first_audio_timeout"),))
            self.assertEqual(sink.pending_bytes(), 0)
            dropped = engine.diagnostics().dropped_events
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            sim.emit_end(handle.playback_id, 0)
            engine.advance(10)
            self.assertEqual(engine.diagnostics().dropped_events, dropped + 2)
            self.assertEqual(len(engine.turn_receipts), 1)
            _assert_unique_terminals(self, engine)

        with self.subTest("sealed_no_audio"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=30,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("first-sealed")
            engine.append_segment(handle, 0, "one", "s0")
            self.assertTrue(engine.end_input(handle))
            engine.advance(30)
            self.assertEqual(engine.turn_receipts[-1].state, "failed")
            self.assertEqual(engine.turn_receipts[-1].error_code, "first_audio_timeout")
            self.assertEqual(sim.input_end_calls, (handle.playback_id,))
            self.assertEqual(sink.pending_bytes(), 0)

        with self.subTest("audio_progress_resets_first_audio_wait"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=30,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("first-reset")
            engine.append_segment(handle, 0, "one", "s0")
            engine.advance(20)
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            engine.advance(10)
            self.assertTrue(engine.diagnostics().active)
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_continuation")
            sim.emit_end(handle.playback_id, 0)
            # Audio already consumed; end triggers segment completion, seal finalizes.
            self.assertTrue(engine.end_input(handle))
            self.assertEqual(engine.turn_receipts[-1].state, "completed")
            self.assertFalse(any(r.state == "failed" for r in engine.turn_receipts))
            _assert_unique_terminals(self, engine)

    def test_stall_timeout_drain_continuous_synthesis_and_next_segment(self):
        with self.subTest("buffered_drain_does_not_timeout_then_stalls"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=None,
                stall_timeout_ms=30,
            )
            handle = engine.open_turn("stall")
            engine.append_segment(handle, 0, "one", "s0")
            pcm = _tone(100)
            sim.emit_chunk(handle.playback_id, 0, pcm)
            for _ in range(10):
                engine.advance(10)
                self.assertTrue(engine.diagnostics().active)
                self.assertEqual(engine.turn_receipts, [])
            self.assertEqual(engine.segment_receipts[-1].consumed_bytes, len(pcm))
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_continuation")
            engine.advance(20)
            self.assertTrue(engine.diagnostics().active)
            engine.advance(10)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].state, "failed")
            self.assertEqual(engine.turn_receipts[-1].error_code, "stall_timeout")
            segmented = _terminal_segments(engine)
            self.assertEqual(len(segmented), 1)
            self.assertEqual(segmented[0].received_bytes, len(pcm))
            self.assertEqual(segmented[0].consumed_bytes, len(pcm))
            self.assertEqual(segmented[0].state, "failed")
            self.assertEqual(sim.stops[-1], (handle.playback_id, "stall_timeout"))
            self.assertEqual(sink.pending_bytes(), 0)
            dropped = engine.diagnostics().dropped_events
            sim.emit_end(handle.playback_id, 0)
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            engine.advance(10)
            self.assertEqual(engine.diagnostics().dropped_events, dropped + 2)
            self.assertEqual(len(engine.turn_receipts), 1)
            _assert_unique_terminals(self, engine)

        with self.subTest("continuous_synthesis_longer_than_timeout"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=30,
                stall_timeout_ms=30,
            )
            handle = engine.open_turn("continuous")
            engine.append_segment(handle, 0, "one", "s0")
            engine.end_input(handle)
            for _ in range(10):
                sim.emit_chunk(handle.playback_id, 0, _tone(10))
                engine.advance(10)
                self.assertTrue(engine.diagnostics().active)
                self.assertEqual(engine.turn_receipts, [])
            sim.emit_end(handle.playback_id, 0)  # all consumed -> completes on end
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].state, "completed")
            self.assertEqual(engine.turn_receipts[-1].consumed_frames, 2400)
            self.assertFalse(any(r.state == "failed" for r in engine.turn_receipts))
            _assert_unique_terminals(self, engine)

        with self.subTest("next_segment_first_audio_not_charged_during_drain"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=30,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("next-drain")
            engine.append_segment(handle, 0, "one", "s0")
            sim.emit_chunk(handle.playback_id, 0, _tone(100))
            sim.emit_end(handle.playback_id, 0)
            engine.append_segment(handle, 1, "two", "s1")
            engine.advance(100)  # drains 100 ms despite 30 ms first-audio timeout
            self.assertTrue(engine.diagnostics().active)
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_first_audio")
            engine.advance(20)
            self.assertTrue(engine.diagnostics().active)
            engine.advance(10)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].error_code, "first_audio_timeout")
            terminals = _terminal_segments(engine)
            self.assertEqual(
                [(r.seq, r.state) for r in terminals],
                [(0, "completed"), (1, "failed")],
            )
            self.assertEqual(sink.pending_bytes(), 0)
            _assert_unique_terminals(self, engine)

    def test_fixed_start_turn_uses_first_audio_and_stall_timeouts(self):
        with self.subTest("fixed_first_audio_timeout"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=30,
                stall_timeout_ms=None,
            )
            handle = engine.start_turn("fixed-timeout", [SegmentSpec(0, "x", "s0")])
            engine.advance(30)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].state, "failed")
            self.assertEqual(engine.turn_receipts[-1].error_code, "first_audio_timeout")
            self.assertEqual(sim.stops[-1], (handle.playback_id, "first_audio_timeout"))
            self.assertEqual([r.state for r in _terminal_segments(engine)], ["failed"])

        with self.subTest("fixed_stall_timeout_after_drain"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=None,
                stall_timeout_ms=30,
            )
            handle = engine.start_turn("fixed-stall", [SegmentSpec(0, "x", "s0")])
            pcm = _tone(50)
            sim.emit_chunk(handle.playback_id, 0, pcm)
            engine.advance(50)  # drain 50ms buffered audio, no false stall
            self.assertTrue(engine.diagnostics().active)
            engine.advance(30)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.turn_receipts[-1].error_code, "stall_timeout")
            self.assertEqual(sink.pending_bytes(), 0)

    def test_timeout_phase_diagnostics_partial_tick_and_disabled(self):
        with self.subTest("phase_transitions"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=None,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("phases")
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
            engine.append_segment(handle, 0, "one", "s0")
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_first_audio")
            sim.emit_chunk(handle.playback_id, 0, _tone(20))
            self.assertEqual(engine.diagnostics().wait_phase, "playing")
            engine.advance(10)
            self.assertEqual(engine.diagnostics().wait_phase, "playing")
            sim.emit_end(handle.playback_id, 0)
            self.assertEqual(engine.diagnostics().wait_phase, "draining")
            self.assertTrue(engine.end_input(handle))
            engine.advance(10)
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.diagnostics().wait_phase, None)

        with self.subTest("partial_tick_timeout_granularity"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=25,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("partial")
            engine.append_segment(handle, 0, "one", "s0")
            engine.advance(25)  # ticks 10 + 10 + 5
            self.assertFalse(engine.diagnostics().active)
            self.assertEqual(engine.now_ms, 25)
            self.assertEqual(engine.turn_receipts[-1].error_code, "first_audio_timeout")

        with self.subTest("disabled_timeouts_wait_indefinitely"):
            sim, sink, engine = _make(
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=None,
                stall_timeout_ms=None,
            )
            handle = engine.open_turn("disabled")
            engine.advance(1000)
            self.assertTrue(engine.diagnostics().active)
            self.assertEqual(engine.diagnostics().wait_phase, "awaiting_input")
            engine.append_segment(handle, 0, "one", "s0")
            engine.advance(1000)
            self.assertTrue(engine.diagnostics().active)
            sim.emit_chunk(handle.playback_id, 0, _tone(10))
            sim.emit_end(handle.playback_id, 0)
            engine.advance(10)
            engine.end_input(handle)
            self.assertEqual(engine.turn_receipts[-1].state, "completed")

        with self.subTest("config_validation"):
            sim = SimulatedTransport(plan_on_start=False)
            sink = DeterministicSilentSink(FMT)
            for kwargs in (
                {"input_idle_timeout_ms": 0},
                {"input_idle_timeout_ms": -1},
                {"first_audio_timeout_ms": 0},
                {"stall_timeout_ms": True},
                {"max_incremental_segments": 0},
                {"max_incremental_text_bytes": 0},
                {"max_buffered_bytes_total": 0},
            ):
                with self.assertRaises(ValueError):
                    PlaybackEngine(sim, sink, **kwargs)


if __name__ == "__main__":
    unittest.main()
