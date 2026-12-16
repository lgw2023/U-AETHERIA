import struct
import unittest

from echo_canceller import (
    FRAME_BYTES,
    FRAME_FRAMES,
    FRAME_MS,
    SAMPLE_RATE,
    EchoProcessorError,
    DuplexEchoSuppressor,
)
from echo_eval import (
    synthetic_voice_pcm,
    pcm_to_float_samples,
    float_samples_to_pcm,
)


def _frame(frames=FRAME_FRAMES, seed=1, amp=0.25):
    return synthetic_voice_pcm(frames, sample_rate=SAMPLE_RATE, seed=seed, amp=amp)


def _ref_frames(count=1, seed=2, amp=0.2):
    return synthetic_voice_pcm(count * FRAME_FRAMES, sample_rate=SAMPLE_RATE, seed=seed, amp=amp)


class EchoProcessorContractTests(unittest.TestCase):
    def test_default_disabled_bypass_switch_and_resource_cleanup(self):
        mic = _frame(amp=0.4)
        ref = _ref_frames(1)
        p = DuplexEchoSuppressor()
        self.assertFalse(p.enabled)
        self.assertFalse(p.buffers_allocated)
        self.assertEqual((p.frame_frames, p.frame_bytes, FRAME_MS), (160, 320, 10))
        self.assertEqual(p.format.sample_rate, SAMPLE_RATE)
        r = p.process_frame(mic, ref)
        self.assertTrue(r.accepted)
        self.assertEqual(r.mode, "disabled")
        self.assertEqual(r.pcm, mic)
        self.assertEqual(r.frame_clock_frames, FRAME_FRAMES)
        d = p.diagnostics()
        self.assertEqual(d["bypass_frames"], 1)
        self.assertEqual(d["history_frames"], 0)
        self.assertEqual(d["max_buffered_frames"], 831)
        self.assertEqual(d["max_supported_echo_path_ms"], 52.0)
        self.assertFalse(d["closed"])

        p.set_enabled(True)
        self.assertTrue(p.enabled and p.buffers_allocated)
        r2 = p.process_frame(mic, ref)
        self.assertTrue(r2.accepted and r2.mode == "active")
        self.assertEqual(p.diagnostics()["history_frames"], 831)
        p.set_enabled(False)
        self.assertFalse(p.enabled)
        self.assertFalse(p.buffers_allocated)
        self.assertEqual(p.diagnostics()["history_frames"], 0)
        r3 = p.process_frame(mic, ref)
        self.assertEqual(r3.pcm, mic)
        self.assertEqual(r3.mode, "disabled")

        p.close()
        self.assertTrue(p.closed)
        self.assertFalse(p.buffers_allocated)
        p.close()  # idempotent
        for call in (
            lambda: p.process_frame(mic, ref),
            lambda: p.reset(),
            lambda: p.begin_generation(2),
            lambda: p.undo_last_update(),
            lambda: p.set_enabled(True),
        ):
            with self.assertRaises(EchoProcessorError) as ctx:
                call()
            self.assertEqual(ctx.exception.code, "closed")

        with DuplexEchoSuppressor(enabled=True) as ctxp:
            self.assertTrue(ctxp.enabled)
        self.assertTrue(ctxp.closed)
        self.assertFalse(ctxp.buffers_allocated)
        with self.assertRaises(TypeError):
            DuplexEchoSuppressor(enabled=1)  # type: ignore[arg-type]

    def test_frame_validation_missing_reference_and_bounds(self):
        mic = _frame()
        ref = _ref_frames(1)
        p = DuplexEchoSuppressor(enabled=True)
        for bad_mic in (b"", mic[:-1], mic + b"\x00\x00", 123, "abc"):
            with self.assertRaises(EchoProcessorError):
                p.process_frame(bad_mic, ref)  # type: ignore[arg-type]
        with self.assertRaises(EchoProcessorError) as ctx:
            p.process_frame(mic, ref[:-1])
        self.assertEqual(ctx.exception.code, "reference_size_mismatch")
        with self.assertRaises(EchoProcessorError) as ctx:
            p.process_frame(mic, ref, reference_present="yes")  # type: ignore[arg-type]
        self.assertEqual(ctx.exception.code, "invalid_reference_present")
        with self.assertRaises(EchoProcessorError) as ctx:
            p.process_frame(mic, ref, generation=True)  # type: ignore[arg-type]
        self.assertEqual(ctx.exception.code, "invalid_generation")

        before_clock = p.frame_clock_frames
        r = p.process_frame(mic, None)
        self.assertTrue(r.accepted)
        self.assertEqual(r.pcm, mic)
        self.assertEqual(r.mode, "missing_reference")
        self.assertEqual(r.reason, "missing_reference")
        self.assertFalse(r.reference_present)
        self.assertFalse(r.adapted or r.frozen)
        self.assertEqual(r.frame_clock_frames, before_clock + FRAME_FRAMES)
        d = p.diagnostics()
        self.assertEqual(d["missing_reference_frames"], 1)
        self.assertEqual(d["frozen_blocks"], 0)
        self.assertEqual(d["history_frames"], 831)
        # explicit reference_present=False also safely bypasses (even if bytes are ignored)
        r2 = p.process_frame(mic, b"bad", reference_present=False)
        self.assertEqual(r2.mode, "missing_reference")
        self.assertEqual(r2.pcm, mic)
        self.assertEqual(p.diagnostics()["missing_reference_frames"], 2)
        # finite zero reference is present, not missing: echo tail path stays active
        r3 = p.process_frame(mic, b"\x00\x00" * FRAME_FRAMES)
        self.assertEqual(r3.mode, "active")
        self.assertTrue(r3.reference_present)
        self.assertEqual(p.diagnostics()["missing_reference_frames"], 2)
        # bounded history never grows beyond filter length - 1
        for i in range(5):
            p.process_frame(_frame(seed=10 + i), _ref_frames(1, seed=20 + i))
        self.assertEqual(p.diagnostics()["history_frames"], 831)
        p.close()

    def test_frame_clock_reset_generation_stale_and_preserve_echo_path(self):
        mic = _frame(amp=0.3)
        ref = _ref_frames(1)
        p = DuplexEchoSuppressor(enabled=True)
        p.process_frame(mic, ref, generation=1)
        self.assertEqual(p.diagnostics()["frame_clock_frames"], 160)
        self.assertEqual(p.diagnostics()["generation_frame_clock_frames"], 160)
        self.assertEqual(p.diagnostics()["adapted_blocks"], 1)
        self.assertTrue(p.diagnostics()["undo_available"])

        # default generation change clears echo buffers/tails and detector/undo.
        self.assertTrue(p.begin_generation(2))
        d = p.diagnostics()
        self.assertEqual(d["generation"], 2)
        self.assertEqual(d["generation"], 2)
        self.assertEqual(d["generation_frame_index"], 0)
        self.assertEqual(d["generation_frame_clock_frames"], 0)
        self.assertEqual(d["frame_clock_frames"], 160)  # global monotonic
        self.assertEqual(d["history_frames"], 831)  # freshly allocated zeros
        self.assertFalse(d["undo_available"])
        self.assertFalse(p.begin_generation(2))
        with self.assertRaises(EchoProcessorError) as ctx:
            p.begin_generation(1)
        self.assertEqual(ctx.exception.code, "generation_not_monotonic")
        for bad_generation in (0, -1, True, "3"):
            with self.assertRaises(EchoProcessorError):
                p.begin_generation(bad_generation)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            p.begin_generation(3, preserve_echo_path=1)  # type: ignore[arg-type]

        # stale generation input is harmlessly rejected without clock/state change.
        stale = p.process_frame(mic, ref, generation=1)
        self.assertFalse(stale.accepted)
        self.assertEqual(stale.mode, "stale_generation")
        self.assertEqual(stale.reason, "stale_generation")
        self.assertEqual(stale.pcm, b"")
        self.assertEqual(stale.generation, 1)
        d2 = p.diagnostics()
        self.assertEqual(d2["stale_inputs_rejected"], 1)
        self.assertEqual(d2["frame_clock_frames"], 160)
        self.assertEqual(d2["adapted_blocks"], 1)
        accepted = p.process_frame(mic, ref, generation=2)
        self.assertTrue(accepted.accepted)
        self.assertEqual(accepted.generation, 2)
        self.assertEqual(p.diagnostics()["frame_clock_frames"], 320)
        self.assertEqual(p.diagnostics()["generation_frame_clock_frames"], 160)

        # preserve_echo_path keeps bounded past-rendered history/model but
        # resets generation clock/detector/undo snapshot.
        self.assertTrue(p.begin_generation(3, preserve_echo_path=True))
        d3 = p.diagnostics()
        self.assertEqual(d3["generation"], 3)
        self.assertEqual(d3["generation_frame_clock_frames"], 0)
        self.assertEqual(d3["frame_clock_frames"], 320)
        self.assertEqual(d3["history_frames"], 831)
        self.assertEqual(d3["adapted_blocks"], 2)
        self.assertFalse(d3["undo_available"])
        r3 = p.process_frame(mic, ref, generation=3)
        self.assertTrue(r3.accepted)
        self.assertEqual(
            p.diagnostics()["frame_clock_frames"], 320 + FRAME_FRAMES
        )
        self.assertFalse(p.process_frame(mic, ref, generation=2).accepted)

        # reset clears state/counters and resets clock by default; optional
        # reset_clock=False keeps the monotonic global clock.
        p.reset()
        d4 = p.diagnostics()
        self.assertEqual(d4["reset_count"], 1)
        self.assertEqual(d4["frame_clock_frames"], 0)
        self.assertEqual(d4["frame_index"], 0)
        self.assertEqual(d4["generation_frame_clock_frames"], 0)
        self.assertEqual(d4["adapted_blocks"], 0)
        self.assertEqual(d4["frozen_blocks"], 0)
        self.assertFalse(d4["undo_available"])
        self.assertEqual(d4["generation"], 3)
        p.process_frame(mic, ref, generation=3)
        p.reset(reset_clock=False)
        d5 = p.diagnostics()
        self.assertEqual(d5["reset_count"], 2)
        self.assertEqual(d5["frame_clock_frames"], 160)
        self.assertEqual(d5["generation_frame_clock_frames"], 0)
        self.assertFalse(p.diagnostics()["undo_available"])
        p.close()

    def test_undo_last_update_restores_previous_filter_snapshot(self):
        mic = _frame(amp=0.3)
        ref = _ref_frames(1)
        p = DuplexEchoSuppressor(enabled=True)
        self.assertFalse(p.undo_last_update())
        p.process_frame(mic, ref)
        d = p.diagnostics()
        self.assertTrue(d["undo_available"])
        self.assertEqual(d["adapted_blocks"], 1)
        self.assertTrue(p.undo_last_update())
        d2 = p.diagnostics()
        self.assertEqual(d2["undo_count"], 1)
        self.assertFalse(d2["undo_available"])
        self.assertFalse(p.undo_last_update())
        self.assertEqual(p.diagnostics()["undo_count"], 1)
        # After undo the next active frame adapts again and clock continues.
        r = p.process_frame(mic, ref)
        self.assertTrue(r.accepted and r.adapted)
        self.assertTrue(p.diagnostics()["undo_available"])
        p.reset()
        self.assertFalse(p.diagnostics()["undo_available"])
        self.assertFalse(p.undo_last_update())
        p.close()

    def test_processor_is_frame_causal_prefix_invariant(self):
        prefix_mic = _frame(4 * FRAME_FRAMES, seed=4, amp=0.28)
        prefix_ref = _ref_frames(4, seed=5, amp=0.22)
        future_mic_a = _frame(FRAME_FRAMES, seed=6, amp=0.28)
        future_ref_a = _ref_frames(1, seed=7, amp=0.22)
        future_mic_b = _frame(FRAME_FRAMES, seed=16, amp=0.28)
        future_ref_b = _ref_frames(1, seed=17, amp=0.22)
        p1 = DuplexEchoSuppressor(enabled=True)
        p2 = DuplexEchoSuppressor(enabled=True)
        outputs1 = []
        outputs2 = []
        for i in range(4):
            off = i * FRAME_BYTES
            r1 = p1.process_frame(
                prefix_mic[off : off + FRAME_BYTES],
                prefix_ref[off : off + FRAME_BYTES],
            )
            r2 = p2.process_frame(
                prefix_mic[off : off + FRAME_BYTES],
                prefix_ref[off : off + FRAME_BYTES],
            )
            self.assertEqual(r1.pcm, r2.pcm)
            outputs1.append(r1.pcm)
            outputs2.append(r2.pcm)
        # Different future input cannot change already produced frames.
        p1.process_frame(future_mic_a, future_ref_a)
        p2.process_frame(future_mic_b, future_ref_b)
        self.assertEqual(outputs1, outputs2)
        self.assertEqual(p1.frame_clock_frames, p2.frame_clock_frames)
        p1.close()
        p2.close()


if __name__ == "__main__":
    unittest.main()
