import json
import struct
import subprocess
import sys
import unittest
from array import array
from pathlib import Path

from adaptive_clock import ADAPTIVE_CLOCK_DIAGNOSTICS_SCHEMA
from buffered_voice import (
    BufferedVoiceSession,
    V11_SAMPLE_POSITION_SCALE,
)
from demo_v11_buffered import DEMO_REPORT_SCHEMA, DEMO_SUMMARY_SCHEMA
from native_audio import DEFAULT_HELPER_PATH
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from stability_v11 import (
    STABILITY_REPORT_SCHEMA,
    _AdaptiveStabilityTracker,
    _evaluate_applied_correction,
    _evaluate_adaptive_long_horizon,
    _pass_conditions,
    run_v11_stability,
)
from streaming_asr import AsrConfig, ScriptedAsrTransport
from voice_session import VoiceSessionError


S = V11_SAMPLE_POSITION_SCALE
_SOURCE_CACHE = None


def _source():
    global _SOURCE_CACHE
    if _SOURCE_CACHE is None:
        values = array(
            "h",
            (
                ((((i * 73) % 401) - 200) + (((i * 131) % 257) - 128))
                for i in range(1100000)
            ),
        )
        _SOURCE_CACHE = (values, values.tobytes())
    return _SOURCE_CACHE


def _make_session(
    *,
    adaptive: bool = True,
    input_clock_ppm: int = 0,
    startup: int = 320,
    max_queue: int = 640,
    frame_observer=None,
    echo_enabled: bool = False,
    voice_enabled: bool = True,
    lip_capable: bool = True,
    adaptive_kwargs=None,
):
    asr = ScriptedAsrTransport([], auto_emit=False)
    tts = SimulatedTransport(chunk_ms=20)
    kwargs = {
        "asr_transport": asr,
        "tts_transport": tts,
        "render_backend": "python",
        "echo_enabled": echo_enabled,
        "input_clock_ppm": input_clock_ppm,
        "startup_fill_samples": startup,
        "max_queue_samples": max_queue,
        "frame_observer": frame_observer,
        "voice_enabled": voice_enabled,
        "lip_capable": lip_capable,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "input_generation": 1,
        "input_turn_id": "v12-input-turn",
        "session_id": "v12-test-session",
        "scope_id": "v12-test-scope",
        "character_id": "synthetic-character",
        "max_events": 64,
        "max_lipsync_history": 32,
        "max_segment_receipts": 16,
        "max_turn_receipts": 4,
        "max_asr_results": 8,
    }
    if adaptive:
        kwargs["adaptive_clock"] = True
        kwargs.update(adaptive_kwargs or {})
    return BufferedVoiceSession(**kwargs), asr, tts


class _AdaptiveDriver:
    def __init__(
        self,
        session: BufferedVoiceSession,
        *,
        startup: int = 320,
        jitter_amp: int = 0,
        jitter_seed: int = 1,
        jitter_pattern=None,
        chunks=(1, 3, 7, 31, 101),
        clock_sequence=((10,),),
        prefill: bool = True,
    ) -> None:
        self.session = session
        self.startup = startup
        self.jitter_amp = int(jitter_amp)
        self.jitter_seed = int(jitter_seed)
        self.jitter_pattern = (
            tuple(int(v) for v in jitter_pattern)
            if jitter_pattern is not None
            else None
        )
        self.chunks = tuple(int(n) for n in chunks)
        self.clock_sequence = tuple(
            tuple(int(ms) for ms in seq) for seq in clock_sequence
        )
        for seq in self.clock_sequence:
            if sum(seq) != 10:
                raise ValueError("clock sequence must sum to 10 ms")
        self.values, self.source_bytes = _source()
        self.tick = 0
        self.producer_acc = 0
        self.produced_total = 0
        self.delivered_after = 0
        self.accepted_total = 0
        self.progress = []
        self.post_buffers = []
        if prefill:
            self.accepted_total += self._push(
                self.source_bytes[: self.startup * 2]
            )

    def _jitter(self, tick: int) -> int:
        if self.jitter_pattern is not None:
            return self.jitter_pattern[
                tick % len(self.jitter_pattern)
            ]
        if self.jitter_amp <= 0:
            return 0
        x = (
            tick * 1103515245 + self.jitter_seed * 12345
        ) & 0x7FFFFFFF
        x = (1103515245 * x + 12345) & 0x7FFFFFFF
        return (x % (2 * self.jitter_amp + 1)) - self.jitter_amp

    def _push(self, data: bytes) -> int:
        accepted = 0
        index = 0
        chunk_index = 0
        while index < len(data):
            size = self.chunks[chunk_index % len(self.chunks)]
            accepted += self.session.push_input(
                data[index : index + size]
            )
            index += size
            chunk_index += 1
        return accepted

    def tick_step(
        self,
        true_ppm: int,
        *,
        deliver: bool = True,
        jitter=None,
        clock_sequence=None,
        collect: bool = True,
    ):
        self.tick += 1
        seq = (
            self.clock_sequence[
                (self.tick - 1) % len(self.clock_sequence)
            ]
            if clock_sequence is None
            else tuple(clock_sequence)
        )
        events = []
        for ms in seq:
            events.extend(self.session.advance_output(ms))
        accepted_delta = 0
        if deliver:
            self.producer_acc += 160 * (S + int(true_ppm))
            increment = self.producer_acc // S
            self.producer_acc %= S
            self.produced_total += increment
            jitter_value = (
                self._jitter(self.tick)
                if jitter is None
                else int(jitter)
            )
            want = self.produced_total + jitter_value
            delta = want - self.delivered_after
            if delta > 0:
                start_byte = (
                    self.startup + self.delivered_after
                ) * 2
                data = self.source_bytes[
                    start_byte : start_byte + delta * 2
                ]
                accepted_delta = self._push(data)
                self.accepted_total += accepted_delta
                self.delivered_after += delta
        snapshot = self.session.adaptive_progress_snapshot()
        if collect:
            self.progress.append(dict(snapshot))
            self.post_buffers.append(self.session.buffered_samples)
        return snapshot, accepted_delta, events


def _convergence_stats(progress, start_index, truth_ppm, tolerance=30.0):
    last_bad = None
    for index in range(start_index, len(progress)):
        error = abs(
            float(progress[index]["estimate_ppm"]) - float(truth_ppm)
        )
        if error > tolerance:
            last_bad = index
    if last_bad is None:
        return 0, True
    return (
        last_bad + 1 - start_index,
        last_bad < len(progress) - 1,
    )


def _tail_error(progress, truth_ppm, tail_ticks=200):
    return max(
        abs(float(item["estimate_ppm"]) - float(truth_ppm))
        for item in progress[-tail_ticks:]
    )


def _interp_expected(values, pos_scaled):
    index = pos_scaled // S
    frac = pos_scaled - index * S
    s0 = int(values[index])
    if frac == 0:
        return s0
    s1 = int(values[index + 1])
    delta = s1 - s0
    half = S // 2
    if delta >= 0:
        value = s0 + (delta * frac + half) // S
    else:
        value = s0 - ((-delta) * frac + half) // S
    return max(-32768, min(32767, value))


def _verify_frame(frame: bytes, meta, values, full: bool = True) -> None:
    if not full:
        return
    assert len(frame) == 320
    kind = meta["kind"]
    if kind == "underrun":
        assert frame == b"\x00" * 320
        return
    mapped = int(meta["mapped_samples"])
    start = int(meta["source_position_start_scaled"])
    end = int(meta["source_position_end_scaled"])
    if mapped == 0:
        assert kind == "tail_pad"
        assert frame == b"\x00" * 320
        return
    delta = end - start
    assert delta % mapped == 0, (kind, mapped, delta)
    step = delta // mapped
    expected = bytearray()
    pos = start
    for _ in range(mapped):
        expected.extend(
            struct.pack("<h", _interp_expected(values, pos))
        )
        pos += step
    assert bytes(expected) == frame[: mapped * 2]
    if kind == "tail_pad":
        assert frame[mapped * 2 :] == b"\x00" * (320 - mapped * 2)
    else:
        assert mapped == 160


def _verify_frames(
    frames,
    values,
    *,
    indices=None,
) -> None:
    selected = set(indices) if indices is not None else None
    previous_end = None
    found = set()
    for index, (frame, meta) in enumerate(frames):
        kind = meta["kind"]
        if kind in ("resampled", "tail_flush", "tail_pad"):
            start = int(meta["source_position_start_scaled"])
            end = int(meta["source_position_end_scaled"])
            if kind == "resampled":
                if previous_end is not None:
                    assert start == previous_end
                previous_end = end
            if selected is None or index in selected:
                _verify_frame(frame, meta, values)
                found.add(index)
        elif kind == "underrun":
            if selected is None or index in selected:
                _verify_frame(frame, meta, values)
                found.add(index)
    if selected is not None:
        missing = selected - found
        assert not missing, "frame verification indices missing: %r" % (missing,)


def _accelerated_tracker_run(
    *,
    phases,
    total_ticks,
    phase_for_tick,
    truth_for_tick,
):
    session, _, _ = _make_session(
        startup=320,
        max_queue=640,
        adaptive_kwargs={
            "adaptive_window_ticks": 400,
            "adaptive_estimate_interval_ticks": 5,
        },
    )
    try:
        driver = _AdaptiveDriver(
            session,
            startup=320,
            jitter_pattern=(0, 2, -1, 1, -2),
            chunks=(1, 5, 17, 63, 101),
        )
        initial_prefill = driver.accepted_total
        tracker = _AdaptiveStabilityTracker(
            phases=phases,
            window_ticks=400,
            tail_window_ticks=500,
            convergence_tolerance_ppm=30.0,
        )
        baseline = session.applied_clock_snapshot()
        last_generation = baseline["input_stream_generation"]
        last_advance = baseline["advance_scaled_total"]
        last_mapped = baseline["mapped_output_samples_total"]
        for tick in range(1, total_ticks + 1):
            true_ppm = int(truth_for_tick(tick))
            snapshot, accepted_delta, _ = driver.tick_step(true_ppm)
            applied_now = session.applied_clock_snapshot()
            if applied_now["input_stream_generation"] == last_generation:
                advance_delta = (
                    applied_now["advance_scaled_total"] - last_advance
                )
                mapped_delta = (
                    applied_now["mapped_output_samples_total"] - last_mapped
                )
            else:
                advance_delta = applied_now["advance_scaled_total"]
                mapped_delta = applied_now["mapped_output_samples_total"]
                last_generation = applied_now["input_stream_generation"]
            last_advance = applied_now["advance_scaled_total"]
            last_mapped = applied_now["mapped_output_samples_total"]
            tracker.update(
                elapsed_s=tick * 0.01,
                phase_index=int(phase_for_tick(tick)),
                true_ppm=float(true_ppm),
                accepted_delta=accepted_delta
                + (initial_prefill if tick == 1 else 0),
                output_samples_delta=160,
                applied_advance_scaled_delta=int(advance_delta),
                applied_mapped_samples_delta=int(mapped_delta),
                snapshot=snapshot,
                buffered_after_push=driver.post_buffers[-1],
            )
        session.finish_input()
        session.drain(10)
        return session.buffer_diagnostics(), tracker.finalize()
    finally:
        session.close()


