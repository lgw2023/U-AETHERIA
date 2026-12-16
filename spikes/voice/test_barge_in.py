import unittest

from audio_input import VadConfig, VadEvent
from barge_in import BargeInBinding, BargeInController, BargeInResult
from simulated_transport import SimulatedTransport
from streaming_asr import (
    AsrScript,
    ScriptedAsrTransport,
    VoiceInputPipeline,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
)

FMT16 = PcmFormat(sample_rate=16000)
FMT24 = PcmFormat(sample_rate=24000)
VAD_CFG = VadConfig(
    onset_frames=2,
    min_silence_ms=80,
    pre_roll_ms=40,
    max_utterance_ms=2000,
)


def _silence(ms):
    return silence_pcm(ms, sample_rate=16000)


def _tone(ms, amp=0.35):
    return tone_pcm(ms, amplitude=amp, sample_rate=16000)


def _vad_event(event_type, *, input_generation=1, utterance_id=1, reason=None):
    start = 3200
    end = 6400
    return VadEvent(
        type=event_type,
        utterance_id=utterance_id if event_type != "noise_rejected" else None,
        input_generation=input_generation,
        sample_rate=16000,
        start_sample=start,
        end_sample=end,
        start_ms=start * 1000.0 / 16000,
        end_ms=end * 1000.0 / 16000,
        reason=reason,
    )


def _make_playback(turn_id="turn-A", text="synthetic playback utterance"):
    sim = SimulatedTransport(plan_on_start=True)
    sink = DeterministicSilentSink(FMT24)
    engine = PlaybackEngine(sim, sink)
    handle = engine.start_turn(turn_id, [SegmentSpec(0, text)])
    sim.deliver_all()
    engine.advance(20)
    assert engine.active_handle == handle
    assert sink.pending_bytes() > 0
    return engine, sim, sink, handle


