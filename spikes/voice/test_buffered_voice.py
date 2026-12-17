import json
import math
import struct
import subprocess
import sys
import unittest
from pathlib import Path

from buffered_voice import (
    V11_BUFFER_DIAGNOSTICS_SCHEMA,
    V11_SAMPLE_POSITION_SCALE,
    BufferedVoiceSession,
)
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport
from voice_session import VoiceSessionError


def _samples_to_pcm(samples) -> bytes:
    return b"".join(struct.pack("<h", int(v)) for v in samples)


def _make_source(samples: int, *, freq: float = 440.0, amp: int = 9000) -> bytes:
    return _samples_to_pcm(
        [
            int(
                amp * math.sin(2.0 * math.pi * freq * i / 16000.0)
                + (i % 37) * 3
            )
            for i in range(samples)
        ]
    )


def _make_buffered(
    *,
    input_clock_ppm: int = 0,
    startup_fill_samples: int | None = 320,
    max_queue_samples: int = 3200,
    echo_enabled: bool = False,
    frame_observer=None,
    scripts=None,
    auto_emit: bool = True,
    audio_factory=None,
    **kwargs,
):
    if scripts is None:
        scripts = [AsrScript(final="SYNTHETIC_V11_TEST")]
    if audio_factory is None:
        audio_factory = lambda segment, out_fmt: synthetic_voice_pcm(
            480, sample_rate=24000, seed=1, amp=0.2
        )
    tts = SimulatedTransport(
        chunk_ms=20, audio_factory=audio_factory, plan_on_start=True
    )
    asr = ScriptedAsrTransport(list(scripts), auto_emit=auto_emit)
    session_kwargs = {
        "asr_transport": asr,
        "tts_transport": tts,
        "echo_enabled": echo_enabled,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "input_generation": 1,
        "input_turn_id": "v11-input-turn",
        "session_id": "v11-test-session",
        "scope_id": "v11-test-scope",
        "character_id": "synthetic-character",
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "max_input_chunk_bytes": 320,
    }
    session_kwargs.update(kwargs)
    session = BufferedVoiceSession(
        input_clock_ppm=input_clock_ppm,
        startup_fill_samples=startup_fill_samples,
        max_queue_samples=max_queue_samples,
        frame_observer=frame_observer,
        **session_kwargs,
    )
    return session, asr, tts