def _synthetic_long_phase(
    *,
    truth_ppm: int,
    tail_correction_scaled: int,
    phase_index: int = 0,
    ticks: int = 3000,
    tail_mapped_samples: int = 80000,
    tail_ticks: int = 500,
):
    average = (
        round(tail_correction_scaled / tail_mapped_samples, 3)
        if tail_mapped_samples > 0
        else None
    )
    return {
        "phase_index": phase_index,
        "true_ppm": truth_ppm,
        "ticks": ticks,
        "converged_within_phase": True,
        "convergence_ticks": 400,
        "tail_estimate_error_ppm_max": 5.0,
        "buffer": {
            "target_samples_last": 320,
            "observed_samples": {"min": 310, "max": 330},
        },
        "controller_events_delta": {
            "underrun_events": 0,
            "stall_events": 0,
            "rejection_events": 0,
            "out_of_range_events": 0,
        },
        "applied_clock_correction": {
            "method": (
                "successful_v11_frame_source_position_advance_scaled_"
                "minus_mapped_output_samples"
            ),
            "advance_scaled_total": (
                (tail_mapped_samples + (ticks - tail_ticks) * 160)
                * S
                + tail_correction_scaled
            ),
            "mapped_output_samples_total": (
                tail_mapped_samples + (ticks - tail_ticks) * 160
            ),
            "correction_scaled_total": tail_correction_scaled,
            "average_applied_ppm": average,
            "from_successful_v11_frames_only": True,
            "snapshot_planned_ppm_used": False,
        },
        "tail_applied_clock_correction": {
            "method": (
                "successful_v11_frame_source_position_advance_scaled_"
                "minus_mapped_output_samples"
            ),
            "ticks": tail_ticks,
            "mapped_output_samples_total": tail_mapped_samples,
            "correction_scaled_total": tail_correction_scaled,
            "average_applied_ppm": average,
            "from_successful_v11_frames_only": True,
            "snapshot_planned_ppm_used": False,
        },
    }


def _pass_conditions_fixture(*, input_clock_ppm=0):
    acct = {
        "accepted_samples_total": 160,
        "sample_conservation_ok": True,
        "byte_conservation_ok": True,
        "output_sample_partition_ok": True,
        "clock_accounting_ok": True,
        "overflow_rejections": 0,
        "dropped_queued_samples_total": 0,
        "queue_peak_samples": 160,
    }
    frames = {
        "mapped_output_samples_total": 160,
        "output_samples_total": 160,
        "underrun_frames_total": 0,
    }
    resampler = {
        "position_identity_ok": True,
        "correction_scaled": 200 * 160,
        "correction_direction": "faster_input_consume_more",
    }
    buffer = {
        "input_accounting": acct,
        "frames": frames,
        "resampler": resampler,
        "output_clock": {},
        "max_queue_samples": 640,
        "started": True,
    }
    playback = {
        "turns_started": 1,
        "turns_completed": 1,
        "turns_unfinished": 0,
        "active_playback_at_end": False,
        "pending_asr_at_end": 0,
        "lip_final_zero": True,
        "turn_receipts_completed_count": 1,
        "turn_receipts_completed_with_frames_count": 1,
        "turn_receipts_completed_consumed_frames_total": 160,
        "turn_receipts_other_count": 0,
        "last_completed_receipt": {
            "state": "completed",
            "terminal": True,
            "consumed_frames": 160,
        },
        "lip_audio_events": 1,
        "lip_reset_events": 1,
        "lip_max_value": 1.0,
    }
    events = {
        "total": 1,
        "error_count": 0,
        "vad_count": 0,
        "barge_in_count": 0,
        "transcript_count": 0,
        "segment_receipt_count": 0,
        "turn_receipt_count": 1,
        "lip_count": 1,
        "lip_audio_count": 1,
        "lip_reset_count": 1,
        "lip_max_value": 1.0,
        "asr_opened_total": 0,
    }
    return {
        "requested_seconds": 1.0,
        "elapsed": 1.0,
        "processed_ticks": 100,
        "minimum_ticks": 1,
        "input_clock_ppm": input_clock_ppm,
        "buffer_before_close": buffer,
        "playback": playback,
        "events": events,
        "cleanup": {"cleanup_ok": True},
        "resource_metrics": {"maxrss_kib": 1.0, "cpu_total_s": 0.0},
        "exceptions": [],
    }