class BargeInDirectTests(unittest.TestCase):
    def test_default_disabled_never_interrupts_and_stale_onset_cannot_be_reused(self):
        engine, sim, sink, handle = _make_playback()
        pending_before = sink.pending_bytes()
        lipsync_before = len(engine.lipsync_timeline)
        controller = BargeInController(engine)  # explicit default disabled
        self.assertFalse(controller.enabled)
        binding = controller.arm(input_generation=1, playback_id=handle.playback_id)
        start_event = _vad_event("speech_start", input_generation=1)
        result = controller.on_vad_event(binding, start_event)
        self.assertEqual((result.action, result.reason), ("ignored", "disabled"))
        self.assertFalse(result.interrupt_returned)
        self.assertEqual(
            (result.binding_generation, result.input_generation, result.playback_id, result.utterance_id),
            (binding.binding_generation, 1, handle.playback_id, 1),
        )
        self.assertEqual(engine.active_handle, handle)
        self.assertEqual(sink.pending_bytes(), pending_before)
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(len(engine.lipsync_timeline), lipsync_before)
        self.assertTrue(controller.binding_triggered)

        # Enabling after a consumed disabled onset cannot fire on a late repeat.
        controller.set_enabled(True)
        repeat = controller.on_vad_event(binding, start_event)
        self.assertEqual((repeat.action, repeat.reason), ("ignored", "already_triggered"))
        self.assertEqual(engine.active_handle, handle)
        self.assertEqual(sink.pending_bytes(), pending_before)
        self.assertEqual(engine.turn_receipts, [])
        self.assertEqual(len(engine.lipsync_timeline), lipsync_before)

    def test_only_confirmed_speech_start_matches_and_triggers_once_with_cleanup(self):
        engine, sim, sink, handle = _make_playback()
        pending_before = sink.pending_bytes()
        self.assertGreater(engine.current_mouth, 0.0)
        controller = BargeInController(engine, enabled=True, reason="voice_onset")
        binding = controller.arm(input_generation=3, playback_id=handle.playback_id)

        # Non-onset events and wrong input generation never interrupt or consume.
        for event, expected_reason in (
            (_vad_event("noise_rejected", input_generation=3), "not_confirmed_speech_start"),
            (_vad_event("speech_end", input_generation=3), "not_confirmed_speech_start"),
            (_vad_event("speech_start", input_generation=4), "input_generation_mismatch"),
        ):
            result = controller.on_vad_event(binding, event)
            self.assertEqual((result.action, result.reason), ("ignored", expected_reason))
            self.assertEqual(engine.active_handle, handle)
            self.assertEqual(sink.pending_bytes(), pending_before)
            self.assertEqual(engine.turn_receipts, [])
            self.assertFalse(result.interrupt_returned)
        self.assertFalse(controller.binding_triggered)

        result = controller.on_vad_event(
            binding, _vad_event("speech_start", input_generation=3, utterance_id=7)
        )
        self.assertEqual((result.action, result.reason), ("interrupted", "interrupted"))
        self.assertTrue(result.interrupt_returned)
        self.assertEqual(result.utterance_id, 7)
        self.assertEqual(engine.active_handle, None)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(len(engine.turn_receipts), 1)
        receipt = engine.turn_receipts[-1]
        self.assertEqual(
            (receipt.playback_id, receipt.turn_id, receipt.state, receipt.terminal),
            (handle.playback_id, "turn-A", "interrupted", True),
        )
        self.assertEqual(receipt.reason, "voice_onset")
        terminal_segments = [
            r for r in engine.segment_receipts if r.terminal and r.playback_id == handle.playback_id
        ]
        self.assertEqual(len(terminal_segments), 1)
        self.assertEqual(terminal_segments[0].state, "interrupted")
        self.assertEqual(terminal_segments[0].reason, "voice_onset")
        self.assertEqual(sim.stops[-1], (handle.playback_id, "voice_onset"))
        reset = engine.lipsync_timeline[-1]
        self.assertEqual(
            (reset.playback_id, reset.kind, reset.openness, reset.rms, reset.reason),
            (handle.playback_id, "reset", 0.0, 0.0, "voice_onset"),
        )
        self.assertEqual(reset.start_ms, reset.end_ms)
        self.assertTrue(controller.binding_triggered)

        # Repeated/late confirmed onset with the same binding cannot interrupt twice.
        receipts_before = len(engine.turn_receipts)
        reset_count_before = sum(1 for cue in engine.lipsync_timeline if cue.kind == "reset")
        repeated = controller.on_vad_event(binding, _vad_event("speech_start", input_generation=3))
        self.assertEqual((repeated.action, repeated.reason), ("ignored", "already_triggered"))
        late_end = controller.on_vad_event(binding, _vad_event("speech_end", input_generation=3))
        self.assertEqual((late_end.action, late_end.reason), ("ignored", "not_confirmed_speech_start"))
        self.assertEqual(len(engine.turn_receipts), receipts_before)
        self.assertEqual(
            sum(1 for cue in engine.lipsync_timeline if cue.kind == "reset"),
            reset_count_before,
        )
        self.assertEqual(sink.pending_bytes(), 0)

    def test_stale_binding_replaced_playback_and_reused_turn_id_are_safe(self):
        engine, sim, sink, first = _make_playback(turn_id="reused-turn")
        controller = BargeInController(engine, enabled=True)
        old_binding = controller.arm(
            input_generation=1, playback_id=first.playback_id
        )
        # Replace playback while reusing the exact same business turn_id.
        second = engine.start_turn("reused-turn", [SegmentSpec(0, "second playback")])
        sim.deliver_all()
        engine.advance(10)
        self.assertEqual(engine.active_handle, second)
        self.assertNotEqual(first.playback_id, second.playback_id)
        self.assertGreater(sink.pending_bytes(), 0)
        pending_second = sink.pending_bytes()

        # Armed for the old playback generation: interrupt(old playback_id) is a
        # no-op even though the new playback reused the same turn_id.
        old_result = controller.on_vad_event(
            old_binding, _vad_event("speech_start", input_generation=1)
        )
        self.assertEqual((old_result.action, old_result.reason), ("noop", "playback_not_active"))
        self.assertFalse(old_result.interrupt_returned)
        self.assertEqual(engine.active_handle, second)
        self.assertEqual(sink.pending_bytes(), pending_second)
        self.assertEqual(len(engine.turn_receipts), 1)  # old turn only
        self.assertEqual(engine.turn_receipts[0].playback_id, first.playback_id)

        # Re-arm precisely to the new playback generation + new input generation.
        new_binding = controller.arm(
            input_generation=2, playback_id=second.playback_id
        )
        self.assertNotEqual(old_binding.binding_generation, new_binding.binding_generation)
        # Late callback using old binding token is stale even with matching input id.
        stale = controller.on_vad_event(
            old_binding, _vad_event("speech_start", input_generation=2)
        )
        self.assertEqual((stale.action, stale.reason), ("ignored", "stale_binding"))
        # Old input generation delivered with the new binding is rejected.
        mismatch = controller.on_vad_event(
            new_binding, _vad_event("speech_start", input_generation=1)
        )
        self.assertEqual((mismatch.action, mismatch.reason), ("ignored", "input_generation_mismatch"))
        # Silence/short-noise style events never interrupt.
        noise = controller.on_vad_event(
            new_binding, _vad_event("noise_rejected", input_generation=2)
        )
        self.assertEqual((noise.action, noise.reason), ("ignored", "not_confirmed_speech_start"))
        self.assertEqual(engine.active_handle, second)
        self.assertEqual(sink.pending_bytes(), pending_second)
        self.assertEqual(len(engine.turn_receipts), 1)

        # Only the current binding + matching input + speech_start interrupts.
        result = controller.on_vad_event(
            new_binding, _vad_event("speech_start", input_generation=2)
        )
        self.assertEqual((result.action, result.reason), ("interrupted", "interrupted"))
        self.assertIsNone(engine.active_handle)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(len(engine.turn_receipts), 2)
        self.assertEqual(
            [(r.playback_id, r.turn_id, r.state) for r in engine.turn_receipts],
            [
                (first.playback_id, "reused-turn", "interrupted"),
                (second.playback_id, "reused-turn", "interrupted"),
            ],
        )
        self.assertEqual(len({r.playback_id for r in engine.turn_receipts}), 2)
        self.assertTrue(all(r.terminal and r.state == "interrupted" for r in engine.turn_receipts))
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(engine.current_mouth, 0.0)

    def test_binding_lifecycle_validation_and_controller_close(self):
        class FakeEngine:
            def __init__(self):
                self.calls = []

            def interrupt(self, reason, *, playback_id=None, turn_id=None):
                self.calls.append((reason, playback_id, turn_id))
                return True

        with self.assertRaises(TypeError):
            BargeInController(object())
        with self.assertRaises(TypeError):
            BargeInController(FakeEngine(), enabled="yes")
        with self.assertRaises(ValueError):
            BargeInController(FakeEngine(), reason="bad reason!")
        fake = FakeEngine()
        controller = BargeInController(fake)
        with self.assertRaises(TypeError):
            controller.set_enabled(1)
        with self.assertRaises(ValueError):
            controller.arm(input_generation=True, playback_id=1)
        with self.assertRaises(ValueError):
            controller.arm(input_generation=1, playback_id=0)
        with self.assertRaises(ValueError):
            controller.arm(input_generation="1", playback_id=1)
        b1 = controller.arm(input_generation=1, playback_id=1)
        b2 = controller.arm(input_generation=1, playback_id=2)
        self.assertEqual((b1.binding_generation, b2.binding_generation), (1, 2))
        self.assertEqual(controller.binding, b2)
        with self.assertRaises(TypeError):
            controller.on_vad_event("binding", _vad_event("speech_start"))
        with self.assertRaises(TypeError):
            controller.on_vad_event(b2, "event")
        controller.disarm()
        self.assertEqual(
            controller.on_vad_event(b2, _vad_event("speech_start", input_generation=1)).reason,
            "stale_binding",
        )
        controller.set_enabled(True)
        b3 = controller.arm(input_generation=7, playback_id=9)
        result = controller.on_vad_event(
            b3, _vad_event("speech_start", input_generation=7, utterance_id=3)
        )
        self.assertEqual((result.action, result.reason), ("interrupted", "interrupted"))
        self.assertEqual(fake.calls, [("barge_in", 9, None)])
        controller.close()
        self.assertTrue(controller.closed)
        self.assertEqual(controller.binding, None)
        self.assertEqual(
            controller.on_vad_event(b3, _vad_event("speech_start", input_generation=7)).reason,
            "closed",
        )
        with self.assertRaises(RuntimeError):
            controller.arm(input_generation=8, playback_id=10)
        with self.assertRaises(RuntimeError):
            controller.set_enabled(False)
        controller.close()

    def test_real_vad_noise_and_short_events_do_not_interrupt_until_onset_confirmed(self):
        engine, sim, sink, handle = _make_playback(turn_id="turn-vad")
        pending_before = sink.pending_bytes()
        controller = BargeInController(engine, enabled=True)
        binding = controller.arm(input_generation=5, playback_id=handle.playback_id)
        asr_sim = ScriptedAsrTransport(
            [AsrScript(partials=("partial",), final="final text")],
            auto_emit=True,
        )
        pipeline = VoiceInputPipeline(
            FMT16,
            vad_config=VAD_CFG,
            asr_transport=asr_sim,
            turn_id="turn-vad",
            input_generation=5,
        )
        noise_events = pipeline.feed(_silence(20) + _tone(20, amp=0.8) + _silence(60))
        self.assertEqual([e.type for e in noise_events], ["noise_rejected"])
        for event in noise_events:
            result = controller.on_vad_event(binding, event)
            self.assertEqual((result.action, result.reason), ("ignored", "not_confirmed_speech_start"))
        self.assertEqual(engine.active_handle, handle)
        self.assertEqual(sink.pending_bytes(), pending_before)
        self.assertEqual(engine.turn_receipts, [])
        self.assertFalse(controller.binding_triggered)

        speech_events = pipeline.feed(_tone(40) + _silence(100))
        self.assertEqual([e.type for e in speech_events], ["speech_start", "speech_end"])
        first_result = controller.on_vad_event(binding, speech_events[0])
        self.assertEqual((first_result.action, first_result.reason), ("interrupted", "interrupted"))
        end_result = controller.on_vad_event(binding, speech_events[1])
        self.assertEqual((end_result.action, end_result.reason), ("ignored", "not_confirmed_speech_start"))
        self.assertIsNone(engine.active_handle)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(engine.turn_receipts[0].state, "interrupted")
        self.assertEqual(engine.turn_receipts[0].reason, "barge_in")
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        self.assertEqual(engine.lipsync_timeline[-1].openness, 0.0)
        results = pipeline.poll_asr()
        self.assertEqual(
            [(r.recognition_generation, r.state, r.is_final, r.text) for r in results],
            [(1, "partial", False, "partial"), (1, "completed", True, "final text")],
        )
        self.assertEqual(sim.stops[-1], (handle.playback_id, "barge_in"))
        self.assertEqual(asr_sim.audio_bytes(1), speech_events[1].utterance.pcm)

    def test_end_to_end_barge_in_recovery_and_old_binding_cannot_hurt_new_playback(self):
        engine, sim, sink, first = _make_playback(turn_id="reuse-turn")
        controller = BargeInController(engine, enabled=True)
        first_binding = controller.arm(
            input_generation=10, playback_id=first.playback_id
        )
        pipeline1 = VoiceInputPipeline(
            FMT16,
            vad_config=VAD_CFG,
            asr_transport=ScriptedAsrTransport([AsrScript(final="first final")], auto_emit=True),
            turn_id="reuse-turn",
            input_generation=10,
            on_vad_event=lambda event: controller.on_vad_event(first_binding, event),
        )
        events1 = pipeline1.feed(_tone(40) + _silence(100))
        self.assertEqual([e.type for e in events1], ["speech_start", "speech_end"])
        pipeline1.finish_input()
        self.assertIsNone(engine.active_handle)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
        self.assertEqual(engine.turn_receipts[-1].reason, "barge_in")
        self.assertEqual(pipeline1.poll_asr()[-1].text, "first final")

        # Recover with a new playback that reuses the same business turn_id.
        second = engine.start_turn("reuse-turn", [SegmentSpec(0, "second long playback")])
        sim.deliver_all()
        engine.advance(10)
        self.assertEqual(engine.active_handle, second)
        self.assertGreater(sink.pending_bytes(), 0)
        pending_second = sink.pending_bytes()
        # New input generation and binding explicitly armed to the new playback.
        second_binding = controller.arm(
            input_generation=20, playback_id=second.playback_id
        )
        # A late callback carrying the old binding cannot touch the new playback.
        late = controller.on_vad_event(
            first_binding, _vad_event("speech_start", input_generation=10)
        )
        self.assertEqual((late.action, late.reason), ("ignored", "stale_binding"))
        self.assertEqual(engine.active_handle, second)
        self.assertEqual(sink.pending_bytes(), pending_second)
        self.assertEqual(len(engine.turn_receipts), 1)

        pipeline2 = VoiceInputPipeline(
            FMT16,
            vad_config=VAD_CFG,
            asr_transport=ScriptedAsrTransport([AsrScript(final="second final")], auto_emit=True),
            turn_id="reuse-turn",
            input_generation=20,
            on_vad_event=lambda event: controller.on_vad_event(second_binding, event),
        )
        events2 = pipeline2.feed(_tone(40) + _silence(100))
        self.assertEqual([e.type for e in events2], ["speech_start", "speech_end"])
        pipeline2.finish_input()
        self.assertIsNone(engine.active_handle)
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(len(engine.turn_receipts), 2)
        self.assertEqual(
            [(r.playback_id, r.turn_id, r.state, r.terminal) for r in engine.turn_receipts],
            [
                (first.playback_id, "reuse-turn", "interrupted", True),
                (second.playback_id, "reuse-turn", "interrupted", True),
            ],
        )
        self.assertEqual(
            [cue.kind for cue in engine.lipsync_timeline if cue.kind == "reset"][-1],
            "reset",
        )
        self.assertEqual(pipeline2.poll_asr()[-1].text, "second final")
        self.assertEqual(len(pipeline1.poll_asr()), 0)
        self.assertEqual(len(pipeline2.poll_asr()), 0)


if __name__ == "__main__":
    unittest.main()