class BufferedVoiceTests(unittest.TestCase):
    def test_constructor_validation_defaults_mode_exclusion_and_gating(self) -> None:
        base_asr = ScriptedAsrTransport([], auto_emit=True)
        base_tts = SimulatedTransport(chunk_ms=20)
        base = {"asr_transport": base_asr, "tts_transport": base_tts}
        for bad_ppm in (True, 1.5, "200", 10001, -10001):
            with self.assertRaises(ValueError):
                BufferedVoiceSession(**base, input_clock_ppm=bad_ppm)
        for bad_limit in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                BufferedVoiceSession(**base, max_queue_samples=bad_limit)
        with self.assertRaises(ValueError):
            BufferedVoiceSession(
                **base, max_queue_samples=100, startup_fill_samples=101
            )
        with self.assertRaises(ValueError):
            BufferedVoiceSession(**base, startup_fill_samples=-1)
        with self.assertRaises(TypeError):
            BufferedVoiceSession(**base, frame_observer="not-callable")
        with self.assertRaises(ValueError):
            BufferedVoiceSession(**base, max_input_chunk_bytes=319)
        with self.assertRaises(ValueError):
            BufferedVoiceSession(**base, sink=object())

        # Default startup fill tracks min(320, max_queue_samples).
        limited_default, _, _ = _make_buffered(
            max_queue_samples=160, startup_fill_samples=None
        )
        try:
            self.assertEqual(
                limited_default.buffer_diagnostics()["startup_fill_samples"],
                160,
            )
        finally:
            limited_default.close()

        session, _, _ = _make_buffered(
            voice_enabled=False, lip_capable=False
        )
        try:
            before = session.buffer_diagnostics()
            for action in (
                lambda: session.push_input(b"\x00\x00" * 160),
                lambda: session.advance_output(10),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    action()
                self.assertEqual(ctx.exception.code, "voice_disabled")
            after = session.buffer_diagnostics()
            self.assertEqual(
                after["input_accounting"]["accepted_bytes_total"],
                before["input_accounting"]["accepted_bytes_total"],
            )
            self.assertEqual(
                after["output_clock"]["requested_ms_total"], 0
            )
            self.assertFalse(session.voice_enabled)
            self.assertFalse(session.lip_capable)
        finally:
            session.close()

        # Direct V10 drivers/manual reference are mutually exclusive.
        s2, _, _ = _make_buffered()
        try:
            for action in (
                lambda: s2.step(b"\x00\x00" * 160),
                lambda: s2.advance(10),
                lambda: s2.poll(),
                lambda: s2.feed_input_pcm(b"\x00\x00" * 160),
                lambda: s2.push_reference_pcm(b"\x00\x00" * 160),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    action()
                self.assertEqual(ctx.exception.code, "buffer_mode_active")
            self.assertEqual(
                s2.buffer_diagnostics()["input_accounting"][
                    "accepted_samples_total"
                ],
                0,
            )
            self.assertEqual(
                s2.buffer_diagnostics()["output_clock"]["advance_ticks_total"],
                0,
            )
            with self.assertRaises(VoiceSessionError) as ctx:
                s2.drain(10)
            self.assertEqual(ctx.exception.code, "duplex_drain_input_open")
        finally:
            s2.close()
        s2.close()
        with self.assertRaises(VoiceSessionError) as ctx:
            s2.push_input(b"\x00\x00" * 160)
        self.assertEqual(ctx.exception.code, "closed")

    def test_no_skew_chunking_equivalence_actual_pcm_and_conservation(self) -> None:
        source = _make_source(700)
        bytes_with_odd = source + b"\xAB"
        clock_calls = [3, 7, 5, 15]  # total 30 ms -> 3 ticks
        chunkings = [
            [len(bytes_with_odd)],
            [1, 3, 7, 31, 101, 257],
            [1] * 1401,
        ]
        results = []
        for sizes in chunkings:
            frames = []

            def observer(frame, meta, _frames=frames):
                _frames.append((frame, dict(meta)))

            session, asr, tts = _make_buffered(
                frame_observer=observer,
                max_queue_samples=1200,
                startup_fill_samples=320,
            )
            try:
                index = 0
                chunk_index = 0
                while index < len(bytes_with_odd):
                    size = sizes[chunk_index % len(sizes)]
                    chunk = bytes_with_odd[index : index + size]
                    if chunk_index % 3 == 0:
                        chunk = memoryview(chunk)
                    accepted = session.push_input(chunk)
                    self.assertIsInstance(accepted, int)
                    index += size
                    chunk_index += 1
                before_events = len(session.events)
                events = []
                for ms in clock_calls:
                    events.extend(session.advance_output(ms))
                self.assertEqual(len(frames), 3)
                self.assertEqual(events, [])
                # No skew/no interpolation: frames are exact sequential source PCM.
                for tick in range(3):
                    self.assertEqual(
                        frames[tick][0],
                        source[tick * 320 : (tick + 1) * 320],
                    )
                    self.assertEqual(frames[tick][1]["kind"], "resampled")
                    self.assertEqual(
                        frames[tick][1]["mapped_samples"], 160
                    )
                diag = session.buffer_diagnostics()
                acct = diag["input_accounting"]
                self.assertEqual(acct["accepted_bytes_total"], 1401)
                self.assertEqual(acct["accepted_samples_total"], 700)
                self.assertEqual(acct["pending_odd_bytes"], 1)
                self.assertEqual(acct["buffered_samples"], 220)
                self.assertEqual(acct["retired_samples_total"], 480)
                self.assertEqual(acct["queue_peak_samples"], 700)
                self.assertTrue(acct["sample_conservation_ok"])
                self.assertTrue(acct["byte_conservation_ok"])
                self.assertTrue(acct["output_sample_partition_ok"])
                self.assertTrue(acct["clock_accounting_ok"])
                resampler = diag["resampler"]
                self.assertTrue(resampler["position_identity_ok"])
                self.assertEqual(resampler["correction_scaled"], 0)
                self.assertEqual(diag["frames"]["underrun_samples_total"], 0)
                self.assertEqual(
                    diag["frames"]["interpolated_output_samples_total"], 0
                )
                self.assertEqual(
                    diag["frames"]["exact_source_output_samples_total"], 480
                )
                self.assertEqual(
                    diag["output_clock"]["requested_ms_total"], 30
                )
                self.assertEqual(
                    diag["output_clock"]["rendered_ms_total"], 30
                )
                # Finish drops the odd byte and flushes tail 220 samples:
                # 160 full + 60 with 100 zero-padded tail.
                finish_events = session.finish_input()
                self.assertIsInstance(finish_events, list)
                self.assertEqual(len(frames), 5)
                self.assertEqual(frames[3][0], source[3 * 320 : 4 * 320])
                self.assertEqual(frames[3][1]["kind"], "tail_flush")
                self.assertEqual(frames[4][1]["kind"], "tail_pad")
                self.assertEqual(frames[4][1]["tail_pad_samples"], 100)
                self.assertEqual(
                    frames[4][0],
                    source[4 * 320 : 700 * 2] + b"\x00\x00" * 100,
                )
                post = session.buffer_diagnostics()
                post_acct = post["input_accounting"]
                self.assertEqual(post_acct["pending_odd_bytes"], 0)
                self.assertEqual(
                    post_acct["dropped_incomplete_bytes_total"], 1
                )
                self.assertEqual(post_acct["buffered_samples"], 0)
                self.assertEqual(post_acct["retired_samples_total"], 700)
                self.assertTrue(post_acct["sample_conservation_ok"])
                self.assertTrue(post_acct["byte_conservation_ok"])
                self.assertTrue(post_acct["output_sample_partition_ok"])
                self.assertTrue(post_acct["clock_accounting_ok"])
                self.assertEqual(
                    post["frames"]["tail_pad_samples_total"], 100
                )
                self.assertEqual(post["frames"]["tail_flush_frames_total"], 2)
                self.assertEqual(post["frames"]["mapped_output_samples_total"], 700)
                results.append(
                    (
                        [f[0] for f in frames],
                        [
                            {
                                k: v
                                for k, v in f[1].items()
                                if k != "frame_index"
                            }
                            for f in frames
                        ],
                        post_acct,
                        post["frames"],
                        post["output_clock"],
                    )
                )
                self.assertEqual(
                    len([e for e in session.events if e.type == "error"]), 0
                )
            finally:
                session.close()
            session.close()
        self.assertEqual(results[0], results[1])
        self.assertEqual(results[0], results[2])

    def test_startup_watermark_underrun_and_integer_output_clock_remainder(self) -> None:
        source = _make_source(480)
        frames = []
        session, _, _ = _make_buffered(
            frame_observer=lambda frame, meta: frames.append((frame, dict(meta))),
            max_queue_samples=1000,
            startup_fill_samples=320,
        )
        try:
            session.push_input(source[: 100 * 2])
            # 7ms then 6ms: total 13ms -> one 10ms tick is startup-waited,
            # 3ms integer remainder preserved; no render/no V10 clock change.
            self.assertEqual(session.advance_output(7), [])
            self.assertEqual(session.advance_output(6), [])
            diag = session.buffer_diagnostics()
            self.assertFalse(diag["started"])
            self.assertEqual(diag["output_clock"]["advance_ticks_total"], 0)
            self.assertEqual(diag["output_clock"]["startup_wait_ticks_total"], 1)
            self.assertEqual(diag["output_clock"]["startup_wait_ms_total"], 10)
            self.assertEqual(diag["output_clock"]["remainder_ms"], 3)
            self.assertEqual(diag["output_clock"]["requested_ms_total"], 13)
            self.assertTrue(diag["input_accounting"]["clock_accounting_ok"])
            self.assertEqual(frames, [])
            self.assertEqual(session.now_ms, 0)

            # Push remaining 220 samples (total 320) then 7ms: 3+7=10 -> start.
            session.push_input(source[200:640])
            session.advance_output(7)
            self.assertEqual(len(frames), 1)
            self.assertEqual(frames[0][0], source[:320])
            self.assertEqual(frames[0][1]["kind"], "resampled")
            diag = session.buffer_diagnostics()
            self.assertTrue(diag["started"])
            self.assertEqual(diag["output_clock"]["remainder_ms"], 0)
            self.assertEqual(diag["input_accounting"]["buffered_samples"], 160)
            self.assertEqual(session.now_ms, 10)

            # 30ms without input: one more real frame then two underrun zero
            # frames; source position freezes on underrun (no fake correction).
            session.advance_output(30)
            self.assertEqual(len(frames), 4)
            self.assertEqual(frames[1][0], source[320:640])
            self.assertEqual(frames[1][1]["kind"], "resampled")
            self.assertEqual(frames[2][0], b"\x00\x00" * 160)
            self.assertEqual(frames[2][1]["kind"], "underrun")
            self.assertEqual(frames[3][0], b"\x00\x00" * 160)
            self.assertEqual(frames[3][1]["kind"], "underrun")
            diag = session.buffer_diagnostics()
            self.assertEqual(diag["frames"]["underrun_frames_total"], 2)
            self.assertEqual(diag["frames"]["underrun_samples_total"], 320)
            self.assertEqual(diag["frames"]["mapped_output_samples_total"], 320)
            self.assertEqual(
                diag["resampler"]["source_position_scaled"],
                320 * V11_SAMPLE_POSITION_SCALE,
            )
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            self.assertEqual(diag["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(diag["input_accounting"]["retired_samples_total"], 320)
            self.assertTrue(diag["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["output_sample_partition_ok"])

            # New input after underrun resumes from the frozen position with
            # actual samples in order (no lost samples, no phantom skip).
            session.push_input(source[640:960])
            session.advance_output(10)
            self.assertEqual(len(frames), 5)
            self.assertEqual(frames[4][0], source[640:960])
            self.assertEqual(frames[4][1]["kind"], "resampled")
            diag = session.buffer_diagnostics()
            self.assertEqual(diag["frames"]["underrun_frames_total"], 2)
            self.assertEqual(diag["frames"]["mapped_output_samples_total"], 480)
            self.assertEqual(diag["frames"]["output_samples_total"], 800)
            self.assertTrue(diag["input_accounting"]["output_sample_partition_ok"])
            # finish discards nothing (remainder 0), drops no odd byte.
            session.finish_input()
            post = session.buffer_diagnostics()
            self.assertTrue(post["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(post["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(post["input_accounting"]["output_sample_partition_ok"])
            self.assertTrue(post["input_accounting"]["clock_accounting_ok"])
        finally:
            session.close()

    def test_positive_negative_skew_correction_vs_uncorrected_and_actual_pcm(self) -> None:
        total_source_samples = 170000
        source = synthetic_voice_pcm(
            total_source_samples, sample_rate=16000, seed=11, amp=0.2
        )
        source_values = list(
            struct.unpack("<%dh" % total_source_samples, source)
        )
        startup = 170
        max_queue = 200
        jitter = (0, 2, -1, 1, -2)
        chunk_sizes = (1, 5, 17, 63, 101)

        def run_stream(
            config_ppm: int, actual_ppm: int, ticks: int = 1000
        ):
            frames = []
            session, _, _ = _make_buffered(
                input_clock_ppm=config_ppm,
                startup_fill_samples=startup,
                max_queue_samples=max_queue,
                frame_observer=lambda frame, meta: frames.append(
                    (frame, dict(meta))
                ),
            )
            delivered_after = 0
            overflow_tick = None
            underrun_tick = None
            queue_levels = []

            def push_contiguous(offset_samples: int, count: int) -> None:
                start_byte = offset_samples * 2
                data = source[start_byte : start_byte + count * 2]
                index = 0
                chunk_index = 0
                while index < len(data):
                    n = chunk_sizes[chunk_index % len(chunk_sizes)]
                    session.push_input(data[index : index + n])
                    index += n
                    chunk_index += 1

            try:
                push_contiguous(0, startup)
                for tick in range(1, ticks + 1):
                    session.advance_output(10)
                    if session.buffer_diagnostics()["frames"][
                        "underrun_frames_total"
                    ] and underrun_tick is None:
                        underrun_tick = tick
                        if config_ppm == 0:
                            break
                    target = (
                        tick
                        * 160
                        * (V11_SAMPLE_POSITION_SCALE + actual_ppm)
                    ) // V11_SAMPLE_POSITION_SCALE
                    want = target + jitter[tick % len(jitter)]
                    delta = want - delivered_after
                    if delta > 0:
                        try:
                            push_contiguous(
                                startup + delivered_after, delta
                            )
                        except VoiceSessionError as exc:
                            if getattr(exc, "code", None) == "input_queue_overflow":
                                overflow_tick = tick
                                break
                            raise
                        delivered_after += delta
                    queue_levels.append(
                        session.buffer_diagnostics()["input_accounting"][
                            "buffered_samples"
                        ]
                    )
                return session, frames, queue_levels, overflow_tick, underrun_tick
            except Exception:
                session.close()
                raise

        # +200 ppm corrected: integer position advances exactly 1.0002/sample,
        # actual PCM matches reference interpolation, buffer stays bounded.
        corrected_pos, frames_pos, levels_pos, ov_pos, ur_pos = run_stream(
            200, 200
        )
        try:
            self.assertIsNone(ov_pos)
            self.assertIsNone(ur_pos)
            self.assertEqual(len(frames_pos), 1000)
            self.assertGreaterEqual(min(levels_pos), 161)
            self.assertLessEqual(max(levels_pos), max_queue)
            diag = corrected_pos.buffer_diagnostics()
            self.assertEqual(diag["output_clock"]["advance_ticks_total"], 1000)
            self.assertEqual(diag["frames"]["underrun_frames_total"], 0)
            self.assertEqual(diag["frames"]["mapped_output_samples_total"], 160000)
            self.assertEqual(
                diag["resampler"]["source_position_scaled"],
                160000 * (V11_SAMPLE_POSITION_SCALE + 200),
            )
            self.assertEqual(
                diag["resampler"]["correction_scaled"],
                160000 * 200,
            )
            self.assertEqual(
                diag["resampler"]["correction_direction"],
                "faster_input_consume_more",
            )
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            self.assertGreater(
                diag["frames"]["interpolated_output_samples_total"], 0
            )
            self.assertEqual(
                diag["frames"]["interpolated_output_samples_total"]
                + diag["frames"]["exact_source_output_samples_total"],
                160000,
            )
            self.assertTrue(diag["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["clock_accounting_ok"])
            self.assertFalse(corrected_pos.duplex_failed)

            # Verify actual PCM interpolation/order for representative and all
            # frames against an independent reference calculation.
            step = V11_SAMPLE_POSITION_SCALE + 200
            half = V11_SAMPLE_POSITION_SCALE // 2

            def expected_sample(n: int) -> int:
                pos = n * step
                idx = pos // V11_SAMPLE_POSITION_SCALE
                frac = pos - idx * V11_SAMPLE_POSITION_SCALE
                s0 = source_values[idx]
                if frac == 0:
                    return s0
                s1 = source_values[idx + 1]
                delta = s1 - s0
                if delta >= 0:
                    return s0 + (delta * frac + half) // V11_SAMPLE_POSITION_SCALE
                return s0 - ((-delta) * frac + half) // V11_SAMPLE_POSITION_SCALE

            for tick in (0, 1, 17, 500, 999):
                frame = frames_pos[tick][0]
                values = struct.unpack("<160h", frame)
                base = tick * 160
                expected = tuple(
                    expected_sample(base + i) for i in range(160)
                )
                self.assertEqual(values, expected)
                self.assertEqual(frames_pos[tick][1]["kind"], "resampled")
            # Tail flush after finish preserves remaining actual samples and
            # accounts final zero padding separately.
            corrected_pos.finish_input()
            post = corrected_pos.buffer_diagnostics()
            self.assertEqual(post["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(post["input_accounting"]["buffered_samples"], 0)
            self.assertTrue(post["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(post["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(post["input_accounting"]["output_sample_partition_ok"])
            self.assertTrue(post["input_accounting"]["clock_accounting_ok"])
            self.assertGreaterEqual(post["frames"]["tail_flush_frames_total"], 1)
        finally:
            corrected_pos.close()

        # -200 ppm corrected: consumes less input per output sample, actual
        # PCM is smooth warp in correct direction, no underrun/overflow.
        corrected_neg, frames_neg, levels_neg, ov_neg, ur_neg = run_stream(
            -200, -200
        )
        try:
            self.assertIsNone(ov_neg)
            self.assertIsNone(ur_neg)
            self.assertEqual(len(frames_neg), 1000)
            self.assertGreaterEqual(min(levels_neg), 160)
            self.assertLessEqual(max(levels_neg), max_queue)
            dn = corrected_neg.buffer_diagnostics()
            self.assertEqual(dn["frames"]["underrun_frames_total"], 0)
            self.assertEqual(dn["frames"]["mapped_output_samples_total"], 160000)
            self.assertEqual(
                dn["resampler"]["source_position_scaled"],
                160000 * (V11_SAMPLE_POSITION_SCALE - 200),
            )
            self.assertEqual(
                dn["resampler"]["correction_scaled"], -160000 * 200
            )
            self.assertEqual(
                dn["resampler"]["correction_direction"],
                "slower_input_consume_less",
            )
            self.assertTrue(dn["resampler"]["position_identity_ok"])
            self.assertGreater(
                dn["frames"]["interpolated_output_samples_total"], 0
            )
            self.assertTrue(dn["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(dn["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(dn["input_accounting"]["clock_accounting_ok"])
            corrected_neg.finish_input()
            post_n = corrected_neg.buffer_diagnostics()
            self.assertTrue(post_n["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(post_n["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(post_n["input_accounting"]["output_sample_partition_ok"])
        finally:
            corrected_neg.close()

        # Uncorrected baseline configured 0 while stream is +200 ppm: buffer
        # grows and is rejected at the bound before silent overwrite/drop.
        baseline_pos, _, levels_bp, ov_bp, _ = run_stream(0, 200)
        try:
            self.assertIsNotNone(ov_bp)
            self.assertLess(ov_bp, 1000)
            dbp = baseline_pos.buffer_diagnostics()
            self.assertGreaterEqual(
                dbp["input_accounting"]["overflow_rejections"], 1
            )
            self.assertGreater(
                dbp["input_accounting"]["queue_peak_samples"],
                startup + 20,
            )
            self.assertTrue(
                dbp["input_accounting"]["sample_conservation_ok"]
            )
            self.assertTrue(dbp["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(dbp["input_accounting"]["clock_accounting_ok"])
            self.assertTrue(dbp["resampler"]["position_identity_ok"])
            self.assertGreater(ov_bp, 0)
        finally:
            baseline_pos.close()

        # Uncorrected baseline configured 0 while stream is -200 ppm: buffer
        # drains and underruns (zero frame accounted separately, no drift fix).
        baseline_neg, frames_bn, levels_bn, _, ur_bn = run_stream(0, -200)
        try:
            self.assertIsNotNone(ur_bn)
            self.assertLess(ur_bn, 1000)
            dbn = baseline_neg.buffer_diagnostics()
            self.assertGreaterEqual(dbn["frames"]["underrun_frames_total"], 1)
            self.assertGreaterEqual(
                dbn["frames"]["underrun_samples_total"], 160
            )
            self.assertEqual(dbn["resampler"]["correction_scaled"], 0)
            underrun_frames = [
                frame
                for frame, meta in frames_bn
                if meta["kind"] == "underrun"
            ]
            self.assertTrue(underrun_frames)
            self.assertTrue(
                all(
                    f == b"\x00\x00" * 160 for f in underrun_frames
                )
            )
            self.assertLess(min(levels_bn), max(levels_bn))
            self.assertTrue(dbn["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(dbn["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(dbn["input_accounting"]["output_sample_partition_ok"])
            self.assertTrue(dbn["input_accounting"]["clock_accounting_ok"])
        finally:
            baseline_neg.close()

    def test_overlimit_atomic_reject_and_large_clock_rejection(self) -> None:
        session, _, _ = _make_buffered(
            max_queue_samples=160,
            startup_fill_samples=160,
            echo_enabled=False,
        )
        try:
            self.assertEqual(session.push_input(b"\x11"), 0)  # pending odd 1
            self.assertEqual(session.push_input(b"\x22\x33\x44"), 2)
            before = session.buffer_diagnostics()
            self.assertEqual(before["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(before["input_accounting"]["buffered_samples"], 2)
            # 319 bytes -> 159 whole samples: 2+159 > minimum bound 160.
            big = b"\x01\x02\x03" * 106 + b"\x04"
            with self.assertRaises(VoiceSessionError) as ctx:
                session.push_input(big)
            self.assertEqual(ctx.exception.code, "input_queue_overflow")
            after = session.buffer_diagnostics()
            self.assertEqual(after["input_accounting"]["overflow_rejections"], 1)
            self.assertEqual(
                after["input_accounting"]["accepted_bytes_total"],
                before["input_accounting"]["accepted_bytes_total"],
            )
            self.assertEqual(
                after["input_accounting"]["accepted_samples_total"],
                before["input_accounting"]["accepted_samples_total"],
            )
            self.assertEqual(
                after["input_accounting"]["buffered_samples"],
                before["input_accounting"]["buffered_samples"],
            )
            self.assertEqual(
                after["input_accounting"]["pending_odd_bytes"],
                before["input_accounting"]["pending_odd_bytes"],
            )
            self.assertEqual(
                after["input_accounting"]["queue_peak_samples"],
                before["input_accounting"]["queue_peak_samples"],
            )
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "input_queue_overflow"
                    for e in session.events
                )
            )
            # Limit still accepts a valid chunk up to bound atomically.
            self.assertEqual(session.push_input(b"\x55" * 316), 158)
            self.assertEqual(
                session.buffer_diagnostics()["input_accounting"][
                    "buffered_samples"
                ],
                160,
            )
            with self.assertRaises(VoiceSessionError) as ctx:
                session.push_input(b"\x66\x77")
            self.assertEqual(ctx.exception.code, "input_queue_overflow")
            self.assertEqual(
                session.buffer_diagnostics()["input_accounting"][
                    "overflow_rejections"
                ],
                2,
            )
            # Invalid/large output clock requests do not mutate state.
            for bad in (-1, True, 1.5):
                with self.assertRaises(ValueError):
                    session.advance_output(bad)  # type: ignore[arg-type]
            before_clock = session.buffer_diagnostics()
            with self.assertRaises(VoiceSessionError) as ctx:
                session.advance_output(60010)
            self.assertEqual(ctx.exception.code, "clock_advance_limit")
            after_clock = session.buffer_diagnostics()
            self.assertEqual(
                before_clock["output_clock"], after_clock["output_clock"]
            )
            self.assertEqual(
                before_clock["input_accounting"], after_clock["input_accounting"]
            )
            self.assertEqual(session.advance_output(0), [])
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "clock_advance_limit"
                    for e in session.events
                )
            )
        finally:
            session.close()

    def test_tail_odd_bytes_finish_drain_and_mode_exclusion(self) -> None:
        source = _make_source(750)
        frames = []
        session, _, tts = _make_buffered(
            frame_observer=lambda frame, meta: frames.append((frame, dict(meta))),
            max_queue_samples=1200,
            startup_fill_samples=320,
            audio_factory=lambda segment, out_fmt: synthetic_voice_pcm(
                20 * 240, sample_rate=24000, seed=2, amp=0.3, env_hz=(2.1, 4.1)
            ),
            scripts=[AsrScript(final="SYNTHETIC_V11_TAIL")],
        )
        try:
            payload = source + b"\xEE"
            # Push in varied odd chunks so pending byte crosses callbacks.
            sizes = [1, 3, 17, 63, 129]
            index = 0
            k = 0
            while index < len(payload):
                n = sizes[k % len(sizes)]
                session.push_input(payload[index : index + n])
                index += n
                k += 1
            # Start active playback through delegated V10 text API.
            handle = session.start_text_turn(
                "v11-tail-turn", arm_barge_in=False
            )
            self.assertEqual(handle.playback_id, 1)
            session.append_text_segment("SYNTHETIC_V11_TAIL", "tail-1")
            tts.deliver_all()
            session.end_text_input()
            # Direct V10 drivers remain excluded.
            for action in (
                lambda: session.step(b"\x00\x00" * 160),
                lambda: session.advance(10),
                lambda: session.poll(),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    action()
                self.assertEqual(ctx.exception.code, "buffer_mode_active")
            # 3 output ticks consume 480 samples; 270 + odd byte remain.
            session.advance_output(30)
            self.assertEqual(len(frames), 3)
            self.assertIsNotNone(session.active_playback_handle)
            self.assertGreater(session.current_mouth, 0.0)
            finished = session.finish_input()
            self.assertIsInstance(finished, list)
            self.assertEqual(len(frames), 5)
            self.assertEqual(frames[3][1]["kind"], "tail_flush")
            self.assertEqual(frames[3][0], source[3 * 320 : 4 * 320])
            self.assertEqual(frames[4][1]["kind"], "tail_pad")
            self.assertEqual(frames[4][1]["tail_pad_samples"], 50)
            self.assertEqual(
                frames[4][0],
                source[4 * 320 : 750 * 2] + b"\x00\x00" * 50,
            )
            diag = session.buffer_diagnostics()
            self.assertTrue(diag["input_finished"])
            self.assertEqual(diag["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                diag["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertEqual(diag["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(diag["frames"]["tail_pad_samples_total"], 50)
            self.assertEqual(diag["frames"]["tail_flush_frames_total"], 2)
            self.assertTrue(diag["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["output_sample_partition_ok"])
            self.assertEqual(session.finish_input(), [])
            # After finish input, advance_output/push_input/step are closed;
            # V10 drain is available for remaining output and ASR timers.
            with self.assertRaises(VoiceSessionError) as ctx:
                session.advance_output(10)
            self.assertEqual(ctx.exception.code, "input_finished")
            with self.assertRaises(VoiceSessionError) as ctx:
                session.push_input(b"\x01\x02")
            self.assertEqual(ctx.exception.code, "input_finished")
            with self.assertRaises(VoiceSessionError) as ctx:
                session.step(b"\x00\x00" * 160)
            self.assertEqual(ctx.exception.code, "buffer_mode_active")
            before_drain = session.duplex_diagnostics()
            drained = session.drain(200)
            self.assertIsInstance(drained, list)
            self.assertTrue(
                any(
                    e.type == "turn_receipt"
                    and e.state == "completed"
                    and e.turn_id == "v11-tail-turn"
                    for e in drained
                )
            )
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            after_drain = session.duplex_diagnostics()
            self.assertEqual(
                after_drain["reference_16k_frames_total"],
                before_drain["reference_16k_frames_total"],
            )
            self.assertEqual(
                after_drain["echo"]["processed_frames"],
                before_drain["echo"]["processed_frames"],
            )
            post = session.buffer_diagnostics()
            self.assertEqual(post["output_clock"]["drain_calls"], 1)
            self.assertEqual(post["output_clock"]["drain_ms_total"], 200)
            self.assertEqual(post["frames"]["rendered_total"], 5)
            self.assertTrue(post["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(post["input_accounting"]["clock_accounting_ok"])
        finally:
            session.close()
        session.close()
        self.assertTrue(session.closed)
        self.assertEqual(session.diagnostics()["close_errors"], 0)

    def test_cancel_begin_turn_residual_bytes_revoke_close_and_fault_cleanup(self) -> None:
        source = _make_source(600)
        # cancel_input isolates old generation bytes and resets resampler phase.
        frames = []
        session, _, _ = _make_buffered(
            frame_observer=lambda frame, meta: frames.append((frame, dict(meta))),
            max_queue_samples=600,
            startup_fill_samples=160,
        )
        try:
            session.push_input(source[:320])
            session.advance_output(10)
            self.assertEqual(frames[0][0], source[:320])
            self.assertEqual(
                session.buffer_diagnostics()["resampler"][
                    "source_position_scaled"
                ],
                160 * V11_SAMPLE_POSITION_SCALE,
            )
            # Old generation: 2 whole samples + odd trailing byte.
            old_bytes = struct.pack("<hh", 0x1111, 0x2222) + b"\xAA"
            session.push_input(old_bytes)
            before = session.buffer_diagnostics()
            self.assertEqual(before["input_accounting"]["buffered_samples"], 2)
            self.assertEqual(before["input_accounting"]["pending_odd_bytes"], 1)
            session.cancel_input("v11-old-gen")
            after = session.buffer_diagnostics()
            self.assertEqual(after["input_stream_generation"], 2)
            self.assertEqual(after["generation_resets"], 1)
            self.assertEqual(after["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(after["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                after["input_accounting"]["dropped_queued_samples_total"], 2
            )
            self.assertEqual(
                after["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertEqual(
                after["resampler"]["source_position_scaled"], 0
            )
            self.assertTrue(after["resampler"]["position_identity_ok"])
            self.assertTrue(after["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(after["input_accounting"]["byte_conservation_ok"])
            # New generation starts with byte 0x34 then 0x12; must decode
            # 0x1234 (never pair old 0xAA with 0x34).
            new_payload = struct.pack("<h", 0x1234) + source[2:320]
            self.assertEqual(
                session.push_input(new_payload[:1]), 0
            )
            self.assertEqual(
                session.push_input(new_payload[1:]), 160
            )
            session.advance_output(10)
            self.assertEqual(len(frames), 2)
            self.assertEqual(frames[1][0], new_payload)
            self.assertEqual(
                struct.unpack("<h", frames[1][0][:2])[0], 0x1234
            )
            diag = session.buffer_diagnostics()
            self.assertEqual(
                diag["frames"]["mapped_output_samples_generation"], 160
            )
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            self.assertTrue(diag["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["byte_conservation_ok"])
        finally:
            session.close()

        # begin_input_turn discards old residual bytes and starts clean turn.
        frames_b = []
        session_b, _, _ = _make_buffered(
            frame_observer=lambda frame, meta: frames_b.append((frame, dict(meta))),
            max_queue_samples=600,
            startup_fill_samples=160,
        )
        try:
            session_b.push_input(source[:320])
            session_b.advance_output(10)
            session_b.push_input(
                struct.pack("<hh", 0x3333, 0x4444) + b"\xBB"
            )
            session_b.begin_input_turn("v11-new-input-turn")
            db = session_b.buffer_diagnostics()
            self.assertEqual(db["input_stream_generation"], 2)
            self.assertEqual(db["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(db["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                db["input_accounting"]["dropped_queued_samples_total"], 2
            )
            self.assertEqual(
                db["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            new_payload_b = struct.pack("<h", 0x5678) + source[2:320]
            session_b.push_input(new_payload_b[:1])
            session_b.push_input(new_payload_b[1:])
            session_b.advance_output(10)
            self.assertEqual(frames_b[1][0], new_payload_b)
            self.assertEqual(
                struct.unpack("<h", frames_b[1][0][:2])[0], 0x5678
            )
            self.assertTrue(
                session_b.buffer_diagnostics()["input_accounting"][
                    "sample_conservation_ok"
                ]
            )
        finally:
            session_b.close()

        # revoke/close clear pending/queued bytes, count them, reject work.
        session_c, _, _ = _make_buffered(
            max_queue_samples=600, startup_fill_samples=160
        )
        try:
            session_c.push_input(source[:320])
            session_c.advance_output(10)
            session_c.push_input(b"\x01\x02\x03\x04\x05")
            session_c.revoke("v11-revoke")
            dc = session_c.buffer_diagnostics()
            self.assertTrue(session_c.revoked)
            self.assertEqual(dc["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(dc["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                dc["input_accounting"]["dropped_queued_samples_total"], 2
            )
            self.assertEqual(
                dc["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertTrue(dc["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(dc["input_accounting"]["byte_conservation_ok"])
            for action in (
                lambda: session_c.push_input(b"\x00\x00" * 160),
                lambda: session_c.advance_output(10),
                lambda: session_c.finish_input(),
                lambda: session_c.drain(10),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    action()
                self.assertEqual(ctx.exception.code, "revoked")
        finally:
            session_c.close()
        session_c.close()

        session_d, _, _ = _make_buffered(
            max_queue_samples=600, startup_fill_samples=160
        )
        try:
            session_d.push_input(b"\x01\x02\x03")
        finally:
            session_d.close()
        dd = session_d.buffer_diagnostics()
        self.assertTrue(session_d.closed)
        self.assertEqual(dd["input_accounting"]["buffered_samples"], 0)
        self.assertEqual(dd["input_accounting"]["pending_odd_bytes"], 0)
        self.assertEqual(
            dd["input_accounting"]["dropped_queued_samples_total"], 1
        )
        self.assertEqual(
            dd["input_accounting"]["dropped_incomplete_bytes_total"], 1
        )
        self.assertTrue(dd["input_accounting"]["sample_conservation_ok"])
        self.assertTrue(dd["input_accounting"]["byte_conservation_ok"])
        session_d.close()
        self.assertTrue(session_d.closed)

    def test_fault_cleanup_frame_observer_errors_and_callback_reentrancy(self) -> None:
        source = _make_source(400)
        remote = synthetic_voice_pcm(
            20 * 240, sample_rate=24000, seed=21, amp=0.3, env_hz=(2.1, 4.1)
        )
        # Frame observer errors are isolated/counted; processing continues.
        calls = []

        def bad_observer(frame, meta):
            calls.append(meta["kind"])
            raise RuntimeError("observer failure")

        observer_session, _, _ = _make_buffered(
            frame_observer=bad_observer,
            startup_fill_samples=160,
            max_queue_samples=600,
        )
        try:
            observer_session.push_input(source[:320])
            observer_session.advance_output(10)
            diag = observer_session.buffer_diagnostics()
            self.assertEqual(calls, ["resampled"])
            self.assertEqual(diag["failure"]["frame_observer_errors"], 1)
            self.assertEqual(diag["frames"]["mapped_output_samples_total"], 160)
            self.assertFalse(observer_session.closed)
        finally:
            observer_session.close()

        # Fatal V10 failure during advance_output cleans up active playback,
        # lip and buffered bytes, and rejects later work with stable code.
        fatal_session, _, tts = _make_buffered(
            echo_enabled=True,
            startup_fill_samples=160,
            max_queue_samples=600,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            fatal_session.start_text_turn("v11-fatal-turn", arm_barge_in=False)
            fatal_session.append_text_segment("SYNTHETIC_V11_FATAL", "fatal-1")
            tts.deliver_all()
            fatal_session.end_text_input()
            fatal_session.push_input(source[:320])
            fatal_session.advance_output(10)
            self.assertIsNotNone(fatal_session.active_playback_handle)
            self.assertGreater(fatal_session.current_mouth, 0.0)
            # Queue two more samples + odd byte to test fatal cleanup accounting.
            fatal_session.push_input(struct.pack("<hh", 1, 2) + b"\x99")

            def broken_echo(*args, **kwargs):
                raise RuntimeError("synthetic V11 echo failure")

            fatal_session._session.echo_processor.process_frame = broken_echo  # type: ignore[method-assign]
            fatal_session.push_input(source[320:640])
            with self.assertRaises(VoiceSessionError) as ctx:
                fatal_session.advance_output(10)
            self.assertEqual(ctx.exception.code, "duplex_echo_failed")
            self.assertTrue(fatal_session.closed)
            diag = fatal_session.buffer_diagnostics()
            self.assertEqual(
                diag["failure"]["failure_code"], "duplex_echo_failed"
            )
            self.assertIsNone(fatal_session.active_playback_handle)
            self.assertEqual(fatal_session.current_mouth, 0.0)
            self.assertEqual(diag["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(diag["input_accounting"]["pending_odd_bytes"], 0)
            self.assertTrue(diag["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["clock_accounting_ok"])
            for action in (
                lambda: fatal_session.push_input(source[:320]),
                lambda: fatal_session.advance_output(10),
                lambda: fatal_session.finish_input(),
                lambda: fatal_session.drain(10),
            ):
                with self.assertRaises(VoiceSessionError) as again:
                    action()
                self.assertEqual(again.exception.code, "duplex_echo_failed")
            self.assertEqual(fatal_session.diagnostics()["close_errors"], 0)
        finally:
            fatal_session.close()
        fatal_session.close()
        self.assertIn(
            "duplex_echo_failed",
            json.dumps(
                {
                    k: v
                    for k, v in fatal_session.buffer_diagnostics()["failure"].items()
                    if k != "failure_reason"
                },
                ensure_ascii=False,
            ),
        )

        # Callback reentrancy: event callback tries every V11 mutator and is
        # rejected without nested mutation or closing the session.
        attempts = []
        done = {"v": False}
        holder = {}

        def on_event(event):
            if done["v"]:
                return
            done["v"] = True
            for name, action in (
                ("push", lambda: holder["s"].push_input(b"\x00\x00" * 160)),
                ("advance", lambda: holder["s"].advance_output(10)),
                ("finish", lambda: holder["s"].finish_input()),
                ("drain", lambda: holder["s"].drain(10)),
                ("cancel", lambda: holder["s"].cancel_input("x")),
                ("close", lambda: holder["s"].close()),
            ):
                try:
                    action()
                except VoiceSessionError as exc:
                    attempts.append((name, exc.code))
            raise RuntimeError("synthetic callback reentrancy")

        cb_session, _, cb_tts = _make_buffered(
            on_event=on_event,
            startup_fill_samples=160,
            max_queue_samples=800,
            audio_factory=lambda segment, out_fmt: remote,
        )
        holder["s"] = cb_session
        try:
            cb_session.start_text_turn("v11-cb-turn")
            cb_session.append_text_segment("SYNTHETIC_V11_CB", "cb-1")
            cb_tts.deliver_all()
            cb_session.end_text_input()
            cb_session.push_input(source[:640])
            events = cb_session.advance_output(10)
            self.assertEqual(
                attempts,
                [
                    ("push", "callback_reentrant"),
                    ("advance", "callback_reentrant"),
                    ("finish", "callback_reentrant"),
                    ("drain", "callback_reentrant"),
                    ("cancel", "callback_reentrant"),
                    ("close", "callback_reentrant"),
                ],
            )
            self.assertGreater(
                cb_session.diagnostics()["event_callback_errors"], 0
            )
            self.assertFalse(cb_session.closed)
            self.assertEqual(cb_session.buffer_diagnostics()["frames"]["rendered_total"], 1)
            self.assertEqual(
                cb_session.buffer_diagnostics()["input_accounting"][
                    "buffered_samples"
                ],
                160,
            )
            self.assertEqual(
                cb_session.buffer_diagnostics()["output_clock"]["advance_ticks_total"],
                1,
            )
            # Outer operation still produced step events.
            self.assertIsInstance(events, list)
            self.assertTrue(cb_session.buffer_diagnostics()["input_accounting"]["sample_conservation_ok"])
        finally:
            cb_session.close()

    def test_bounded_jitter_no_skew_and_larger_explicit_skew(self) -> None:
        source_samples = 60000
        source = synthetic_voice_pcm(
            source_samples, sample_rate=16000, seed=17, amp=0.2
        )
        # No skew + deterministic bounded arrival jitter (+/-2 samples around
        # exact production schedule): watermark stays bounded, actual PCM
        # equals sequential source with no underrun/overflow or correction.
        startup = 320
        max_queue = 480
        jitter = (0, 2, -1, 1, -2)
        frames = []
        session, _, _ = _make_buffered(
            frame_observer=lambda frame, meta: frames.append((frame, dict(meta))),
            startup_fill_samples=startup,
            max_queue_samples=max_queue,
            input_clock_ppm=0,
        )
        try:
            for i in range(0, startup * 2, 13):
                session.push_input(
                    source[i : min(startup * 2, i + 13)]
                )
            delivered_after = 0
            levels = []
            for tick in range(1, 301):
                session.advance_output(10)
                want = tick * 160 + jitter[tick % len(jitter)]
                delta = want - delivered_after
                if delta > 0:
                    start_byte = (
                        startup + delivered_after
                    ) * 2
                    data = source[start_byte : start_byte + delta * 2]
                    index = 0
                    k = 0
                    while index < len(data):
                        n = (1, 3, 17, 63)[k % 4]
                        session.push_input(data[index : index + n])
                        index += n
                        k += 1
                    delivered_after += delta
                levels.append(session.buffered_samples)
            self.assertEqual(len(frames), 300)
            for tick in (0, 1, 150, 299):
                self.assertEqual(
                    frames[tick][0],
                    source[tick * 320 : (tick + 1) * 320],
                )
            self.assertGreaterEqual(min(levels), startup - 2)
            self.assertLessEqual(max(levels), startup + 2)
            diag = session.buffer_diagnostics()
            self.assertEqual(diag["frames"]["underrun_frames_total"], 0)
            self.assertEqual(diag["frames"]["mapped_output_samples_total"], 48000)
            self.assertEqual(
                diag["frames"]["interpolated_output_samples_total"], 0
            )
            self.assertEqual(diag["resampler"]["correction_scaled"], 0)
            self.assertEqual(diag["resampler"]["correction_direction"], "none")
            self.assertLessEqual(
                diag["input_accounting"]["queue_peak_samples"], max_queue
            )
            self.assertTrue(diag["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(diag["input_accounting"]["clock_accounting_ok"])
        finally:
            session.close()

        # Larger explicit +2000 ppm skew still corrects with exact integer
        # phase identity, bounded queue, nonzero interpolation and no drift.
        ppm = 2000
        startup2 = 170
        max_queue2 = 200
        frames2 = []
        session2, _, _ = _make_buffered(
            input_clock_ppm=ppm,
            startup_fill_samples=startup2,
            max_queue_samples=max_queue2,
            frame_observer=lambda frame, meta: frames2.append((frame, dict(meta))),
        )
        try:
            for i in range(0, startup2 * 2, 7):
                session2.push_input(
                    source[i : min(startup2 * 2, i + 7)]
                )
            delivered_after = 0
            for tick in range(1, 301):
                session2.advance_output(10)
                target = (
                    tick
                    * 160
                    * (V11_SAMPLE_POSITION_SCALE + ppm)
                ) // V11_SAMPLE_POSITION_SCALE
                want = target + jitter[tick % len(jitter)]
                delta = want - delivered_after
                if delta > 0:
                    start_byte = (startup2 + delivered_after) * 2
                    data = source[start_byte : start_byte + delta * 2]
                    index = 0
                    k = 0
                    while index < len(data):
                        n = (5, 1, 101, 17)[k % 4]
                        session2.push_input(data[index : index + n])
                        index += n
                        k += 1
                    delivered_after += delta
            diag2 = session2.buffer_diagnostics()
            self.assertEqual(diag2["frames"]["underrun_frames_total"], 0)
            self.assertEqual(diag2["frames"]["mapped_output_samples_total"], 48000)
            self.assertGreater(
                diag2["frames"]["interpolated_output_samples_total"], 0
            )
            self.assertEqual(
                diag2["frames"]["interpolated_output_samples_total"]
                + diag2["frames"]["exact_source_output_samples_total"],
                48000,
            )
            self.assertEqual(
                diag2["resampler"]["source_position_scaled"],
                48000 * (V11_SAMPLE_POSITION_SCALE + ppm),
            )
            self.assertEqual(
                diag2["resampler"]["correction_scaled"], 48000 * ppm
            )
            self.assertTrue(diag2["resampler"]["position_identity_ok"])
            self.assertLessEqual(
                diag2["input_accounting"]["queue_peak_samples"], max_queue2
            )
            self.assertTrue(diag2["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(diag2["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(diag2["input_accounting"]["clock_accounting_ok"])
            self.assertEqual(len(frames2), 300)
        finally:
            session2.close()

    def test_clock_remainder_conservation_before_after_start_odd_and_repeated_finish(self) -> None:
        # Pre-start sub-10ms remainder + odd byte, repeated finish.
        pre, _, _ = _make_buffered(
            startup_fill_samples=320, max_queue_samples=320
        )
        try:
            pre.push_input(b"\xAA")
            self.assertEqual(pre.advance_output(7), [])
            d0 = pre.buffer_diagnostics()
            self.assertFalse(d0["started"])
            self.assertEqual(d0["output_clock"]["requested_ms_total"], 7)
            self.assertEqual(d0["output_clock"]["remainder_ms"], 7)
            self.assertEqual(d0["output_clock"]["startup_wait_ticks_total"], 0)
            self.assertEqual(
                d0["output_clock"]["discarded_remainder_ms_total"], 0
            )
            self.assertTrue(d0["input_accounting"]["clock_accounting_ok"])
            self.assertEqual(pre.finish_input(), [])
            d1 = pre.buffer_diagnostics()
            c1 = d1["output_clock"]
            self.assertEqual(c1["requested_ms_total"], 7)
            self.assertEqual(c1["rendered_ms_total"], 0)
            self.assertEqual(c1["startup_wait_ms_total"], 0)
            self.assertEqual(c1["remainder_ms"], 0)
            self.assertEqual(c1["discarded_remainder_ms_total"], 7)
            self.assertEqual(c1["failed_ms_total"], 0)
            self.assertEqual(c1["unexecuted_ms_total"], 0)
            self.assertTrue(d1["input_accounting"]["clock_accounting_ok"])
            self.assertTrue(d1["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(d1["input_accounting"]["byte_conservation_ok"])
            self.assertEqual(
                d1["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertEqual(
                d1["input_accounting"]["pending_odd_bytes"], 0
            )
            self.assertEqual(d1["frames"]["rendered_total"], 0)
            self.assertEqual(d1["output_clock"]["advance_ticks_total"], 0)
            self.assertEqual(pre.finish_input(), [])
            d2 = pre.buffer_diagnostics()
            self.assertEqual(d2["output_clock"], c1)
            self.assertEqual(
                d2["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
        finally:
            pre.close()

        # Pre-start wait tick + remainder + odd byte + non-empty tail flush.
        waited, _, _ = _make_buffered(
            startup_fill_samples=320, max_queue_samples=320
        )
        try:
            waited.push_input(b"\x00" * 200 + b"\xAB")
            self.assertEqual(waited.advance_output(17), [])
            self.assertEqual(waited.finish_input(), [])
            dw = waited.buffer_diagnostics()
            cw = dw["output_clock"]
            self.assertEqual(cw["requested_ms_total"], 17)
            self.assertEqual(cw["rendered_ms_total"], 0)
            self.assertEqual(cw["startup_wait_ms_total"], 10)
            self.assertEqual(cw["remainder_ms"], 0)
            self.assertEqual(cw["discarded_remainder_ms_total"], 7)
            self.assertTrue(dw["input_accounting"]["clock_accounting_ok"])
            self.assertEqual(dw["frames"]["rendered_total"], 1)
            self.assertEqual(dw["frames"]["tail_flush_frames_total"], 1)
            self.assertEqual(dw["frames"]["tail_pad_frames_total"], 1)
            self.assertEqual(dw["frames"]["tail_pad_samples_total"], 60)
            self.assertEqual(dw["frames"]["mapped_output_samples_total"], 100)
            self.assertEqual(dw["frames"]["output_samples_total"], 160)
            self.assertTrue(
                dw["input_accounting"]["output_sample_partition_ok"]
            )
            self.assertTrue(dw["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(dw["input_accounting"]["byte_conservation_ok"])
            self.assertEqual(
                dw["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            before_repeat = dw["output_clock"]
            self.assertEqual(waited.finish_input(), [])
            self.assertEqual(
                waited.buffer_diagnostics()["output_clock"], before_repeat
            )
        finally:
            waited.close()

        # Post-start remainder + odd byte + repeated finish idempotence.
        started, _, _ = _make_buffered(
            startup_fill_samples=160, max_queue_samples=320
        )
        try:
            started.push_input(b"\x00" * 400 + b"\xEE")
            self.assertEqual(started.advance_output(13), [])
            ds = started.buffer_diagnostics()
            self.assertTrue(ds["started"])
            self.assertEqual(ds["output_clock"]["requested_ms_total"], 13)
            self.assertEqual(ds["output_clock"]["rendered_ms_total"], 10)
            self.assertEqual(ds["output_clock"]["remainder_ms"], 3)
            self.assertEqual(started.finish_input(), [])
            dp = started.buffer_diagnostics()
            cp = dp["output_clock"]
            self.assertEqual(cp["requested_ms_total"], 13)
            self.assertEqual(cp["rendered_ms_total"], 10)
            self.assertEqual(cp["startup_wait_ms_total"], 0)
            self.assertEqual(cp["remainder_ms"], 0)
            self.assertEqual(cp["discarded_remainder_ms_total"], 3)
            self.assertTrue(dp["input_accounting"]["clock_accounting_ok"])
            self.assertEqual(dp["frames"]["rendered_total"], 2)
            self.assertEqual(dp["frames"]["tail_pad_samples_total"], 120)
            self.assertEqual(dp["frames"]["mapped_output_samples_total"], 200)
            self.assertEqual(dp["frames"]["output_samples_total"], 320)
            self.assertTrue(
                dp["input_accounting"]["output_sample_partition_ok"]
            )
            self.assertTrue(dp["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(dp["input_accounting"]["byte_conservation_ok"])
            self.assertEqual(
                dp["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertEqual(started.finish_input(), [])
            self.assertEqual(
                started.buffer_diagnostics()["output_clock"], cp
            )
        finally:
            started.close()

    def test_voice_disable_cancel_turn_clear_stale_flow_and_revoke_idempotent(self) -> None:
        source = _make_source(600)
        new_payload = struct.pack("<h", 0x1234) + source[2:320]
        frames = []
        session, _, _ = _make_buffered(
            frame_observer=lambda frame, meta: frames.append(
                (frame, dict(meta))
            ),
            startup_fill_samples=160,
            max_queue_samples=600,
        )
        try:
            session.push_input(source[:320])
            session.advance_output(10)
            self.assertEqual(frames[0][0], source[:320])
            self.assertTrue(session.buffer_diagnostics()["started"])
            old_tail = struct.pack("<hh", 0x1111, 0x2222) + b"\xAA"
            session.push_input(old_tail)
            session.advance_output(7)
            before_disable = session.buffer_diagnostics()
            self.assertEqual(
                before_disable["input_accounting"]["buffered_samples"], 2
            )
            self.assertEqual(
                before_disable["input_accounting"]["pending_odd_bytes"], 1
            )
            self.assertEqual(
                before_disable["output_clock"]["remainder_ms"], 7
            )
            session.set_voice_enabled(False)
            self.assertFalse(session.voice_enabled)
            d1 = session.buffer_diagnostics()
            self.assertFalse(d1["started"])
            self.assertEqual(d1["input_stream_generation"], 2)
            self.assertEqual(d1["generation_resets"], 1)
            self.assertEqual(d1["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(d1["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                d1["input_accounting"]["dropped_queued_samples_total"], 2
            )
            self.assertEqual(
                d1["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            c1 = d1["output_clock"]
            self.assertEqual(c1["requested_ms_total"], 17)
            self.assertEqual(c1["rendered_ms_total"], 10)
            self.assertEqual(c1["remainder_ms"], 0)
            self.assertEqual(c1["discarded_remainder_ms_total"], 7)
            self.assertTrue(d1["input_accounting"]["clock_accounting_ok"])
            self.assertTrue(
                d1["input_accounting"]["sample_conservation_ok"]
            )
            self.assertTrue(d1["input_accounting"]["byte_conservation_ok"])
            # Repeated disable is idempotent (no extra drops/generation/reset).
            session.set_voice_enabled(False)
            self.assertEqual(session.buffer_diagnostics(), d1)
            with self.assertRaises(VoiceSessionError) as ctx:
                session.push_input(b"\x00\x00" * 160)
            self.assertEqual(ctx.exception.code, "voice_disabled")
            with self.assertRaises(VoiceSessionError) as ctx:
                session.advance_output(10)
            self.assertEqual(ctx.exception.code, "voice_disabled")
            self.assertEqual(session.buffer_diagnostics(), d1)
            # Re-enable requires fresh startup fill; repeating enable is no-op.
            session.set_voice_enabled(True)
            self.assertTrue(session.voice_enabled)
            session.set_voice_enabled(True)
            d2 = session.buffer_diagnostics()
            self.assertFalse(d2["started"])
            self.assertEqual(d2["input_stream_generation"], 2)
            self.assertEqual(d2["input_accounting"]["buffered_samples"], 0)
            session.push_input(new_payload[:160])
            self.assertEqual(session.advance_output(10), [])
            self.assertEqual(len(frames), 1)
            self.assertFalse(session.buffer_diagnostics()["started"])
            self.assertEqual(
                session.buffer_diagnostics()["output_clock"][
                    "startup_wait_ticks_total"
                ],
                1,
            )
            # Complete the new startup frame with an odd split; old 0xAA must
            # not pair with new first byte 0x34.
            session.push_input(new_payload[160:161])
            session.push_input(new_payload[161:])
            session.advance_output(10)
            self.assertEqual(len(frames), 2)
            self.assertEqual(frames[1][0], new_payload)
            self.assertEqual(
                struct.unpack("<h", frames[1][0][:2])[0], 0x1234
            )
            d3 = session.buffer_diagnostics()
            self.assertEqual(d3["input_stream_generation"], 2)
            self.assertTrue(d3["started"])
            self.assertTrue(d3["resampler"]["position_identity_ok"])
            self.assertTrue(
                d3["input_accounting"]["sample_conservation_ok"]
            )
            self.assertTrue(d3["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(d3["input_accounting"]["clock_accounting_ok"])
            # 10 + 7 + 10 (startup wait) + 10 (new render) = 37.
            c3 = d3["output_clock"]
            self.assertEqual(c3["requested_ms_total"], 37)
            self.assertEqual(c3["rendered_ms_total"], 20)
            self.assertEqual(c3["startup_wait_ms_total"], 10)
            self.assertEqual(c3["discarded_remainder_ms_total"], 7)
        finally:
            session.close()

        # cancel_input returns V09 int count and clears stale flow/remainder.
        cancel_frames = []
        cancel_session, _, _ = _make_buffered(
            frame_observer=lambda frame, meta: cancel_frames.append(
                (frame, dict(meta))
            ),
            startup_fill_samples=160,
            max_queue_samples=600,
        )
        try:
            cancel_session.push_input(source[:320])
            cancel_session.advance_output(10)
            cancel_session.push_input(old_tail)
            cancel_session.advance_output(7)
            count = cancel_session.cancel_input("v11-stale")
            self.assertIs(type(count), int)
            self.assertGreaterEqual(count, 0)
            dc = cancel_session.buffer_diagnostics()
            self.assertFalse(dc["started"])
            self.assertEqual(dc["input_stream_generation"], 2)
            self.assertEqual(dc["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(dc["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                dc["input_accounting"]["dropped_queued_samples_total"], 2
            )
            self.assertEqual(
                dc["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertEqual(
                dc["output_clock"]["discarded_remainder_ms_total"], 7
            )
            self.assertTrue(dc["input_accounting"]["clock_accounting_ok"])
            self.assertTrue(dc["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(dc["input_accounting"]["byte_conservation_ok"])
            new_payload_c = struct.pack("<h", 0x5678) + source[2:320]
            cancel_session.push_input(new_payload_c[:1])
            cancel_session.push_input(new_payload_c[1:])
            cancel_session.advance_output(10)
            self.assertEqual(cancel_frames[1][0], new_payload_c)
            self.assertEqual(
                struct.unpack("<h", cancel_frames[1][0][:2])[0], 0x5678
            )
            self.assertTrue(
                cancel_session.buffer_diagnostics()["input_accounting"][
                    "clock_accounting_ok"
                ]
            )
        finally:
            cancel_session.close()

        # begin_input_turn returns events list and resets flow/remainder too.
        turn_frames = []
        turn_session, _, _ = _make_buffered(
            frame_observer=lambda frame, meta: turn_frames.append(
                (frame, dict(meta))
            ),
            startup_fill_samples=160,
            max_queue_samples=600,
        )
        try:
            turn_session.push_input(source[:320])
            turn_session.advance_output(10)
            turn_session.push_input(old_tail)
            turn_session.advance_output(7)
            turned = turn_session.begin_input_turn("v11-new-turn")
            self.assertIsInstance(turned, list)
            dt = turn_session.buffer_diagnostics()
            self.assertFalse(dt["started"])
            self.assertEqual(dt["input_stream_generation"], 2)
            self.assertEqual(dt["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(dt["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                dt["input_accounting"]["dropped_queued_samples_total"], 2
            )
            self.assertEqual(
                dt["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertEqual(
                dt["output_clock"]["discarded_remainder_ms_total"], 7
            )
            self.assertTrue(dt["input_accounting"]["clock_accounting_ok"])
            new_payload_t = struct.pack("<h", -1234) + source[2:320]
            turn_session.push_input(new_payload_t[:1])
            turn_session.push_input(new_payload_t[1:])
            turn_session.advance_output(10)
            self.assertEqual(turn_frames[1][0], new_payload_t)
            self.assertEqual(
                struct.unpack("<h", turn_frames[1][0][:2])[0], -1234
            )
        finally:
            turn_session.close()

        # revoke is idempotent (V09 semantics), clears buffer, rejects work,
        # and revoke after close reports closed.
        rev, _, _ = _make_buffered(
            startup_fill_samples=160, max_queue_samples=600
        )
        try:
            rev.push_input(b"\x01\x02\x03")
            self.assertIsNone(rev.revoke("v11-r1"))
            self.assertTrue(rev.revoked)
            dr = rev.buffer_diagnostics()
            self.assertEqual(dr["input_accounting"]["buffered_samples"], 0)
            self.assertEqual(dr["input_accounting"]["pending_odd_bytes"], 0)
            self.assertEqual(
                dr["input_accounting"]["dropped_queued_samples_total"], 1
            )
            self.assertEqual(
                dr["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertTrue(dr["input_accounting"]["sample_conservation_ok"])
            self.assertTrue(dr["input_accounting"]["byte_conservation_ok"])
            self.assertIsNone(rev.revoke("v11-r2"))
            self.assertEqual(rev.buffer_diagnostics(), dr)
            for action in (
                lambda: rev.push_input(b"\x00\x00" * 160),
                lambda: rev.advance_output(10),
                lambda: rev.finish_input(),
                lambda: rev.drain(10),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    action()
                self.assertEqual(ctx.exception.code, "revoked")
        finally:
            rev.close()
        rev.close()
        with self.assertRaises(VoiceSessionError) as ctx:
            rev.revoke("after-close")
        self.assertEqual(ctx.exception.code, "closed")

    def test_frame_observer_readonly_normal_and_tail_frames(self) -> None:
        source = _make_source(500)
        remote = synthetic_voice_pcm(
            20 * 240, sample_rate=24000, seed=22, amp=0.3, env_hz=(2.1, 4.1)
        )
        attempts = []
        reads = []
        kinds = []
        holder = {}

        def observer(frame, meta):
            kind = str(meta["kind"])
            kinds.append(kind)
            session = holder["s"]
            reads.append(
                (
                    kind,
                    session.buffer_diagnostics()["frames"]["attempted_total"],
                    session.duplex_diagnostics()["closed"],
                    session.now_ms,
                    len(session.events),
                    session.voice_enabled,
                )
            )
            actions = (
                ("push", lambda: session.push_input(b"\x00\x00" * 160)),
                ("advance", lambda: session.advance_output(10)),
                ("finish", lambda: session.finish_input()),
                ("drain", lambda: session.drain(10)),
                ("cancel_input", lambda: session.cancel_input("x")),
                ("begin_turn", lambda: session.begin_input_turn("x")),
                ("set_voice", lambda: session.set_voice_enabled(False)),
                ("set_echo", lambda: session.set_echo_enabled(False)),
                ("set_character", lambda: session.set_character("x")),
                ("revoke", lambda: session.revoke("x")),
                ("close", lambda: session.close()),
                ("start_turn", lambda: session.start_text_turn("x")),
                ("interrupt", lambda: session.interrupt_playback("x")),
                ("cancel_playback", lambda: session.cancel_playback("x")),
                ("engine_handle", lambda: session.playback_engine),
                ("drain_events", lambda: session.drain_events()),
            )
            for name, action in actions:
                try:
                    action()
                except VoiceSessionError as exc:
                    attempts.append((kind, name, exc.code))
                else:
                    attempts.append((kind, name, "NO_ERROR"))

        normal_session, _, normal_tts = _make_buffered(
            frame_observer=observer,
            startup_fill_samples=160,
            max_queue_samples=600,
            audio_factory=lambda segment, out_fmt: remote,
        )
        holder["s"] = normal_session
        try:
            normal_session.start_text_turn("obs-turn", arm_barge_in=True)
            normal_session.append_text_segment(
                "SYNTHETIC_OBSERVER", "obs-seg"
            )
            normal_tts.deliver_all()
            normal_session.end_text_input()
            active = normal_session.active_playback_handle
            self.assertIsNotNone(active)
            normal_session.push_input(source[:320])
            self.assertIsInstance(normal_session.advance_output(10), list)
            self.assertEqual(kinds, ["resampled"])
            self.assertEqual(
                normal_session.active_playback_handle, active
            )
            self.assertTrue(normal_session.voice_enabled)
            self.assertFalse(normal_session.closed)
            self.assertFalse(normal_session.revoked)
            self.assertEqual(
                normal_session.input_stream_generation, 1
            )
            self.assertEqual(
                [code for _, _, code in attempts],
                ["callback_reentrant"] * len(attempts),
            )
            self.assertEqual(len(attempts), 16)
            self.assertTrue(all(isinstance(r[4], int) for r in reads))
            self.assertEqual(reads[0][0], "resampled")
            dn = normal_session.buffer_diagnostics()
            self.assertEqual(dn["frames"]["attempted_total"], 1)
            self.assertEqual(dn["frames"]["rendered_total"], 1)
            self.assertEqual(dn["failed_steps"]["attempts_total"], 0)
            self.assertEqual(dn["failure"]["frame_observer_errors"], 0)
            self.assertGreater(
                dn["failure"]["frame_observer_reentrant_rejections"], 0
            )
            self.assertTrue(
                dn["input_accounting"]["sample_conservation_ok"]
            )
        finally:
            normal_session.close()

        # Tail flush frames get the same read-only guard (both tail_flush and
        # tail_pad kinds).
        attempts.clear()
        reads.clear()
        kinds.clear()
        tail_session, _, _ = _make_buffered(
            frame_observer=observer,
            startup_fill_samples=160,
            max_queue_samples=600,
        )
        holder["s"] = tail_session
        try:
            tail_session.push_input(source[: 250 * 2] + b"\xAA")
            tail_session.finish_input()
            self.assertEqual(kinds, ["tail_flush", "tail_pad"])
            self.assertEqual(
                [code for _, _, code in attempts],
                ["callback_reentrant"] * len(attempts),
            )
            self.assertEqual(len(attempts), 32)
            self.assertTrue(all(isinstance(r[4], int) for r in reads))
            self.assertTrue(tail_session.voice_enabled)
            self.assertFalse(tail_session.closed)
            dt = tail_session.buffer_diagnostics()
            self.assertEqual(dt["frames"]["attempted_total"], 2)
            self.assertEqual(dt["frames"]["rendered_total"], 2)
            self.assertEqual(dt["frames"]["tail_flush_frames_total"], 2)
            self.assertEqual(dt["frames"]["tail_pad_frames_total"], 1)
            self.assertEqual(dt["frames"]["tail_pad_samples_total"], 70)
            self.assertTrue(dt["frames"]["tail_flush_finished"])
            self.assertEqual(dt["failed_steps"]["attempts_total"], 0)
            self.assertEqual(dt["failure"]["frame_observer_errors"], 0)
            self.assertTrue(
                dt["input_accounting"]["sample_conservation_ok"]
            )
            self.assertTrue(dt["input_accounting"]["byte_conservation_ok"])
            self.assertTrue(
                dt["input_accounting"]["output_sample_partition_ok"]
            )
            self.assertEqual(
                dt["input_accounting"]["dropped_incomplete_bytes_total"], 1
            )
            self.assertEqual(dt["input_accounting"]["buffered_samples"], 0)
        finally:
            tail_session.close()

    def test_multi_tick_fatal_failure_and_tail_flush_failure_accounting(self) -> None:
        remote = synthetic_voice_pcm(
            20 * 240, sample_rate=24000, seed=23, amp=0.3, env_hz=(2.1, 4.1)
        )
        # Multi-tick advance_output(30): tick1 succeeds, tick2 fatal, tick3
        # not executed. Failed and unexecuted ticks must not count as success.
        multi, _, multi_tts = _make_buffered(
            echo_enabled=True,
            startup_fill_samples=160,
            max_queue_samples=600,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            multi.start_text_turn("v11-multi-fatal", arm_barge_in=False)
            multi.append_text_segment("SYNTHETIC_MULTI_FATAL", "multi-1")
            multi_tts.deliver_all()
            multi.end_text_input()
            original = multi._session.echo_processor.process_frame
            calls = {"n": 0}

            def failing_echo(*args, **kwargs):
                calls["n"] += 1
                if calls["n"] >= 2:
                    raise RuntimeError("synthetic multi-tick echo failure")
                return original(*args, **kwargs)

            multi._session.echo_processor.process_frame = failing_echo  # type: ignore[method-assign]
            multi.push_input(b"\x00\x00" * 480)
            with self.assertRaises(VoiceSessionError) as ctx:
                multi.advance_output(30)
            self.assertEqual(ctx.exception.code, "duplex_echo_failed")
            dm = multi.buffer_diagnostics()
            cm = dm["output_clock"]
            self.assertEqual(cm["requested_ms_total"], 30)
            self.assertEqual(cm["rendered_ms_total"], 10)
            self.assertEqual(cm["startup_wait_ms_total"], 0)
            self.assertEqual(cm["remainder_ms"], 0)
            self.assertEqual(cm["discarded_remainder_ms_total"], 0)
            self.assertEqual(cm["attempted_ticks_total"], 2)
            self.assertEqual(cm["advance_ticks_total"], 1)
            self.assertEqual(cm["failed_ticks_total"], 1)
            self.assertEqual(cm["failed_ms_total"], 10)
            self.assertEqual(cm["unexecuted_ticks_total"], 1)
            self.assertEqual(cm["unexecuted_ms_total"], 10)
            fm = dm["frames"]
            self.assertEqual(fm["attempted_total"], 2)
            self.assertEqual(fm["rendered_total"], 1)
            self.assertEqual(fm["output_samples_total"], 160)
            self.assertEqual(fm["mapped_output_samples_total"], 160)
            self.assertEqual(fm["underrun_frames_total"], 0)
            self.assertEqual(fm["underrun_samples_total"], 0)
            self.assertEqual(fm["tail_pad_samples_total"], 0)
            fs = dm["failed_steps"]
            self.assertEqual(fs["attempts_total"], 1)
            self.assertEqual(fs["by_kind"]["resampled"], 1)
            self.assertEqual(fs["by_kind"]["underrun"], 0)
            self.assertFalse(
                fs["last_failed_frame"]["v10_step_succeeded"]
            )
            self.assertEqual(
                fs["last_failed_frame"]["kind"], "resampled"
            )
            self.assertEqual(
                fs["last_failed_frame"]["mapped_samples"], 160
            )
            self.assertEqual(
                fs["last_failed_frame"]["error_code"], "duplex_echo_failed"
            )
            acct = dm["input_accounting"]
            self.assertEqual(acct["accepted_samples_total"], 480)
            self.assertEqual(acct["retired_samples_total"], 160)
            self.assertEqual(acct["buffered_samples"], 0)
            self.assertEqual(acct["dropped_queued_samples_total"], 320)
            self.assertEqual(acct["dropped_queued_bytes_total"], 640)
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["output_sample_partition_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
            fail = dm["failure"]
            self.assertEqual(fail["failure_code"], "duplex_echo_failed")
            self.assertEqual(
                fail["failure_cleanup_dropped_samples_total"], 320
            )
            self.assertEqual(
                fail["failure_cleanup_dropped_bytes_total"], 640
            )
            v10 = multi.duplex_diagnostics()
            self.assertEqual(v10["steps_completed"], 1)
            self.assertEqual(v10["rendered_24k_frames_total"], 240)
            self.assertEqual(v10["reference_16k_frames_total"], 160)
            self.assertEqual(v10["failure_code"], "duplex_echo_failed")
            before_reject = dm
            with self.assertRaises(VoiceSessionError) as again:
                multi.advance_output(10)
            self.assertEqual(again.exception.code, "duplex_echo_failed")
            self.assertEqual(multi.buffer_diagnostics(), before_reject)
        finally:
            multi.close()

        # finish_input tail flush: first tail frame succeeds, second padded
        # tail frame fails. Samples for the failed frame must remain visible
        # as dropped (not pre-retired/delivered).
        tail, _, tail_tts = _make_buffered(
            echo_enabled=True,
            startup_fill_samples=320,
            max_queue_samples=1200,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            tail.start_text_turn("v11-tail-fatal", arm_barge_in=False)
            tail.append_text_segment("SYNTHETIC_TAIL_FATAL", "tail-1")
            tail_tts.deliver_all()
            tail.end_text_input()
            original_tail = tail._session.echo_processor.process_frame
            tail_calls = {"n": 0}

            def tail_failing_echo(*args, **kwargs):
                tail_calls["n"] += 1
                if tail_calls["n"] >= 5:
                    raise RuntimeError("synthetic tail echo failure")
                return original_tail(*args, **kwargs)

            tail._session.echo_processor.process_frame = tail_failing_echo  # type: ignore[method-assign]
            tail.push_input(b"\x00\x00" * 750 + b"\xEE")
            tail.advance_output(30)
            self.assertEqual(tail_calls["n"], 3)
            with self.assertRaises(VoiceSessionError) as ctx:
                tail.finish_input()
            self.assertEqual(ctx.exception.code, "duplex_echo_failed")
            dt = tail.buffer_diagnostics()
            ct = dt["output_clock"]
            self.assertEqual(ct["requested_ms_total"], 30)
            self.assertEqual(ct["rendered_ms_total"], 30)
            self.assertEqual(ct["failed_ms_total"], 0)
            self.assertEqual(ct["unexecuted_ms_total"], 0)
            self.assertEqual(ct["attempted_ticks_total"], 3)
            self.assertEqual(ct["advance_ticks_total"], 3)
            ft = dt["frames"]
            self.assertEqual(ft["attempted_total"], 5)
            self.assertEqual(ft["rendered_total"], 4)
            self.assertEqual(ft["output_samples_total"], 640)
            self.assertEqual(ft["mapped_output_samples_total"], 640)
            self.assertEqual(ft["tail_flush_frames_total"], 1)
            self.assertEqual(ft["tail_pad_frames_total"], 0)
            self.assertEqual(ft["tail_pad_samples_total"], 0)
            self.assertEqual(ft["tail_flush_output_ms_total"], 10)
            self.assertTrue(ft["tail_flush_started"])
            self.assertFalse(ft["tail_flush_finished"])
            self.assertEqual(ft["tail_skipped_samples_total"], 0)
            fst = dt["failed_steps"]
            self.assertEqual(fst["attempts_total"], 1)
            self.assertEqual(fst["by_kind"]["tail_pad"], 1)
            self.assertEqual(fst["by_kind"]["tail_flush"], 0)
            self.assertEqual(
                fst["last_failed_frame"]["kind"], "tail_pad"
            )
            self.assertEqual(
                fst["last_failed_frame"]["mapped_samples"], 110
            )
            self.assertEqual(
                fst["last_failed_frame"]["tail_pad_samples"], 50
            )
            self.assertFalse(
                fst["last_failed_frame"]["v10_step_succeeded"]
            )
            self.assertEqual(
                fst["last_failed_frame"]["error_code"],
                "duplex_echo_failed",
            )
            at = dt["input_accounting"]
            self.assertEqual(at["accepted_samples_total"], 750)
            self.assertEqual(at["accepted_bytes_total"], 1501)
            self.assertEqual(at["retired_samples_total"], 640)
            self.assertEqual(at["buffered_samples"], 0)
            self.assertEqual(at["pending_odd_bytes"], 0)
            self.assertEqual(at["dropped_incomplete_bytes_total"], 1)
            self.assertEqual(at["dropped_queued_samples_total"], 110)
            self.assertEqual(at["dropped_queued_bytes_total"], 220)
            self.assertTrue(at["sample_conservation_ok"])
            self.assertTrue(at["byte_conservation_ok"])
            self.assertTrue(at["output_sample_partition_ok"])
            self.assertTrue(at["clock_accounting_ok"])
            self.assertEqual(
                dt["failure"]["failure_cleanup_dropped_samples_total"], 110
            )
            self.assertEqual(
                dt["failure"]["failure_cleanup_dropped_bytes_total"], 220
            )
            v10t = tail.duplex_diagnostics()
            self.assertEqual(v10t["steps_completed"], 4)
            self.assertEqual(v10t["failure_code"], "duplex_echo_failed")
            with self.assertRaises(VoiceSessionError) as again:
                tail.finish_input()
            self.assertEqual(again.exception.code, "duplex_echo_failed")
            with self.assertRaises(VoiceSessionError) as again2:
                tail.drain(10)
            self.assertEqual(again2.exception.code, "duplex_echo_failed")
        finally:
            tail.close()
        tail.close()

    def test_minimum_queue_by_ppm_and_minimal_boundary_flows(self) -> None:
        expected_min = (
            (0, 160),
            (200, 162),
            (-200, 161),
            (2000, 162),
            (-2000, 161),
            (10000, 163),
            (-10000, 160),
        )
        for ppm, minimum in expected_min:
            with self.assertRaises(ValueError):
                _make_buffered(
                    input_clock_ppm=ppm,
                    max_queue_samples=minimum - 1,
                    startup_fill_samples=minimum - 1,
                )
            valid, _, _ = _make_buffered(
                input_clock_ppm=ppm,
                max_queue_samples=minimum,
                startup_fill_samples=minimum,
            )
            try:
                diag = valid.buffer_diagnostics()
                self.assertEqual(diag["max_queue_samples"], minimum)
                self.assertEqual(diag["startup_fill_samples"], minimum)
            finally:
                valid.close()

        source = synthetic_voice_pcm(
            90000, sample_rate=16000, seed=19, amp=0.2
        )
        for ppm, minimum in ((200, 162), (-200, 161)):
            frames = []
            session, _, _ = _make_buffered(
                input_clock_ppm=ppm,
                startup_fill_samples=minimum,
                max_queue_samples=minimum,
                frame_observer=lambda frame, meta, _f=frames: _f.append(
                    (frame, dict(meta))
                ),
            )
            try:
                payload = source[: minimum * 2]
                index = 0
                k = 0
                sizes = (1, 3, 17, 63)
                while index < len(payload):
                    n = sizes[k % len(sizes)]
                    session.push_input(payload[index : index + n])
                    index += n
                    k += 1
                delivered_after = 0
                for tick in range(1, 501):
                    session.advance_output(10)
                    target = (
                        tick
                        * 160
                        * (V11_SAMPLE_POSITION_SCALE + ppm)
                    ) // V11_SAMPLE_POSITION_SCALE
                    delta = target - delivered_after
                    if delta > 0:
                        start_byte = (minimum + delivered_after) * 2
                        data = source[start_byte : start_byte + delta * 2]
                        index = 0
                        k = 0
                        while index < len(data):
                            n = sizes[k % len(sizes)]
                            session.push_input(
                                data[index : index + n]
                            )
                            index += n
                            k += 1
                        delivered_after += delta
                diag = session.buffer_diagnostics()
                self.assertEqual(len(frames), 500)
                self.assertTrue(
                    all(meta["kind"] == "resampled" for _, meta in frames)
                )
                self.assertEqual(diag["frames"]["rendered_total"], 500)
                self.assertEqual(diag["frames"]["attempted_total"], 500)
                self.assertEqual(
                    diag["frames"]["underrun_frames_total"], 0
                )
                self.assertEqual(
                    diag["input_accounting"]["overflow_rejections"], 0
                )
                self.assertEqual(
                    diag["input_accounting"]["queue_peak_samples"], minimum
                )
                self.assertEqual(diag["input_accounting"]["buffered_samples"], minimum)
                self.assertTrue(
                    diag["input_accounting"]["sample_conservation_ok"]
                )
                self.assertTrue(
                    diag["input_accounting"]["byte_conservation_ok"]
                )
                self.assertTrue(
                    diag["input_accounting"]["output_sample_partition_ok"]
                )
                self.assertTrue(
                    diag["input_accounting"]["clock_accounting_ok"]
                )
                self.assertTrue(diag["resampler"]["position_identity_ok"])
            finally:
                session.close()


if __name__ == "__main__":
    unittest.main()