class AdaptiveClockTests(unittest.TestCase):
    def test_constructor_validation_gating_default_fixed_and_minimum_queue(self) -> None:
        with self.assertRaises(TypeError):
            _make_session(adaptive_kwargs={"adaptive_clock": "yes"})
        with self.assertRaises(ValueError):
            BufferedVoiceSession(
                asr_transport=ScriptedAsrTransport([], auto_emit=False),
                tts_transport=SimulatedTransport(chunk_ms=20),
                adaptive_window_ticks=100,
            )
        with self.assertRaises(ValueError):
            BufferedVoiceSession(
                asr_transport=ScriptedAsrTransport([], auto_emit=False),
                tts_transport=SimulatedTransport(chunk_ms=20),
                adaptive_clock=True,
                adaptive_min_ppm=10,
                adaptive_max_ppm=-10,
            )
        with self.assertRaises(ValueError):
            _make_session(
                adaptive_kwargs={
                    "adaptive_min_ppm": -100,
                    "adaptive_max_ppm": 100,
                    "input_clock_ppm": 200,
                }
            )
        invalid_kwargs = (
            {"adaptive_window_ticks": 1},
            {"adaptive_window_ticks": 4097},
            {"adaptive_window_ticks": True},
            {"adaptive_estimate_interval_ticks": 0},
            {"adaptive_estimate_interval_ticks": 500},
            {"adaptive_deadband_samples": -1},
            {"adaptive_kp_ppm_per_sample": -1.0},
            {"adaptive_kp_ppm_per_sample": float("nan")},
            {"adaptive_max_trim_ppm": -1},
            {"adaptive_max_effective_step_ppm": 0},
            {"adaptive_max_estimate_step_ppm": 0.0},
            {"adaptive_filter_alpha": 0.0},
            {"adaptive_filter_alpha": 1.1},
            {"adaptive_stall_ticks": 0},
            {"adaptive_target_samples": 100},
        )
        for kwargs in invalid_kwargs:
            with self.assertRaises(ValueError, msg=repr(kwargs)):
                _make_session(adaptive_kwargs=kwargs)
        # Default adaptive bounds need 163 sample capacity; custom bounds
        # +/-200 need 162; one below minimum is rejected, minimum runs.
        with self.assertRaises(ValueError):
            _make_session(max_queue=162, startup=162)
        minimum_default, _, _ = _make_session(
            max_queue=163, startup=163
        )
        try:
            diag = minimum_default.adaptive_diagnostics()
            self.assertTrue(diag["enabled"])
            self.assertEqual(
                diag["schema"], ADAPTIVE_CLOCK_DIAGNOSTICS_SCHEMA
            )
            self.assertEqual(diag["target_samples"], 163)
        finally:
            minimum_default.close()
        with self.assertRaises(ValueError):
            _make_session(
                max_queue=161,
                startup=160,
                adaptive_kwargs={
                    "adaptive_min_ppm": -200,
                    "adaptive_max_ppm": 200,
                },
            )
        minimum_custom, _, _ = _make_session(
            max_queue=162,
            startup=160,
            adaptive_kwargs={
                "adaptive_min_ppm": -200,
                "adaptive_max_ppm": 200,
                "adaptive_target_samples": 162,
            },
        )
        try:
            self.assertEqual(
                minimum_custom.adaptive_diagnostics()[
                    "target_samples"
                ],
                162,
            )
        finally:
            minimum_custom.close()
        # Fixed V11 mode compatibility: explicit opt-in off and fixed ppm
        # diagnostics unchanged aside from explicit disabled adaptive block.
        fixed, _, _ = _make_session(
            adaptive=False,
            input_clock_ppm=0,
            startup=160,
            max_queue=160,
        )
        try:
            fixed_diag = fixed.adaptive_diagnostics()
            self.assertFalse(fixed_diag["enabled"])
            self.assertEqual(fixed_diag["mode"], "fixed_ppm")
            self.assertEqual(fixed_diag["effective_ppm"], 0)
            self.assertIsNone(fixed_diag["target_samples"])
            fixed_buffer = fixed.buffer_diagnostics()
            self.assertEqual(
                fixed_buffer["mode"],
                "explicit_clock_elastic_linear_resample",
            )
            self.assertFalse(fixed_buffer["adaptive_clock_enabled"])
            self.assertTrue(
                fixed_buffer["resampler"]["static_position_identity_ok"]
            )
            self.assertEqual(
                fixed_buffer["resampler"]["effective_clock_ppm"],
                0,
            )
        finally:
            fixed.close()
        disabled, _, _ = _make_session(voice_enabled=False)
        try:
            with self.assertRaises(VoiceSessionError) as ctx:
                disabled.push_input(b"\x00\x00" * 160)
            self.assertEqual(ctx.exception.code, "voice_disabled")
            with self.assertRaises(VoiceSessionError) as ctx2:
                disabled.advance_output(10)
            self.assertEqual(ctx2.exception.code, "voice_disabled")
        finally:
            disabled.close()

    def test_zero_drift_exact_pcm_and_jittered_interpolation_and_tail(self) -> None:
        values, source_bytes = _source()
        # Zero drift, no jitter: estimator locks at 0 and output PCM is
        # byte-exact sequential source, including tail flush.
        frames = []
        exact_session, _, _ = _make_session(
            frame_observer=lambda frame, meta: frames.append(
                (frame, dict(meta))
            ),
            adaptive_kwargs={
                "adaptive_window_ticks": 400,
                "adaptive_estimate_interval_ticks": 2,
            },
        )
        try:
            driver = _AdaptiveDriver(
                exact_session,
                jitter_amp=0,
                chunks=(1, 3, 17, 63),
            )
            for _ in range(600):
                driver.tick_step(0)
            normal_count = len(frames)
            self.assertEqual(normal_count, 600)
            for tick in range(600):
                self.assertEqual(
                    frames[tick][0],
                    source_bytes[tick * 320 : (tick + 1) * 320],
                )
                self.assertEqual(
                    int(frames[tick][1]["source_position_start_scaled"]),
                    tick * 160 * S,
                )
                self.assertEqual(frames[tick][1]["kind"], "resampled")
            pre_finish = exact_session.adaptive_progress_snapshot()
            self.assertTrue(pre_finish["locked"])
            self.assertEqual(pre_finish["lock_reason"], "locked")
            exact_session.finish_input()
            exact_session.drain(10)
            diag = exact_session.buffer_diagnostics()
            adaptive = diag["adaptive"]
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["state"], "finished")
            self.assertEqual(adaptive["lock_reason"], "finished")
            self.assertEqual(adaptive["lock_events"], 1)
            self.assertEqual(float(adaptive["estimate_ppm"]), 0.0)
            self.assertEqual(float(adaptive["raw_estimate_ppm"]), 0.0)
            self.assertEqual(adaptive["effective_ppm"], 0)
            self.assertEqual(adaptive["target_samples"], 320)
            self.assertEqual(adaptive["observed_buffer_min"], 320)
            self.assertEqual(adaptive["observed_buffer_max"], 320)
            self.assertEqual(len(frames), 602)
            for tail_index in (600, 601):
                self.assertEqual(
                    frames[tail_index][0],
                    source_bytes[
                        tail_index * 320 : (tail_index + 1) * 320
                    ],
                )
                self.assertEqual(frames[tail_index][1]["kind"], "tail_flush")
            self.assertEqual(diag["frames"]["rendered_total"], 602)
            self.assertEqual(
                diag["frames"]["mapped_output_samples_total"], 96320
            )
            acct = diag["input_accounting"]
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["output_sample_partition_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            self.assertEqual(adaptive["state"], "finished")
            self.assertTrue(adaptive["frozen"])
            self.assertEqual(adaptive["history_points"], 0)
        finally:
            exact_session.close()

        # Zero drift with bounded jitter + odd chunking: estimator stays
        # bounded, actual PCM frames match exact fractional-position
        # interpolation of the ordered source stream, including final tail.
        frames = []
        jittered, _, _ = _make_session(
            frame_observer=lambda frame, meta: frames.append(
                (frame, dict(meta))
            ),
            adaptive_kwargs={
                "adaptive_window_ticks": 400,
                "adaptive_estimate_interval_ticks": 5,
            },
        )
        try:
            driver = _AdaptiveDriver(
                jittered,
                jitter_amp=3,
                jitter_seed=5,
                chunks=(1, 3, 7, 31, 101),
                clock_sequence=((3, 7), (5, 5), (1, 9)),
            )
            for _ in range(800):
                driver.tick_step(0)
            normal_count = len(frames)
            self.assertEqual(normal_count, 800)
            convergence, converged = _convergence_stats(
                driver.progress, 0, 0
            )
            self.assertTrue(converged)
            self.assertLessEqual(convergence, 800)
            self.assertLessEqual(_tail_error(driver.progress, 0), 30.0)
            pre_finish = jittered.adaptive_progress_snapshot()
            self.assertTrue(pre_finish["locked"])
            jittered.finish_input()
            jittered.drain(10)
            diag = jittered.buffer_diagnostics()
            adaptive = diag["adaptive"]
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["state"], "finished")
            self.assertEqual(adaptive["lock_reason"], "finished")
            self.assertLessEqual(abs(adaptive["estimate_ppm"]), 30.0)
            self.assertLessEqual(
                abs(adaptive["estimate_ppm"]), 30.0
            )
            self.assertGreaterEqual(
                adaptive["observed_buffer_min"], 320 - 64
            )
            self.assertLessEqual(
                adaptive["observed_buffer_max"], 320 + 64
            )
            self.assertEqual(diag["frames"]["underrun_frames_total"], 0)
            self.assertEqual(
                diag["input_accounting"]["overflow_rejections"], 0
            )
            acct = diag["input_accounting"]
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["output_sample_partition_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            self.assertEqual(
                diag["frames"]["interpolated_output_samples_total"]
                + diag["frames"]["exact_source_output_samples_total"],
                diag["frames"]["mapped_output_samples_total"],
            )
            _verify_frames(frames, values)
            self.assertGreaterEqual(
                diag["frames"]["tail_flush_frames_total"], 2
            )
        finally:
            jittered.close()

    def test_unknown_positive_negative_drift_convergence_buffer_and_pcm(self) -> None:
        values, _ = _source()
        for truth, seed in ((200, 11), (-200, 12)):
            frames = []
            session, _, _ = _make_session(
                frame_observer=lambda frame, meta: frames.append(
                    (frame, dict(meta))
                ),
                adaptive_kwargs={
                    "adaptive_window_ticks": 400,
                    "adaptive_estimate_interval_ticks": 5,
                },
            )
            try:
                driver = _AdaptiveDriver(
                    session,
                    jitter_amp=3,
                    jitter_seed=seed,
                    chunks=(1, 3, 7, 31, 101),
                    clock_sequence=((3, 7), (5, 5), (2, 8)),
                )
                for _ in range(1200):
                    driver.tick_step(truth)
                normal_count = len(frames)
                self.assertEqual(normal_count, 1200)
                convergence, converged = _convergence_stats(
                    driver.progress, 0, truth
                )
                self.assertTrue(converged)
                self.assertLessEqual(convergence, 800)
                self.assertLessEqual(
                    _tail_error(driver.progress, truth), 30.0
                )
                pre_finish = session.adaptive_progress_snapshot()
                self.assertTrue(pre_finish["locked"])
                self.assertEqual(pre_finish["lock_reason"], "locked")
                session.finish_input()
                session.drain(10)
                diag = session.buffer_diagnostics()
                adaptive = diag["adaptive"]
                self.assertTrue(adaptive["enabled"])
                self.assertEqual(adaptive["mode"], "adaptive_clock")
                self.assertEqual(
                    diag["mode"],
                    "adaptive_clock_elastic_linear_resample",
                )
                self.assertTrue(diag["adaptive_clock_enabled"])
                self.assertFalse(adaptive["locked"])
                self.assertEqual(adaptive["lock_events"], 1)
                self.assertEqual(adaptive["lock_reason"], "finished")
                self.assertEqual(adaptive["state"], "finished")
                self.assertLessEqual(
                    abs(adaptive["estimate_ppm"] - truth), 30.0
                )
                self.assertLessEqual(
                    abs(adaptive["raw_estimate_ppm"] - truth), 30.0
                )
                self.assertLessEqual(
                    abs(adaptive["effective_ppm"]), 10000
                )
                self.assertLessEqual(
                    adaptive["history_points"],
                    adaptive["history_capacity"],
                )
                self.assertEqual(adaptive["history_capacity"], 400)
                self.assertEqual(adaptive["out_of_range_events"], 0)
                self.assertEqual(adaptive["rejection_events"], 0)
                self.assertEqual(adaptive["stall_events"], 0)
                self.assertEqual(adaptive["underrun_events"], 0)
                self.assertEqual(adaptive["target_samples"], 320)
                self.assertGreaterEqual(
                    adaptive["observed_buffer_min"], 320 - 64
                )
                self.assertLessEqual(
                    adaptive["observed_buffer_max"], 320 + 64
                )
                self.assertGreater(
                    diag["frames"]["interpolated_output_samples_total"], 0
                )
                self.assertEqual(
                    diag["frames"]["interpolated_output_samples_total"]
                    + diag["frames"]["exact_source_output_samples_total"],
                    diag["frames"]["mapped_output_samples_total"],
                )
                self.assertEqual(
                    diag["frames"]["underrun_frames_total"], 0
                )
                self.assertEqual(
                    diag["input_accounting"]["overflow_rejections"], 0
                )
                self.assertLessEqual(
                    diag["input_accounting"]["queue_peak_samples"], 640
                )
                for key in (
                    "sample_conservation_ok",
                    "byte_conservation_ok",
                    "output_sample_partition_ok",
                    "clock_accounting_ok",
                ):
                    self.assertTrue(diag["input_accounting"][key], key)
                self.assertTrue(
                    diag["resampler"]["position_identity_ok"]
                )
                expected_sign = truth > 0
                self.assertEqual(
                    int(diag["resampler"]["correction_scaled"]) > 0,
                    expected_sign,
                )
                _verify_frames(frames, values)
            finally:
                session.close()

    def test_unknown_positive_to_negative_switch_tracking_buffer_and_pcm(self) -> None:
        values, _ = _source()
        switch_tick = 1200
        total_ticks = 2400
        frames = []
        session, _, _ = _make_session(
            frame_observer=lambda frame, meta: frames.append(
                (frame, dict(meta))
            ),
            adaptive_kwargs={
                "adaptive_window_ticks": 400,
                "adaptive_estimate_interval_ticks": 5,
            },
        )
        try:
            driver = _AdaptiveDriver(
                session,
                jitter_amp=3,
                jitter_seed=7,
                chunks=(1, 3, 7, 31, 101),
                clock_sequence=((3, 7), (4, 6), (5, 5)),
            )
            for tick in range(1, total_ticks + 1):
                truth = 200 if tick <= switch_tick else -200
                driver.tick_step(truth)
            normal_count = len(frames)
            self.assertEqual(normal_count, total_ticks)
            initial_conv, initial_ok = _convergence_stats(
                driver.progress[:switch_tick], 0, 200
            )
            switch_conv, switch_ok = _convergence_stats(
                driver.progress[switch_tick:],
                0,
                -200,
            )
            self.assertTrue(initial_ok)
            self.assertTrue(switch_ok)
            self.assertLessEqual(initial_conv, 800)
            self.assertLessEqual(switch_conv, 800)
            self.assertLessEqual(
                _tail_error(
                    driver.progress[:switch_tick], 200, 200
                ),
                30.0,
            )
            self.assertLessEqual(
                _tail_error(driver.progress, -200, 200), 30.0
            )
            pre_finish = session.adaptive_progress_snapshot()
            self.assertTrue(pre_finish["locked"])
            session.finish_input()
            session.drain(10)
            diag = session.buffer_diagnostics()
            adaptive = diag["adaptive"]
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["state"], "finished")
            self.assertLessEqual(
                abs(adaptive["estimate_ppm"] + 200.0), 30.0
            )
            self.assertLessEqual(
                abs(adaptive["raw_estimate_ppm"] + 200.0), 30.0
            )
            self.assertLessEqual(
                abs(adaptive["effective_ppm"] + 200.0), 100.0
            )
            self.assertGreaterEqual(adaptive["lock_events"], 1)
            self.assertEqual(adaptive["out_of_range_events"], 0)
            self.assertEqual(adaptive["rejection_events"], 0)
            self.assertEqual(adaptive["stall_events"], 0)
            self.assertEqual(adaptive["underrun_events"], 0)
            self.assertGreaterEqual(
                adaptive["observed_buffer_min"], 320 - 64
            )
            self.assertLessEqual(
                adaptive["observed_buffer_max"], 320 + 64
            )
            self.assertEqual(diag["frames"]["underrun_frames_total"], 0)
            self.assertEqual(
                diag["input_accounting"]["overflow_rejections"], 0
            )
            acct = diag["input_accounting"]
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["output_sample_partition_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            _verify_frames(frames, values)
        finally:
            session.close()

    def test_uncorrected_baseline_overflows_while_adaptive_holds_target(self) -> None:
        adaptive, _, _ = _make_session(
            startup=320,
            max_queue=384,
            adaptive_kwargs={
                "adaptive_window_ticks": 400,
                "adaptive_estimate_interval_ticks": 5,
            },
        )
        try:
            driver = _AdaptiveDriver(
                adaptive,
                startup=320,
                jitter_amp=2,
                jitter_seed=3,
                chunks=(1, 3, 7, 31, 101),
            )
            for _ in range(2200):
                driver.tick_step(200)
            adaptive.finish_input()
            adaptive.drain(10)
            adaptive_diag = adaptive.buffer_diagnostics()
            adaptive_summary = adaptive_diag["adaptive"]
            self.assertEqual(
                adaptive_diag["input_accounting"]["overflow_rejections"], 0
            )
            self.assertEqual(
                adaptive_diag["frames"]["underrun_frames_total"], 0
            )
            self.assertLessEqual(
                adaptive_summary["observed_buffer_max"], 384
            )
            self.assertGreaterEqual(
                adaptive_summary["observed_buffer_min"], 320 - 64
            )
            self.assertLessEqual(
                abs(adaptive_summary["estimate_ppm"] - 200.0), 30.0
            )
            self.assertTrue(
                adaptive_diag["resampler"]["position_identity_ok"]
            )
        finally:
            adaptive.close()

        baseline, _, _ = _make_session(
            adaptive=False,
            input_clock_ppm=0,
            startup=320,
            max_queue=384,
        )
        try:
            driver = _AdaptiveDriver(
                baseline,
                startup=320,
                jitter_amp=2,
                jitter_seed=3,
                chunks=(1000000,),
            )
            overflow_tick = None
            for tick in range(1, 2201):
                try:
                    driver.tick_step(200)
                except VoiceSessionError as exc:
                    self.assertEqual(exc.code, "input_queue_overflow")
                    overflow_tick = tick
                    break
            self.assertIsNotNone(overflow_tick)
            self.assertLess(overflow_tick, 2200)
            baseline_diag = baseline.buffer_diagnostics()
            self.assertGreaterEqual(
                baseline_diag["input_accounting"]["overflow_rejections"], 1
            )
            self.assertEqual(
                baseline_diag["input_accounting"]["queue_peak_samples"], 384
            )
            acct = baseline_diag["input_accounting"]
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
        finally:
            baseline.close()

    def test_abnormal_out_of_range_stall_overflow_rejection_and_recovery(self) -> None:
        values, _ = _source()
        # Out-of-range actual +1500 ppm with adaptive bounds +/-1000 clamps
        # safely, reports out_of_range, then recovers to +200 ppm in range.
        frames = []
        out_session, _, _ = _make_session(
            max_queue=640,
            frame_observer=lambda frame, meta: frames.append(
                (frame, dict(meta))
            ),
            adaptive_kwargs={
                "adaptive_window_ticks": 100,
                "adaptive_estimate_interval_ticks": 2,
                "adaptive_min_ppm": -1000,
                "adaptive_max_ppm": 1000,
            },
        )
        try:
            driver = _AdaptiveDriver(
                out_session,
                jitter_amp=1,
                jitter_seed=4,
                chunks=(1, 3, 7, 31),
            )
            for _ in range(300):
                driver.tick_step(1500)
            snap_out = driver.progress[-1]
            self.assertTrue(snap_out["out_of_range"])
            self.assertFalse(snap_out["locked"])
            self.assertEqual(snap_out["lock_reason"], "out_of_range")
            self.assertGreater(snap_out["raw_estimate_ppm"], 1000.0)
            self.assertLessEqual(snap_out["effective_ppm"], 1000)
            for _ in range(500):
                driver.tick_step(200)
            pre_finish = out_session.adaptive_progress_snapshot()
            self.assertTrue(pre_finish["locked"])
            self.assertFalse(pre_finish["out_of_range"])
            out_session.finish_input()
            out_session.drain(10)
            diag = out_session.buffer_diagnostics()
            adaptive = diag["adaptive"]
            self.assertFalse(adaptive["out_of_range"])
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["state"], "finished")
            self.assertGreaterEqual(adaptive["out_of_range_events"], 1)
            self.assertLessEqual(
                abs(adaptive["estimate_ppm"] - 200.0), 30.0
            )
            self.assertLessEqual(
                _tail_error(driver.progress, 200, 150), 30.0
            )
            self.assertEqual(
                diag["frames"]["underrun_frames_total"], 0
            )
            self.assertEqual(
                diag["input_accounting"]["overflow_rejections"], 0
            )
            acct = diag["input_accounting"]
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["output_sample_partition_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            _verify_frames(
                frames,
                values,
                indices=set(range(0, max(0, len(frames) - 2), 37))
                | {len(frames) - 3, len(frames) - 2, len(frames) - 1},
            )
        finally:
            out_session.close()

        # Stream stall/stop: freeze estimate, count underruns, then reacquire
        # and recover on resumed streaming without fake correction.
        stall_frames = []
        stall_session, _, _ = _make_session(
            max_queue=640,
            frame_observer=lambda frame, meta: stall_frames.append(
                (frame, dict(meta))
            ),
            adaptive_kwargs={
                "adaptive_window_ticks": 100,
                "adaptive_estimate_interval_ticks": 2,
                "adaptive_min_ppm": -2000,
                "adaptive_max_ppm": 2000,
                "adaptive_stall_ticks": 10,
            },
        )
        try:
            driver = _AdaptiveDriver(
                stall_session,
                jitter_amp=0,
                chunks=(1, 5, 17),
            )
            for _ in range(220):
                driver.tick_step(200)
            locked_before = driver.progress[-1]
            self.assertTrue(locked_before["locked"])
            estimate_before = locked_before["estimate_ppm"]
            for _ in range(30):
                driver.tick_step(200, deliver=False)
            stalled_snap = driver.progress[-1]
            self.assertTrue(stalled_snap["stalled"])
            self.assertFalse(stalled_snap["locked"])
            self.assertEqual(stalled_snap["lock_reason"], "stream_stall")
            self.assertGreaterEqual(
                stalled_snap["underrun_events"], 1
            )
            self.assertLess(
                abs(stalled_snap["estimate_ppm"] - estimate_before), 1.0
            )
            underrun_seen = [
                meta["kind"]
                for _, meta in stall_frames
                if meta["kind"] == "underrun"
            ]
            self.assertGreaterEqual(len(underrun_seen), 1)
            for _ in range(500):
                driver.tick_step(200)
            pre_finish = stall_session.adaptive_progress_snapshot()
            self.assertTrue(pre_finish["locked"])
            stall_session.finish_input()
            stall_session.drain(10)
            diag = stall_session.buffer_diagnostics()
            adaptive = diag["adaptive"]
            self.assertFalse(adaptive["stalled"])
            self.assertGreaterEqual(adaptive["stall_events"], 1)
            self.assertGreaterEqual(adaptive["stall_recoveries"], 1)
            self.assertGreaterEqual(adaptive["reacquire_events"], 1)
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["state"], "finished")
            self.assertLessEqual(
                abs(adaptive["estimate_ppm"] - 200.0), 30.0
            )
            self.assertLessEqual(
                _tail_error(driver.progress, 200, 150), 30.0
            )
            acct = diag["input_accounting"]
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["output_sample_partition_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            self.assertGreater(
                diag["frames"]["underrun_frames_total"], 0
            )
            self.assertEqual(
                diag["frames"]["underrun_samples_total"],
                diag["frames"]["underrun_frames_total"] * 160,
            )
            _verify_frames(
                stall_frames,
                values,
                indices=set(range(0, max(0, len(stall_frames) - 2), 41))
                | {len(stall_frames) - 3, len(stall_frames) - 2},
            )
        finally:
            stall_session.close()

        # Overflow rejection and recovery: reject an oversized burst
        # atomically, controller records rejection and reacquires, recovery
        # returns to target with accurate estimate and accounting.
        reject_frames = []
        reject_session, _, _ = _make_session(
            max_queue=360,
            frame_observer=lambda frame, meta: reject_frames.append(
                (frame, dict(meta))
            ),
            adaptive_kwargs={
                "adaptive_window_ticks": 100,
                "adaptive_estimate_interval_ticks": 2,
                "adaptive_min_ppm": -2000,
                "adaptive_max_ppm": 2000,
            },
        )
        try:
            driver = _AdaptiveDriver(
                reject_session,
                jitter_amp=0,
                chunks=(1, 3, 7, 31),
            )
            for _ in range(220):
                driver.tick_step(200)
            before_reject = reject_session.buffer_diagnostics()
            self.assertTrue(before_reject["adaptive"]["locked"])
            with self.assertRaises(VoiceSessionError) as ctx:
                reject_session.push_input(b"\x11" * (2 * 500))
            self.assertEqual(ctx.exception.code, "input_queue_overflow")
            after_reject = reject_session.buffer_diagnostics()
            self.assertEqual(
                after_reject["input_accounting"]["overflow_rejections"], 1
            )
            self.assertEqual(
                after_reject["input_accounting"]["accepted_samples_total"],
                before_reject["input_accounting"]["accepted_samples_total"],
            )
            self.assertEqual(
                after_reject["input_accounting"]["buffered_samples"],
                before_reject["input_accounting"]["buffered_samples"],
            )
            adaptive_reject = after_reject["adaptive"]
            self.assertEqual(adaptive_reject["rejection_events"], 1)
            self.assertFalse(adaptive_reject["locked"])
            self.assertEqual(
                adaptive_reject["lock_reason"], "input_rejection"
            )
            self.assertGreaterEqual(
                adaptive_reject["reacquire_events"], 1
            )
            for _ in range(350):
                driver.tick_step(200)
            pre_finish = reject_session.adaptive_progress_snapshot()
            self.assertTrue(pre_finish["locked"])
            reject_session.finish_input()
            reject_session.drain(10)
            diag = reject_session.buffer_diagnostics()
            adaptive = diag["adaptive"]
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["state"], "finished")
            self.assertGreaterEqual(adaptive["lock_events"], 2)
            self.assertEqual(adaptive["rejection_events"], 1)
            self.assertLessEqual(
                abs(adaptive["estimate_ppm"] - 200.0), 30.0
            )
            self.assertLessEqual(
                _tail_error(driver.progress, 200, 150), 30.0
            )
            self.assertGreaterEqual(
                adaptive["observed_buffer_min"], 320 - 64
            )
            self.assertLessEqual(
                adaptive["observed_buffer_max"], 320 + 64
            )
            acct = diag["input_accounting"]
            self.assertTrue(acct["sample_conservation_ok"])
            self.assertTrue(acct["byte_conservation_ok"])
            self.assertTrue(acct["output_sample_partition_ok"])
            self.assertTrue(acct["clock_accounting_ok"])
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            _verify_frames(
                reject_frames,
                values,
                indices=set(range(0, max(0, len(reject_frames) - 2), 43))
                | {len(reject_frames) - 3, len(reject_frames) - 2},
            )
        finally:
            reject_session.close()

    def test_chunking_clock_steps_lifecycle_callback_and_failure_cleanup(self) -> None:
        values, _ = _source()
        # Different input chunking and output clock milliseconds produce same
        # adaptive decisions, PCM, tail, and accounting.
        results = []
        for chunks, clock_sequence in (
            ((1000000,), ((10,),)),
            (
                (1, 3, 7, 31, 101),
                ((3, 7), (5, 5), (1, 9), (4, 6)),
            ),
        ):
            frames = []
            session, _, _ = _make_session(
                frame_observer=lambda frame, meta: frames.append(
                    (frame, dict(meta))
                ),
                adaptive_kwargs={
                    "adaptive_window_ticks": 100,
                    "adaptive_estimate_interval_ticks": 2,
                    "adaptive_min_ppm": -2000,
                    "adaptive_max_ppm": 2000,
                },
            )
            try:
                driver = _AdaptiveDriver(
                    session,
                    jitter_amp=2,
                    jitter_seed=9,
                    chunks=chunks,
                    clock_sequence=clock_sequence,
                )
                for _ in range(400):
                    driver.tick_step(200)
                self.assertTrue(driver.progress[-1]["locked"])
                session.push_input(b"\xEE")
                session.finish_input()
                session.drain(10)
                diag = session.buffer_diagnostics()
                results.append(
                    (
                        [frame for frame, _ in frames],
                        [
                            (
                                item["estimate_ppm"],
                                item["effective_ppm"],
                                item["trim_ppm"],
                                item["observed_buffer_samples"],
                                item["locked"],
                            )
                            for item in driver.progress
                        ],
                        diag["frames"],
                        diag["resampler"],
                        diag["input_accounting"],
                    )
                )
                adaptive = diag["adaptive"]
                self.assertFalse(adaptive["locked"])
                self.assertEqual(adaptive["state"], "finished")
                self.assertEqual(adaptive["lock_events"], 1)
                self.assertLessEqual(
                    abs(adaptive["estimate_ppm"] - 200.0), 30.0
                )
                self.assertTrue(
                    diag["input_accounting"]["byte_conservation_ok"]
                )
                self.assertEqual(
                    diag["input_accounting"][
                        "dropped_incomplete_bytes_total"
                    ],
                    1,
                )
                _verify_frames(
                    frames,
                    values,
                    indices=set(range(0, len(frames), 37)),
                )
            finally:
                session.close()
        self.assertEqual(results[0][0], results[1][0])
        self.assertEqual(results[0][1], results[1][1])
        self.assertEqual(results[0][2], results[1][2])
        self.assertEqual(results[0][3], results[1][3])
        self.assertEqual(results[0][4], results[1][4])

        # Lifecycle reset: cancel clears estimator history/estimate and old
        # input; new stream true -200 relocks without carrying +200.
        life, _, _ = _make_session(
            adaptive_kwargs={
                "adaptive_window_ticks": 100,
                "adaptive_estimate_interval_ticks": 2,
                "adaptive_min_ppm": -2000,
                "adaptive_max_ppm": 2000,
            },
        )
        try:
            driver = _AdaptiveDriver(
                life, jitter_amp=0, chunks=(1, 3, 7)
            )
            for _ in range(200):
                driver.tick_step(200)
            self.assertGreater(
                life.adaptive_diagnostics()["estimate_ppm"], 100.0
            )
            count = life.cancel_input("v12-gen-reset")
            self.assertIs(type(count), int)
            reset_diag = life.buffer_diagnostics()
            adaptive = reset_diag["adaptive"]
            self.assertEqual(adaptive["generation"], 2)
            self.assertEqual(adaptive["reset_events"], 1)
            self.assertEqual(adaptive["history_points"], 0)
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["lock_reason"], "warming_up")
            self.assertEqual(float(adaptive["estimate_ppm"]), 0.0)
            self.assertEqual(float(adaptive["raw_estimate_ppm"]), 0.0)
            self.assertEqual(adaptive["effective_ppm"], 0)
            self.assertEqual(float(adaptive["trim_ppm"]), 0.0)
            self.assertEqual(adaptive["lock_events"], 0)
            self.assertEqual(adaptive["target_samples"], 320)
            self.assertTrue(
                reset_diag["input_accounting"]["sample_conservation_ok"]
            )
            self.assertTrue(
                reset_diag["input_accounting"]["byte_conservation_ok"]
            )
            driver2 = _AdaptiveDriver(
                life, jitter_amp=2, jitter_seed=21, chunks=(1, 5, 17)
            )
            for _ in range(300):
                driver2.tick_step(-200)
            self.assertTrue(driver2.progress[-1]["locked"])
            life.finish_input()
            life.drain(10)
            final = life.buffer_diagnostics()
            self.assertEqual(final["adaptive"]["generation"], 2)
            self.assertEqual(final["adaptive"]["state"], "finished")
            self.assertLessEqual(
                abs(final["adaptive"]["estimate_ppm"] + 200.0), 30.0
            )
            self.assertLessEqual(
                _tail_error(driver2.progress, -200, 100), 60.0
            )
            self.assertTrue(
                final["input_accounting"]["sample_conservation_ok"]
            )
            self.assertTrue(
                final["input_accounting"]["byte_conservation_ok"]
            )
            self.assertTrue(final["resampler"]["position_identity_ok"])
        finally:
            life.close()

        # Voice disable/re-enable clears adaptive flow and estimate.
        toggle, _, _ = _make_session(
            adaptive_kwargs={
                "adaptive_window_ticks": 100,
                "adaptive_estimate_interval_ticks": 2,
                "adaptive_min_ppm": -2000,
                "adaptive_max_ppm": 2000,
            },
        )
        try:
            driver = _AdaptiveDriver(toggle, jitter_amp=0)
            for _ in range(160):
                driver.tick_step(200)
            toggle.set_voice_enabled(False)
            diag_off = toggle.buffer_diagnostics()["adaptive"]
            self.assertEqual(diag_off["generation"], 2)
            self.assertEqual(diag_off["history_points"], 0)
            self.assertEqual(float(diag_off["estimate_ppm"]), 0.0)
            self.assertEqual(diag_off["effective_ppm"], 0)
            toggle.set_voice_enabled(True)
            toggle.set_voice_enabled(True)
            self.assertEqual(
                toggle.buffer_diagnostics()["adaptive"]["generation"], 2
            )
            driver2 = _AdaptiveDriver(toggle, jitter_amp=0)
            for _ in range(200):
                driver2.tick_step(-200)
            self.assertLessEqual(
                abs(
                    toggle.adaptive_diagnostics()["estimate_ppm"]
                    + 200.0
                ),
                30.0,
            )
        finally:
            toggle.close()

        # Frame observer remains read-only over adaptive reads; failures mark
        # adaptive failed/frozen and clear history safely.
        attempts = []
        holder = {}

        def observer(frame, meta):
            session = holder["s"]
            snapshot = session.adaptive_progress_snapshot()
            diagnostics = session.adaptive_diagnostics()
            self.assertIsInstance(snapshot, dict)
            self.assertIsInstance(diagnostics, dict)
            for name, action in (
                ("push", lambda: session.push_input(b"\x00\x00")),
                ("advance", lambda: session.advance_output(10)),
                ("cancel", lambda: session.cancel_input("x")),
                ("set_voice", lambda: session.set_voice_enabled(False)),
                ("close", lambda: session.close()),
            ):
                try:
                    action()
                except VoiceSessionError as exc:
                    attempts.append((name, exc.code))
                else:
                    attempts.append((name, "NO_ERROR"))

        obs_session, _, _ = _make_session(
            frame_observer=observer,
            adaptive_kwargs={
                "adaptive_window_ticks": 50,
                "adaptive_estimate_interval_ticks": 1,
                "adaptive_min_ppm": -2000,
                "adaptive_max_ppm": 2000,
            },
        )
        holder["s"] = obs_session
        try:
            driver = _AdaptiveDriver(
                obs_session, jitter_amp=0, chunks=(1, 3, 7)
            )
            for _ in range(80):
                driver.tick_step(200)
            self.assertEqual(
                [code for _, code in attempts],
                ["callback_reentrant"] * (5 * 80),
            )
            self.assertFalse(obs_session.closed)
            self.assertTrue(obs_session.adaptive_diagnostics()["locked"])
            obs_session.finish_input()
            obs_session.drain(10)
            self.assertEqual(
                obs_session.adaptive_diagnostics()["state"], "finished"
            )
        finally:
            obs_session.close()

    def test_failure_cleanup_adaptive_failed_frozen_and_rejected(self) -> None:
        # Trigger a fatal V10 step failure while adaptive history is active.
        frames = []
        session, _, tts = _make_session(
            echo_enabled=True,
            frame_observer=lambda frame, meta: frames.append(
                (frame, dict(meta))
            ),
            adaptive_kwargs={
                "adaptive_window_ticks": 100,
                "adaptive_estimate_interval_ticks": 2,
                "adaptive_min_ppm": -2000,
                "adaptive_max_ppm": 2000,
            },
        )
        try:
            driver = _AdaptiveDriver(session, jitter_amp=0)
            for _ in range(12):
                driver.tick_step(0)
            # No playback active; echo_enabled still processes mic frames.
            self.assertGreater(
                session.buffer_diagnostics()["adaptive"]["history_points"], 0
            )
            original = session._session.echo_processor.process_frame

            def broken_echo(*args, **kwargs):
                raise RuntimeError("synthetic adaptive fatal")

            session._session.echo_processor.process_frame = broken_echo  # type: ignore[method-assign]
            with self.assertRaises(VoiceSessionError) as ctx:
                driver.tick_step(0)
            self.assertEqual(ctx.exception.code, "duplex_echo_failed")
            diag = session.buffer_diagnostics()
            adaptive = diag["adaptive"]
            self.assertTrue(adaptive["enabled"])
            self.assertEqual(adaptive["state"], "failed")
            self.assertTrue(adaptive["frozen"])
            self.assertEqual(adaptive["failure_code"], "duplex_echo_failed")
            self.assertEqual(adaptive["history_points"], 0)
            self.assertFalse(adaptive["locked"])
            self.assertEqual(adaptive["lock_reason"], "failed")
            self.assertTrue(diag["resampler"]["position_identity_ok"])
            self.assertTrue(
                diag["input_accounting"]["sample_conservation_ok"]
            )
            self.assertTrue(
                diag["input_accounting"]["byte_conservation_ok"]
            )
            self.assertTrue(
                diag["input_accounting"]["clock_accounting_ok"]
            )
            self.assertEqual(
                diag["failed_steps"]["last_failed_frame"]["v10_step_succeeded"],
                False,
            )
            with self.assertRaises(VoiceSessionError) as again:
                session.advance_output(10)
            self.assertEqual(again.exception.code, "duplex_echo_failed")
            with self.assertRaises(VoiceSessionError) as again2:
                session.finish_input()
            self.assertEqual(again2.exception.code, "duplex_echo_failed")
        finally:
            session.close()

    def test_adaptive_stability_short_cli_stages_and_long_horizon_evaluator(self) -> None:
        report = run_v11_stability(
            seconds=0.25,
            adaptive_clock=True,
            adaptive_window_ticks=400,
            adaptive_estimate_interval_ticks=5,
        )
        self.assertEqual(report["schema"], STABILITY_REPORT_SCHEMA)
        self.assertTrue(report["ok"], report["pass_conditions"])
        adaptive = report["adaptive"]
        self.assertTrue(adaptive["enabled"])
        self.assertIsNone(
            report["pass_conditions"]["correction_observed"]
        )
        self.assertIn("new accepted-sample observations", adaptive["window_semantics"])
        applied = adaptive["applied_correction"]
        self.assertFalse(applied["applicable"])
        self.assertFalse(applied["checked"])
        self.assertIsNone(applied["passed"])
        self.assertEqual(applied["status"], "not_applicable")
        self.assertTrue(applied["short_run_no_claim"])
        self.assertFalse(applied["uses_snapshot_planned_ppm"])
        self.assertTrue(applied["phasewise_required"])
        self.assertFalse(applied["cumulative_average_used_for_pass"])
        for phase in adaptive["phases"]:
            self.assertFalse(
                phase["tail_applied_clock_correction"][
                    "snapshot_planned_ppm_used"
                ]
            )
            self.assertTrue(
                phase["tail_applied_clock_correction"][
                    "from_successful_v11_frames_only"
                ]
            )
        self.assertIn("planned_controller_snapshot", adaptive["signal_semantics"])
        self.assertEqual(adaptive["truth_driver_only"]["schedule"][0]["true_ppm"], 200)
        self.assertEqual(adaptive["truth_driver_only"]["schedule"][1]["true_ppm"], -200)
        self.assertEqual(len(adaptive["stages"]), 10)
        self.assertEqual(len(adaptive["phases"]), 2)
        self.assertFalse(adaptive["long_horizon"]["eligible"])
        self.assertFalse(adaptive["long_horizon"]["required_for_pass"])
        self.assertFalse(adaptive["long_horizon"]["claimed_verified"])
        self.assertFalse(adaptive["long_convergence_verified"])
        self.assertTrue(
            report["pass_conditions"]["adaptive_long_horizon_claim"]
        )
        self.assertTrue(
            report["pass_conditions"][
                "adaptive_controller_enabled_and_bounded"
            ]
        )
        controller = adaptive["controller"]
        self.assertTrue(controller["enabled"])
        self.assertEqual(controller["mode"], "adaptive_clock")
        self.assertLessEqual(
            controller["history_points"], controller["history_capacity"]
        )
        self.assertEqual(controller["history_capacity"], 400)
        self.assertEqual(
            sum(stage["ticks"] for stage in adaptive["stages"]),
            report["processed_output_ticks"],
        )
        self.assertEqual(
            sum(phase["ticks"] for phase in adaptive["phases"]),
            report["processed_output_ticks"],
        )
        self.assertTrue(
            report["buffer"]["input_accounting"]["sample_conservation_ok"]
        )
        self.assertTrue(
            report["buffer"]["input_accounting"]["byte_conservation_ok"]
        )
        self.assertTrue(
            report["buffer"]["resampler"]["position_identity_ok"]
        )
        self.assertEqual(report["exceptions"], [])
        self.assertTrue(report["cleanup"]["cleanup_ok"])
        self.assertEqual(
            report["adaptive"]["support_conditions"][
                "long_horizon_min_seconds"
            ],
            60.0,
        )
        dumped = json.dumps(report, ensure_ascii=False)
        for forbidden in (
            "/Volumes",
            "/Users",
            "helper_path",
            '"pcm"',
            "DASHSCOPE",
        ):
            self.assertNotIn(forbidden, dumped)

        stability = str(Path(__file__).with_name("stability_v11.py"))
        proc = subprocess.run(
            [
                sys.executable,
                stability,
                "--adaptive",
                "--seconds",
                "0.2",
                "--adaptive-window-ticks",
                "50",
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_report = json.loads(proc.stdout)
        self.assertTrue(cli_report["ok"], cli_report["pass_conditions"])
        self.assertTrue(cli_report["adaptive"]["enabled"])
        self.assertIsNone(
            cli_report["pass_conditions"]["correction_observed"]
        )
        self.assertEqual(
            cli_report["adaptive"]["applied_correction"]["status"],
            "not_applicable",
        )
        self.assertFalse(cli_report["adaptive"]["long_convergence_verified"])
        self.assertFalse(
            cli_report["adaptive"]["long_horizon"]["claimed_verified"]
        )
        self.assertFalse(
            cli_report["adaptive"]["long_horizon"]["required_for_pass"]
        )
        self.assertEqual(
            cli_report["adaptive"]["window_ticks"], 50
        )
        self.assertTrue(
            cli_report["pass_conditions"]["adaptive_long_horizon_claim"]
        )
        for forbidden in (
            "/Volumes",
            "/Users",
            "helper_path",
            "DASHSCOPE",
        ):
            self.assertNotIn(forbidden, proc.stdout)

        # Long-horizon evaluator: real long metrics pass; tail failure fails;
        # short duration never claims convergence even if metrics happen okay.
        phase = _synthetic_long_phase(
            truth_ppm=200, tail_correction_scaled=200 * 80000
        )
        controller_ok = {
            "lock_events": 1,
            "out_of_range": False,
            "out_of_range_events": 0,
            "rejection_events": 0,
            "stall_events": 0,
            "underrun_events": 0,
            "buffer_control_updates": 100,
        }
        buffer_ok = {
            "input_accounting": {
                "overflow_rejections": 0,
                "dropped_queued_samples_total": 0,
            },
            "frames": {"underrun_frames_total": 0},
        }
        long_ok = _evaluate_adaptive_long_horizon(
            seconds=1800.0,
            phases=[phase],
            controller=controller_ok,
            buffer_diag=buffer_ok,
            window_ticks=400,
            convergence_tolerance_ppm=30.0,
            buffer_tolerance_samples=64,
        )
        self.assertTrue(long_ok["eligible"])
        self.assertTrue(long_ok["metrics_ok"])
        self.assertTrue(long_ok["claimed_verified"])
        self.assertEqual(
            long_ok["applied_correction"]["status"], "verified"
        )
        self.assertTrue(long_ok["applied_correction"]["passed"])
        self.assertFalse(
            long_ok["applied_correction"][
                "cumulative_average_used_for_pass"
            ]
        )
        bad_phase = dict(phase)
        bad_phase["tail_estimate_error_ppm_max"] = 35.0
        long_bad = _evaluate_adaptive_long_horizon(
            seconds=1800.0,
            phases=[bad_phase],
            controller=controller_ok,
            buffer_diag=buffer_ok,
            window_ticks=400,
            convergence_tolerance_ppm=30.0,
            buffer_tolerance_samples=64,
        )
        self.assertFalse(long_bad["claimed_verified"])
        self.assertIn(
            "phase_0_tail_error_over_tolerance",
            long_bad["reasons"],
        )
        short = _evaluate_adaptive_long_horizon(
            seconds=2.0,
            phases=[phase],
            controller=controller_ok,
            buffer_diag=buffer_ok,
            window_ticks=400,
            convergence_tolerance_ppm=30.0,
            buffer_tolerance_samples=64,
        )
        self.assertFalse(short["eligible"])
        self.assertFalse(short["claimed_verified"])
        self.assertIn("does not claim", short["note"])
        self.assertEqual(
            short["applied_correction"]["status"], "not_applicable"
        )
        self.assertTrue(
            short["applied_correction"]["short_run_no_claim"]
        )

        # Tracker aggregation smoke: phase convergence/tail and stages.
        tracker = _AdaptiveStabilityTracker(
            phases=[(0.0, 1.0, 200.0), (1.0, 2.0, -200.0)],
            window_ticks=20,
            tail_window_ticks=30,
            convergence_tolerance_ppm=30.0,
        )
        snapshot = {
            "state": "active",
            "locked": True,
            "lock_reason": "locked",
            "estimate_ppm": 200.0,
            "raw_estimate_ppm": 200.0,
            "effective_ppm": 200,
            "trim_ppm": 0.0,
            "target_samples": 320,
            "observed_buffer_samples": 320,
            "buffer_error_samples": 0,
            "out_of_range": False,
            "stalled": False,
            "lock_events": 1,
            "reacquire_events": 0,
            "rejection_events": 0,
            "stall_events": 0,
            "stall_recoveries": 0,
            "underrun_events": 0,
            "out_of_range_events": 0,
            "estimate_updates": 1,
            "buffer_control_updates": 1,
            "effective_updates": 0,
            "estimate_slew_clipped_updates": 0,
            "effective_slew_clipped_ticks": 0,
            "trim_clamped_updates": 0,
            "effective_bound_clamped_ticks": 0,
            "history_points": 10,
            "generation": 1,
        }
        for index in range(50):
            if index == 0:
                snapshot["estimate_ppm"] = 0.0
            else:
                snapshot["estimate_ppm"] = 200.0
            tracker.update(
                elapsed_s=index * 0.01,
                phase_index=0,
                true_ppm=200.0,
                accepted_delta=160,
                output_samples_delta=160,
                applied_advance_scaled_delta=160 * (S + 200),
                applied_mapped_samples_delta=160,
                snapshot=snapshot,
                buffered_after_push=320,
            )
        for index in range(50, 100):
            snapshot["estimate_ppm"] = -200.0
            tracker.update(
                elapsed_s=index * 0.01,
                phase_index=1,
                true_ppm=-200.0,
                accepted_delta=160,
                output_samples_delta=160,
                applied_advance_scaled_delta=160 * (S - 200),
                applied_mapped_samples_delta=160,
                snapshot=snapshot,
                buffered_after_push=320,
            )
        finalized = tracker.finalize()
        self.assertEqual(len(finalized["phases"]), 2)
        self.assertEqual(len(finalized["stages"]), 10)
        self.assertEqual(
            sum(item["ticks"] for item in finalized["phases"]), 100
        )
        self.assertTrue(
            finalized["phases"][0]["converged_within_phase"]
        )
        self.assertEqual(
            finalized["phases"][0]["convergence_ticks"], 1
        )
        self.assertEqual(
            finalized["phases"][0]["tail_estimate_error_ppm_max"], 0.0
        )
        self.assertAlmostEqual(
            finalized["phases"][0]["applied_average_ppm"], 200.0, places=3
        )
        self.assertAlmostEqual(
            finalized["phases"][0]["tail_applied_average_ppm"],
            200.0,
            places=3,
        )
        self.assertAlmostEqual(
            finalized["phases"][1]["applied_average_ppm"], -200.0, places=3
        )

    def test_adaptive_demo_python_and_native_paths_echo_barge_recovery_lip(self) -> None:
        demo = str(Path(__file__).with_name("demo_v11_buffered.py"))
        helper = Path(DEFAULT_HELPER_PATH)
        self.assertTrue(
            helper.exists(),
            "V06 native helper must be built for adaptive demo test",
        )
        for flag, adaptive_flag, backend in (
            ("--offline-only", "--adaptive", "python_silent"),
            (
                "--require-native",
                "--adaptive-clock",
                "v06_native_silent",
            ),
        ):
            proc = subprocess.run(
                [
                    sys.executable,
                    demo,
                    flag,
                    adaptive_flag,
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout)
            self.assertTrue(report["ok"])
            self.assertEqual(report["schema"], DEMO_REPORT_SCHEMA)
            self.assertEqual(report["backend"], backend)
            summary = report["summary"]
            self.assertEqual(summary["schema"], DEMO_SUMMARY_SCHEMA)
            self.assertTrue(summary["adaptive_clock"])
            adaptive = summary["buffer"]["adaptive"]
            self.assertTrue(adaptive["enabled"])
            self.assertEqual(adaptive["mode"], "adaptive_clock")
            self.assertGreaterEqual(adaptive["lock_events"], 1)
            self.assertLessEqual(abs(adaptive["estimate_ppm"]), 1.0)
            self.assertLessEqual(abs(adaptive["raw_estimate_ppm"]), 1.0)
            self.assertEqual(adaptive["effective_ppm"], 0)
            self.assertEqual(adaptive["target_samples"], 162)
            self.assertEqual(adaptive["observed_buffer_min"], 160)
            self.assertEqual(adaptive["observed_buffer_max"], 160)
            self.assertEqual(adaptive["state"], "finished")
            self.assertEqual(
                summary["double_talk"]["events"][
                    "barge_interrupt_count"
                ],
                1,
            )
            self.assertEqual(
                summary["double_talk"]["events"]["first_barge_ms"], 140.0
            )
            self.assertEqual(
                summary["double_talk"]["interrupted_receipt"][
                    "consumed_frames"
                ],
                3360,
            )
            self.assertEqual(
                summary["recovery"]["receipt"]["state"], "completed"
            )
            self.assertEqual(
                summary["recovery"]["receipt"]["consumed_frames"], 2400
            )
            self.assertEqual(
                summary["recovery"]["events"]["barge_interrupt_count"], 0
            )
            self.assertEqual(summary["lip"]["final_value"], 0.0)
            self.assertEqual(summary["lip"]["final_state"], "reset")
            self.assertGreater(summary["lip"]["max_value"], 0.0)
            self.assertEqual(
                summary["buffer"]["frames"]["rendered_total"], 40
            )
            self.assertEqual(
                summary["buffer"]["frames"][
                    "mapped_output_samples_total"
                ],
                6400,
            )
            self.assertTrue(
                summary["v10_render_reference"]["clock"]["unified"]
            )
            self.assertEqual(
                summary["v10_render_reference"]["echo"][
                    "processed_frames"
                ],
                40,
            )
            self.assertEqual(
                summary["v10_render_reference"][
                    "reference_16k_frames_total"
                ],
                6400,
            )
            self.assertEqual(
                summary["v10_render_reference"][
                    "rendered_24k_frames_total"
                ],
                9840,
            )
            self.assertTrue(summary["cleanup"]["session_closed"])
            self.assertEqual(summary["cleanup"]["close_errors"], 0)
            if backend == "v06_native_silent":
                nc = summary["cleanup"]["native_cleanup"]
                self.assertTrue(nc["helper_started"])
                self.assertTrue(nc["helper_exited"])
                self.assertEqual(nc["helper_exit_code"], 0)
                self.assertEqual(nc["cleanup_errors"], 0)
                self.assertFalse(nc["aborted"])
                self.assertTrue(nc["queue_empty"])
                nm = summary["cleanup"][
                    "native_metrics_after_close"
                ]
                self.assertTrue(nm["native_sample_time_continuous"])
                self.assertEqual(
                    nm["native_max_abs_waveform_error_lsb"], 0
                )
                self.assertFalse(nm["failed"])
            for forbidden in (
                "/Volumes",
                "helper_path",
                "helper_info",
                "macos_audio_renderer",
                '"pcm"',
                "DASHSCOPE",
            ):
                self.assertNotIn(forbidden, proc.stdout)

    def test_accelerated_long_horizon_switch_tracker_and_evaluator_acceptance(self) -> None:
        # Accelerated deterministic equivalent of a 60 s two-phase switch
        # (+200 ppm -> -200 ppm, 30 s each) using the actual V12 session,
        # the wall-clock stability tracker, and its long-horizon evaluator.
        # The 1800 s wall-clock run is left for local independent
        # re-verification by this line on the clean final commit; this test
        # does not claim it has been run here.
        diag, finalized = _accelerated_tracker_run(
            phases=[(0.0, 30.0, 200.0), (30.0, 60.0, -200.0)],
            total_ticks=6000,
            phase_for_tick=lambda tick: 0 if tick <= 3000 else 1,
            truth_for_tick=lambda tick: 200 if tick <= 3000 else -200,
        )
        controller = diag["adaptive"]
        self.assertEqual(len(finalized["phases"]), 2)
        self.assertEqual(len(finalized["stages"]), 10)
        self.assertEqual(
            sum(item["ticks"] for item in finalized["stages"]),
            6000,
        )
        self.assertEqual(
            sum(item["ticks"] for item in finalized["phases"]),
            6000,
        )
        for phase in finalized["phases"]:
            self.assertTrue(phase["converged_within_phase"])
            self.assertLessEqual(phase["convergence_ticks"], 800)
            self.assertLessEqual(
                phase["tail_estimate_error_ppm_max"], 30.0
            )
            self.assertTrue(phase["locked_last"])
            observed = phase["buffer"]["observed_samples"]
            self.assertGreaterEqual(observed["min"], 320 - 64)
            self.assertLessEqual(observed["max"], 320 + 64)
            tail_applied = phase["tail_applied_clock_correction"]
            self.assertFalse(tail_applied["snapshot_planned_ppm_used"])
            self.assertTrue(
                tail_applied["from_successful_v11_frames_only"]
            )
            self.assertGreaterEqual(
                tail_applied["mapped_output_samples_total"], 64000
            )
            truth = phase["true_ppm"]
            average = phase["tail_applied_average_ppm"]
            self.assertEqual(
                average > 0 if truth > 0 else average < 0, True
            )
            self.assertLessEqual(abs(average - truth), 30.0)
            self.assertLessEqual(
                abs(
                    phase["applied_average_ppm"] - truth
                ),
                30.0,
            )
        self.assertEqual(controller["rejection_events"], 0)
        self.assertEqual(controller["stall_events"], 0)
        self.assertEqual(controller["underrun_events"], 0)
        self.assertEqual(controller["out_of_range_events"], 0)
        self.assertGreaterEqual(controller["lock_events"], 1)
        self.assertEqual(diag["frames"]["underrun_frames_total"], 0)
        self.assertEqual(
            diag["input_accounting"]["overflow_rejections"], 0
        )
        acct = diag["input_accounting"]
        self.assertTrue(acct["sample_conservation_ok"])
        self.assertTrue(acct["byte_conservation_ok"])
        self.assertTrue(acct["output_sample_partition_ok"])
        self.assertTrue(acct["clock_accounting_ok"])
        self.assertTrue(diag["resampler"]["position_identity_ok"])
        totals = finalized["applied_correction_totals"]
        self.assertFalse(totals["cumulative_average_used_for_pass"])
        self.assertTrue(totals["phasewise_required"])
        long_horizon = _evaluate_adaptive_long_horizon(
            seconds=60.0,
            phases=finalized["phases"],
            controller=controller,
            buffer_diag=diag,
            window_ticks=400,
            convergence_tolerance_ppm=30.0,
            buffer_tolerance_samples=64,
            tail_window_ticks=500,
        )
        self.assertTrue(long_horizon["eligible"])
        self.assertTrue(long_horizon["metrics_ok"])
        self.assertTrue(long_horizon["claimed_verified"])
        self.assertEqual(long_horizon["reasons"], [])
        applied = long_horizon["applied_correction"]
        self.assertEqual(applied["status"], "verified")
        self.assertTrue(applied["passed"])
        self.assertTrue(applied["applicable"])
        self.assertTrue(applied["checked"])
        self.assertFalse(applied["uses_snapshot_planned_ppm"])
        self.assertFalse(applied["cumulative_average_used_for_pass"])
        self.assertTrue(applied["phasewise_required"])
        for item in applied["phases"]:
            self.assertTrue(item["passed"])
            self.assertTrue(item["direction_ok"])
            self.assertTrue(item["magnitude_ok"])

    def test_real_repeated_switch_and_zero_bias_applied_correction(self) -> None:
        repeated_phases = [
            (0.0, 15.0, 200.0),
            (15.0, 30.0, -200.0),
            (30.0, 45.0, 200.0),
            (45.0, 60.0, -200.0),
        ]
        repeated_truths = (200, -200, 200, -200)
        diag, finalized = _accelerated_tracker_run(
            phases=repeated_phases,
            total_ticks=6000,
            phase_for_tick=lambda tick: (tick - 1) // 1500,
            truth_for_tick=lambda tick: repeated_truths[
                (tick - 1) // 1500
            ],
        )
        controller = diag["adaptive"]
        self.assertEqual(len(finalized["phases"]), 4)
        self.assertEqual(len(finalized["stages"]), 8)
        self.assertEqual(
            sum(item["ticks"] for item in finalized["stages"]), 6000
        )
        self.assertEqual(
            sum(item["ticks"] for item in finalized["phases"]), 6000
        )
        for phase in finalized["phases"]:
            self.assertTrue(phase["converged_within_phase"])
            self.assertLessEqual(phase["convergence_ticks"], 800)
            self.assertLessEqual(
                phase["tail_estimate_error_ppm_max"], 30.0
            )
            self.assertTrue(phase["locked_last"])
            observed = phase["buffer"]["observed_samples"]
            self.assertGreaterEqual(observed["min"], 320 - 64)
            self.assertLessEqual(observed["max"], 320 + 64)
            truth = phase["true_ppm"]
            tail_applied = phase["tail_applied_clock_correction"]
            self.assertFalse(tail_applied["snapshot_planned_ppm_used"])
            self.assertGreaterEqual(
                tail_applied["mapped_output_samples_total"], 64000
            )
            average = phase["tail_applied_average_ppm"]
            self.assertEqual(
                average > 0 if truth > 0 else average < 0, True
            )
            self.assertLessEqual(abs(average - truth), 30.0)
            self.assertLessEqual(
                abs(phase["applied_average_ppm"] - truth), 60.0
            )
        self.assertEqual(controller["rejection_events"], 0)
        self.assertEqual(controller["stall_events"], 0)
        self.assertEqual(controller["underrun_events"], 0)
        self.assertEqual(controller["out_of_range_events"], 0)
        long_horizon = _evaluate_adaptive_long_horizon(
            seconds=60.0,
            phases=finalized["phases"],
            controller=controller,
            buffer_diag=diag,
            window_ticks=400,
            convergence_tolerance_ppm=30.0,
            buffer_tolerance_samples=64,
            tail_window_ticks=500,
        )
        self.assertTrue(long_horizon["eligible"])
        self.assertTrue(long_horizon["metrics_ok"])
        self.assertTrue(long_horizon["claimed_verified"])
        applied = long_horizon["applied_correction"]
        self.assertEqual(applied["status"], "verified")
        self.assertTrue(applied["passed"])
        self.assertFalse(applied["cumulative_average_used_for_pass"])
        self.assertTrue(applied["phasewise_required"])
        self.assertEqual(
            applied["opposite_sign_truth_phase_values"],
            [200, -200, 200, -200],
        )
        for item in applied["phases"]:
            self.assertTrue(item["passed"])
            self.assertTrue(item["direction_ok"])
            self.assertTrue(item["magnitude_ok"])
        totals = finalized["applied_correction_totals"]
        self.assertFalse(totals["cumulative_average_used_for_pass"])
        self.assertTrue(totals["phasewise_required"])
        self.assertLess(abs(totals["average_applied_ppm"]), 30.0)

        # Real zero-truth accelerated run: zero correction is allowed and
        # actually verified from applied frame accounting.
        zero_diag, zero_finalized = _accelerated_tracker_run(
            phases=[(0.0, 12.0, 0.0)],
            total_ticks=1200,
            phase_for_tick=lambda tick: 0,
            truth_for_tick=lambda tick: 0,
        )
        zero_phase = zero_finalized["phases"][0]
        self.assertEqual(zero_phase["true_ppm"], 0)
        self.assertGreaterEqual(
            zero_phase["tail_applied_clock_correction"][
                "mapped_output_samples_total"
            ],
            64000,
        )
        self.assertLessEqual(
            abs(zero_phase["tail_applied_average_ppm"]), 30.0
        )
        zero_long = _evaluate_adaptive_long_horizon(
            seconds=60.0,
            phases=zero_finalized["phases"],
            controller=zero_diag["adaptive"],
            buffer_diag=zero_diag,
            window_ticks=400,
            convergence_tolerance_ppm=30.0,
            buffer_tolerance_samples=64,
            tail_window_ticks=500,
        )
        self.assertTrue(zero_long["metrics_ok"])
        self.assertTrue(zero_long["claimed_verified"])
        zero_applied = zero_long["applied_correction"]
        self.assertEqual(zero_applied["status"], "verified")
        self.assertTrue(zero_applied["passed"])
        self.assertEqual(
            zero_applied["phases"][0]["classification"], "zero"
        )
        self.assertTrue(zero_applied["phases"][0]["direction_ok"])
        self.assertTrue(zero_applied["phases"][0]["magnitude_ok"])

    def test_applied_correction_negative_simulation_and_pass_conditions(self) -> None:
        controller_ok = {
            "lock_events": 1,
            "out_of_range": False,
            "out_of_range_events": 0,
            "rejection_events": 0,
            "stall_events": 0,
            "underrun_events": 0,
            "buffer_control_updates": 100,
        }
        buffer_ok = {
            "input_accounting": {
                "overflow_rejections": 0,
                "dropped_queued_samples_total": 0,
            },
            "frames": {"underrun_frames_total": 0},
        }
        frozen_phase = _synthetic_long_phase(
            truth_ppm=200, tail_correction_scaled=0
        )
        frozen_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[frozen_phase],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(frozen_assessment["status"], "failed")
        self.assertFalse(frozen_assessment["passed"])
        self.assertFalse(frozen_assessment["phases"][0]["direction_ok"])
        self.assertFalse(frozen_assessment["phases"][0]["magnitude_ok"])
        self.assertEqual(
            frozen_assessment["phases"][0]["reason"],
            "applied_correction_direction_failed",
        )
        frozen_long = _evaluate_adaptive_long_horizon(
            seconds=1800.0,
            phases=[frozen_phase],
            controller=controller_ok,
            buffer_diag=buffer_ok,
            window_ticks=400,
            convergence_tolerance_ppm=30.0,
            buffer_tolerance_samples=64,
            tail_window_ticks=500,
        )
        self.assertFalse(frozen_long["metrics_ok"])
        self.assertFalse(frozen_long["claimed_verified"])
        self.assertIn("applied_correction_failed", frozen_long["reasons"])
        reversed_phase = _synthetic_long_phase(
            truth_ppm=200, tail_correction_scaled=-200 * 80000
        )
        reversed_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[reversed_phase],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(reversed_assessment["status"], "failed")
        self.assertFalse(reversed_assessment["phases"][0]["direction_ok"])
        low_phase = _synthetic_long_phase(
            truth_ppm=200, tail_correction_scaled=100 * 80000
        )
        low_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[low_phase],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(low_assessment["status"], "failed")
        self.assertTrue(low_assessment["phases"][0]["direction_ok"])
        self.assertFalse(low_assessment["phases"][0]["magnitude_ok"])
        zero_phase = _synthetic_long_phase(
            truth_ppm=0, tail_correction_scaled=0
        )
        zero_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[zero_phase],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(zero_assessment["status"], "verified")
        self.assertTrue(zero_assessment["passed"])
        zero_bad = _synthetic_long_phase(
            truth_ppm=0, tail_correction_scaled=100 * 80000
        )
        zero_bad_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[zero_bad],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(zero_bad_assessment["status"], "failed")
        # Opposite-sign phases that individually pass are not rejected for a
        # near-zero cumulative average; mutating one phase fails phasewise.
        plus = _synthetic_long_phase(
            truth_ppm=200,
            tail_correction_scaled=200 * 80000,
            phase_index=0,
        )
        minus = _synthetic_long_phase(
            truth_ppm=-200,
            tail_correction_scaled=-200 * 80000,
            phase_index=1,
        )
        cancel_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[plus, minus],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(cancel_assessment["status"], "verified")
        self.assertFalse(cancel_assessment["cumulative_average_used_for_pass"])
        self.assertTrue(cancel_assessment["phasewise_required"])
        broken_minus = _synthetic_long_phase(
            truth_ppm=-200,
            tail_correction_scaled=0,
            phase_index=1,
        )
        broken_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[plus, broken_minus],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(broken_assessment["status"], "failed")
        self.assertTrue(broken_assessment["phases"][0]["passed"])
        self.assertFalse(broken_assessment["phases"][1]["passed"])
        below_distinguishable = _synthetic_long_phase(
            truth_ppm=10, tail_correction_scaled=10 * 80000
        )
        below_assessment = _evaluate_applied_correction(
            seconds=1800.0,
            phases=[below_distinguishable],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(below_assessment["status"], "not_applicable")
        self.assertEqual(
            below_assessment["phases"][0]["reason"],
            "truth_below_distinguishable_threshold",
        )
        short_assessment = _evaluate_applied_correction(
            seconds=2.0,
            phases=[plus],
            window_ticks=400,
            tail_window_ticks=500,
        )
        self.assertEqual(short_assessment["status"], "not_applicable")
        self.assertTrue(short_assessment["short_run_no_claim"])
        self.assertIsNone(short_assessment["passed"])

        # _pass_conditions adaptive correction_observed uses real assessment
        # status (not position_identity_ok); default V11 fixed behavior holds.
        verified_pass = _pass_conditions(
            **_pass_conditions_fixture(),
            adaptive_clock=True,
            adaptive_correction=cancel_assessment,
        )
        self.assertIs(
            verified_pass["correction_observed"], True
        )
        failed_pass = _pass_conditions(
            **_pass_conditions_fixture(),
            adaptive_clock=True,
            adaptive_correction=frozen_assessment,
        )
        self.assertIs(failed_pass["correction_observed"], False)
        na_pass = _pass_conditions(
            **_pass_conditions_fixture(),
            adaptive_clock=True,
            adaptive_correction=short_assessment,
        )
        self.assertIsNone(na_pass["correction_observed"])
        fixed_pass = _pass_conditions(
            **_pass_conditions_fixture(input_clock_ppm=200),
            adaptive_clock=False,
        )
        self.assertIs(fixed_pass["correction_observed"], True)
        fixed_fixture = _pass_conditions_fixture(input_clock_ppm=200)
        fixed_fixture["buffer_before_close"]["resampler"][
            "correction_scaled"
        ] = 0
        fixed_fixture["buffer_before_close"]["resampler"][
            "correction_direction"
        ] = "none"
        fixed_zero = _pass_conditions(
            **fixed_fixture, adaptive_clock=False
        )
        self.assertIs(fixed_zero["correction_observed"], False)

    def test_readme_v12_example_runs_offline_and_closes(self) -> None:
        readme = Path(__file__).with_name("README.md").read_text(
            encoding="utf-8"
        )
        marker = (
            "## 17. V12 自适应采样时钟偏差估计与动态缓冲控制"
            "（在 V11 上 opt-in）"
        )
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
        start = section.index("```python")
        start = section.index("\n", start) + 1
        end = section.index("```", start)
        code = section[start:end]
        namespace = {"__name__": "__readme_v12_example__"}
        exec(compile(code, "README.md#v12", "exec"), namespace)
        session = namespace.get("session")
        self.assertIsNotNone(session)
        self.assertTrue(session.closed)
        self.assertEqual(session.diagnostics()["close_errors"], 0)
        self.assertIsInstance(namespace.get("events"), list)
        adaptive_summary = namespace.get("adaptive_summary")
        buffer_summary = namespace.get("buffer_summary")
        self.assertIsInstance(adaptive_summary, dict)
        self.assertTrue(adaptive_summary["enabled"])
        self.assertGreaterEqual(adaptive_summary["lock_events"], 1)
        self.assertLessEqual(
            abs(adaptive_summary["estimate_ppm"] - 200.0), 30.0
        )
        self.assertIsInstance(buffer_summary, dict)
        self.assertTrue(
            buffer_summary["resampler"]["position_identity_ok"]
        )
        self.assertTrue(
            buffer_summary["input_accounting"]["sample_conservation_ok"]
        )
        self.assertTrue(
            buffer_summary["input_accounting"]["byte_conservation_ok"]
        )
        self.assertTrue(
            buffer_summary["input_accounting"]["clock_accounting_ok"]
        )


if __name__ == "__main__":
    unittest.main()
