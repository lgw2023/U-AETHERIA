"""V08 lip refinement, timeline/fixture adapters, CLI and native offline tests."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import unittest
from unittest import mock

from lip_scene import (
    LipSceneError,
    PausableDeterministicSilentSink,
    compute_stream_metrics,
    default_synthetic_stream_pcm,
    run_native_lipsync_stream,
    run_python_lipsync_stream,
    run_synthetic_lip_regression,
    sample_timeline_dict,
    tone_pcm_frames,
    validate_fixture_with_coordinator_js,
    wav_bytes_24k_mono,
)
from lip_timeline import (
    AvatarLipTimelineAdapter,
    LipSyncProcessor,
    LipTimelineError,
    V08_FIXTURE_SCHEMA,
    V08_METRICS_SCHEMA,
    V08_TIMELINE_SCHEMA,
    frame_playback_ms,
    resample_fixture_frames,
    sample_fixture_at,
    validate_avatar_lip_fixture,
)
from native_audio import (
    DEFAULT_HELPER_PATH,
    MacOSNativeAudioOutput,
    NativeAudioUnavailableError,
)
from native_scene import load_pcm16_wav_24k_readonly
from simulated_transport import SimulatedTransport
from voice_engine import (
    DeterministicSilentSink,
    LipSyncCue,
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
    pcm_rms_and_openness,
)

VOICE_DIR = Path(__file__).resolve().parent
BUILD_DIR = VOICE_DIR / ".build_v06"
NODE = shutil.which("node")
COORDINATOR_JS = VOICE_DIR.parent / "avatar" / "web" / "coordinator.js"
EXAMPLE_JS = VOICE_DIR / "avatar_lip_example.js"
CHECKED_WAV_DIR = BUILD_DIR / "v07-checked-wav"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _cue_for(pid: int, seq: int, start: int, end: int, pcm: bytes, turn: str = "turn"):
    rms, op = pcm_rms_and_openness(pcm)
    return LipSyncCue(pid, turn, seq, "audio", start, end, op, rms, None)


def _interrupt_fixture() -> dict:
    proc = LipSyncProcessor(
        enabled=True,
        voice_enabled=True,
        lip_capable=True,
        scope_id="fixture-test",
        character_id="synthetic",
    )
    proc.begin_playback(1, "interrupt-turn", origin_ms=0)
    tone = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
    for k in range(10):
        chunk = tone[k * 480 : k * 480 + 480]
        proc.observe_cue(
            _cue_for(1, k, k * 10, k * 10 + 10, chunk, turn="interrupt-turn"),
            pcm=chunk,
            frames=240,
            sample_rate=24000,
        )
    r = proc.observe_cue(
        LipSyncCue(1, "interrupt-turn", None, "reset", 100, 100, 0.0, 0.0, "interrupted")
    )
    assert r.accepted
    return proc.export_fixture(fps=30)


class LipSignalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.regression = run_synthetic_lip_regression()

    def test_regression_gates_and_objective_metrics(self):
        r = self.regression
        self.assertTrue(r["passed"], msg={k: v for k, v in r["gates"].items() if not v})
        self.assertEqual(V08_METRICS_SCHEMA, r["schema"])
        onset = r["onset_release"]
        self.assertGreater(onset["steady_openness"], 0.5)
        self.assertLessEqual(onset["attack_10_ms"], 10.0)
        self.assertLessEqual(onset["attack_90_ms"], 30.0)
        self.assertLessEqual(onset["release_to_10_ms"], 120.0)
        self.assertLessEqual(onset["closure_ms"], 210.0)
        self.assertGreater(onset["retained_at_release_plus_20ms"], 0.2)
        self.assertLessEqual(onset["steady_jitter_10ms_max_delta"], 0.01)
        self.assertEqual(onset["sustained_silence_max"], 0.0)
        self.assertEqual(r["noise_underrun"]["noise_max_openness"], 0.0)
        self.assertEqual(r["noise_underrun"]["noise_false_open_samples"], 0)
        self.assertEqual(r["noise_underrun"]["underrun_max_openness"], 0.0)
        dyn = r["dynamics"]
        self.assertGreater(dyn["loud_mean"], dyn["medium_mean"])
        self.assertGreater(dyn["medium_mean"], dyn["soft_mean"])
        self.assertGreaterEqual(dyn["loud_over_medium"], 1.5)
        self.assertGreaterEqual(dyn["medium_over_soft"], 1.5)
        self.assertFalse(dyn["all_zero"])
        self.assertEqual(dyn["final_silence_max"], 0.0)
        chunk = r["engine_chunking"]
        self.assertTrue(chunk["chunk_invariant"])
        self.assertTrue(chunk["block_invariant"])
        self.assertEqual(chunk["block10_consumed_frames"], 250)
        self.assertEqual(chunk["block20_consumed_frames"], 250)
        self.assertEqual(chunk["block10_engine_ms"], 20)
        self.assertEqual(chunk["block20_engine_ms"], 20)
        self.assertLessEqual(chunk["chunk_size_diff_max"], 1e-6)
        self.assertLessEqual(chunk["block_size_diff_max"], 1e-6)
        pause = r["pause_underrun_engine"]
        self.assertEqual(pause["pause_consumed_frames"], 7200)
        self.assertEqual(pause["pause_engine_now_ms"], 550)
        self.assertEqual(pause["pause_max_last_40ms"], 0.0)
        self.assertEqual(pause["pause_final_openness"], 0.0)
        self.assertGreater(pause["resume_max_openness"], 0.5)
        self.assertEqual(pause["underrun_initial_zero"], 0.0)
        self.assertGreater(pause["underrun_first_max"], 0.5)
        self.assertEqual(pause["underrun_gap_end_zero"], 0.0)
        self.assertTrue(pause["underrun_completed"])
        life = r["lifecycle"]
        self.assertTrue(life["disabled_zero"])
        self.assertTrue(life["voice_disabled_zero"])
        self.assertTrue(life["lip_unsupported_zero"])
        self.assertTrue(life["switch_zero"])
        self.assertTrue(life["switch_active_false"])
        self.assertTrue(life["old_cue_rejected_after_switch"])
        self.assertTrue(life["old_cue_rejected_after_capable"])
        self.assertTrue(life["revoke_zero"])
        self.assertTrue(life["revoked_old_rejected"])
        self.assertTrue(life["stale_after_restart_rejected"])
        self.assertTrue(life["restart_new_playback_accepted"])
        self.assertTrue(life["close_zero_released"])
        self.assertTrue(life["after_close_rejected"])
        self.assertTrue(life["duplicate_rejected"])
        self.assertTrue(life["stale_old_reset_does_not_zero_new"])
        self.assertEqual(life["text_only_max_openness"], 0.0)
        self.assertEqual(life["text_only_current"], 0.0)
        self.assertEqual(life["text_only_final"], 0.0)
        cross = r["cross_turn"]
        self.assertTrue(cross["playback_ids_differ"])
        self.assertTrue(cross["reused_turn_id"])
        self.assertEqual(cross["after_interrupt_openness"], 0.0)
        self.assertEqual(cross["new_timeline_playback_id"], cross["second_playback_id"])
        self.assertTrue(0.2 < cross["new_timeline_max"] < 0.7)
        self.assertEqual(cross["new_final_openness"], 0.0)
        fx = r["fixture_display"]
        self.assertTrue(fx["fixture_validation_rejects_empty_id"])
        self.assertEqual(fx["fixture30"]["fps"], 30)
        self.assertEqual(fx["fixture60"]["fps"], 60)
        self.assertGreater(fx["fixture60"]["point_count"], fx["fixture30"]["point_count"])
        self.assertAlmostEqual(fx["fixture30"]["last_minus_duration_ms"], 0.0, places=6)
        self.assertAlmostEqual(fx["fixture60"]["last_minus_duration_ms"], 0.0, places=6)
        self.assertEqual(fx["fixture30"]["last_value"], 0.0)
        self.assertFalse(fx["fixture30"]["dense_100hz_points"])
        self.assertFalse(fx["fixture60"]["dense_100hz_points"])
        self.assertLessEqual(fx["fixture30"]["frame_clock_max_rounding_error_ms"], 1e-6)
        self.assertLessEqual(fx["fixture60"]["frame_clock_max_rounding_error_ms"], 1e-6)

    def test_default_disabled_and_capability_gating_never_fakes_mouth(self):
        tone = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        cue = _cue_for(1, 0, 0, 100, tone)
        for proc in (
            LipSyncProcessor(),
            LipSyncProcessor(enabled=True),
            LipSyncProcessor(enabled=True, voice_enabled=True),
            LipSyncProcessor(enabled=True, lip_capable=True),
            LipSyncProcessor(voice_enabled=True, lip_capable=True),
        ):
            result = proc.observe_cue(cue, pcm=tone, frames=2400, sample_rate=24000)
            self.assertFalse(result.accepted)
            self.assertEqual(proc.current_openness, 0.0)
            self.assertFalse(proc.active)
            self.assertEqual(proc.timeline_points, [])

    def test_queued_audio_not_consumed_does_not_open_until_actual_playback(self):
        pcm = tone_pcm_frames(4800, amplitude=0.5, freq_hz=440.0)
        sink = DeterministicSilentSink(PcmFormat(sample_rate=24000))
        proc = LipSyncProcessor(
            enabled=True,
            voice_enabled=True,
            lip_capable=True,
            scope_id="queue-gate",
            character_id="synthetic",
        )
        tr = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, fmt: pcm,
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            tr,
            sink,
            block_ms=10,
            lip_sync_processor=proc,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.start_turn(
            "queued-text", [SegmentSpec(0, "排队文字/音频不应摆嘴", "qseg")]
        )
        tr.deliver_all()  # queued in transport, not consumed by sink yet
        self.assertEqual(proc.current_openness, 0.0)
        self.assertTrue(all(v == 0.0 for _, v in proc.timeline_points))
        engine.advance(10)
        self.assertGreater(proc.current_openness, 0.1)
        self.assertEqual(proc.playback_id, handle.playback_id)
        engine.close()
        proc.close()
        self.assertEqual(proc.current_openness, 0.0)
        self.assertTrue(proc.closed)

    def test_bounded_timeline_and_window_resources(self):
        proc = LipSyncProcessor(
            enabled=True,
            voice_enabled=True,
            lip_capable=True,
            scope_id="bounded",
            character_id="synthetic",
            timeline_resolution_ms=2.0,
            max_timeline_points=64,
        )
        proc.begin_playback(1, "bounded-turn", origin_ms=0)
        pcm = tone_pcm_frames(24000, amplitude=0.4, freq_hz=440.0)  # 1 s
        for k in range(100):
            chunk = pcm[k * 480 : k * 480 + 480]
            proc.observe_cue(
                _cue_for(1, k, k * 10, k * 10 + 10, chunk, turn="bounded-turn"),
                pcm=chunk,
                frames=240,
                sample_rate=24000,
            )
        diag = proc.diagnostics()
        self.assertLessEqual(diag["timeline_points"], 64)
        self.assertLessEqual(diag["raw_points"], 64)
        self.assertGreater(diag["timeline_truncated_count"], 0)
        self.assertLessEqual(
            diag["window_frames_live"], diag["frames_window"]
        )
        self.assertLessEqual(diag["frames_window"], 240)
        proc.close()
        self.assertEqual(proc.diagnostics()["window_frames_live"], 0)
        self.assertEqual(proc.current_openness, 0.0)
        self.assertEqual(proc.diagnostics()["timeline_points"], 64)

    def test_terminal_reset_reasons_all_release_and_zero(self):
        for reason in (
            "completed",
            "interrupted",
            "cancelled",
            "failed",
            "superseded",
            "user_cancel",
        ):
            proc = LipSyncProcessor(
                enabled=True,
                voice_enabled=True,
                lip_capable=True,
                scope_id="reason",
                character_id="synthetic",
            )
            proc.begin_playback(1, "t", origin_ms=0)
            pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
            proc.observe_cue(
                _cue_for(1, 0, 0, 100, pcm, turn="t"),
                pcm=pcm,
                frames=2400,
                sample_rate=24000,
            )
            self.assertGreater(proc.current_openness, 0.5)
            res = proc.observe_cue(
                LipSyncCue(1, "t", None, "reset", 100, 100, 0.0, 0.0, reason)
            )
            self.assertTrue(res.accepted)
            self.assertEqual(proc.current_openness, 0.0)
            self.assertFalse(proc.active)
            self.assertEqual(proc.sample_at(100), 0.0)
            self.assertTrue(proc.breakpoints)
            # Late old audio/underrun/reset can never revive.
            late = proc.observe_cue(
                _cue_for(1, 1, 100, 110, pcm[:480], turn="t"),
                pcm=pcm[:480],
                frames=240,
                sample_rate=24000,
            )
            self.assertFalse(late.accepted)
            self.assertEqual(proc.current_openness, 0.0)

    def test_direct_contiguous_pcm_chunk_invariance(self):
        pcm = tone_pcm_frames(240, amplitude=0.5, freq_hz=440.0)

        def run(chunks):
            proc = LipSyncProcessor(
                enabled=True, voice_enabled=True, lip_capable=True,
                scope_id="direct-chunk", character_id="synthetic",
            )
            proc.begin_playback(1, "t", origin_ms=0)
            for seq, (start, end, data) in enumerate(chunks):
                proc.observe_cue(
                    _cue_for(1, seq, start, end, data, turn="t"),
                    pcm=data,
                    frames=len(data) // 2,
                    sample_rate=24000,
                )
            proc.observe_cue(
                LipSyncCue(1, "t", None, "reset", 10, 10, 0.0, 0.0, "completed")
            )
            return proc.timeline_points, proc.raw_timeline_points

        one = run([(0, 10, pcm)])
        two = run([(0, 5, pcm[:240]), (5, 10, pcm[240:])])
        four = run([
            (0, 3, pcm[:144]),
            (3, 5, pcm[144:240]),
            (5, 8, pcm[240:384]),
            (8, 10, pcm[384:]),
        ])
        self.assertEqual(one[0], two[0])
        self.assertEqual(one[0], four[0])
        self.assertEqual(one[1], two[1])
        self.assertEqual(one[1], four[1])
        self.assertGreater(max(v for _, v in one[0]), 0.1)

    def test_scope_isolation_stale_order_duplicate_and_character_switch(self):
        pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        p_a = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True, scope_id="scope-a",
            character_id="char-a",
        )
        p_b = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True, scope_id="scope-b",
            character_id="char-b",
        )
        p_a.begin_playback(7, "shared-turn", origin_ms=0)
        p_b.begin_playback(7, "shared-turn", origin_ms=0)
        p_a.observe_cue(_cue_for(7, 0, 0, 100, pcm, turn="shared-turn"), pcm=pcm, frames=2400, sample_rate=24000)
        p_b.observe_cue(_cue_for(7, 0, 0, 100, pcm, turn="shared-turn"), pcm=pcm, frames=2400, sample_rate=24000)
        self.assertGreater(p_a.current_openness, 0.5)
        self.assertGreater(p_b.current_openness, 0.5)
        p_a.revoke("scope-a-revoked")
        self.assertEqual(p_a.current_openness, 0.0)
        self.assertGreater(p_b.current_openness, 0.5)
        self.assertEqual(p_a.export_timeline()["scope_id"], "scope-a")
        self.assertEqual(p_b.export_timeline()["scope_id"], "scope-b")
        # Duplicate, stale out-of-order, and old reset cues do not alter state.
        self.assertFalse(
            p_b.observe_cue(_cue_for(7, 0, 0, 100, pcm, turn="shared-turn"), pcm=pcm, frames=2400, sample_rate=24000).accepted
        )
        self.assertFalse(
            p_b.observe_cue(_cue_for(7, 1, 50, 60, pcm[:480], turn="shared-turn"), pcm=pcm[:480], frames=240, sample_rate=24000).accepted
        )
        before = p_b.current_openness
        self.assertFalse(
            p_b.observe_cue(
                LipSyncCue(99, "old", None, "reset", 100, 100, 0.0, 0.0, "interrupted")
            ).accepted
        )
        self.assertEqual(p_b.current_openness, before)
        # Character switch with unsupported capability releases immediately.
        p_b.set_character("char-b2", lip_capable=False)
        self.assertEqual(p_b.current_openness, 0.0)
        self.assertFalse(p_b.active)
        self.assertGreaterEqual(p_b.scope_generation, 2)
        old_after = p_b.observe_cue(
            _cue_for(7, 2, 100, 110, pcm[:480], turn="shared-turn"), pcm=pcm[:480], frames=240, sample_rate=24000
        )
        self.assertFalse(old_after.accepted)

    def test_restart_clears_frames_and_reused_ids_need_fresh_binding(self):
        pcm = tone_pcm_frames(1200, amplitude=0.5, freq_hz=440.0)
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True, scope_id="s1",
            character_id="synthetic",
        )
        proc.begin_playback(1, "business-id", origin_ms=0)
        proc.observe_cue(_cue_for(1, 0, 0, 50, pcm, turn="business-id"), pcm=pcm, frames=1200, sample_rate=24000)
        self.assertGreater(proc.current_openness, 0.5)
        old_cue = _cue_for(1, 1, 50, 60, pcm[:480], turn="business-id")
        proc.restart(scope_id="s2", character_id="synthetic", lip_capable=True)
        self.assertEqual(proc.current_openness, 0.0)
        self.assertFalse(proc.active)
        self.assertEqual(proc.timeline_points, [])
        self.assertGreaterEqual(proc.scope_generation, 2)
        # Old cue before explicit new binding is rejected.
        self.assertFalse(proc.observe_cue(old_cue, pcm=pcm[:480], frames=240, sample_rate=24000).accepted)
        # Reusing both business turn_id and playback_id after explicit bind is fresh.
        proc.begin_playback(1, "business-id", origin_ms=500)
        self.assertTrue(
            proc.observe_cue(
                _cue_for(1, 1, 500, 505, pcm[:240], turn="business-id"),
                pcm=pcm[:240],
                frames=120,
                sample_rate=24000,
            ).accepted
        )
        self.assertEqual(proc.playback_id, 1)
        tl = proc.export_timeline()
        self.assertEqual(tl["playback_id"], 1)
        self.assertGreaterEqual(tl["playback_origin_ms"], 500.0)
        proc.close()

    def test_cue_only_fallback_and_invalid_inputs(self):
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True, scope_id="fallback",
            character_id="synthetic",
        )
        proc.begin_playback(1, "t", origin_ms=0)
        cue = LipSyncCue(1, "t", 0, "audio", 0, 100, 0.5, 0.5, None)
        res = proc.observe_cue(cue)  # no raw PCM: fallback path
        self.assertTrue(res.accepted)
        self.assertGreater(proc.sample_at(90), 0.3)
        self.assertFalse(
            proc.observe_cue(
                cue, pcm=b"\x00\x00" * 120, frames=120, sample_rate=16000
            ).accepted
        )
        self.assertFalse(
            proc.observe_cue(
                _cue_for(1, 2, 100, 110, b"\x01\x02", turn="t"),
                pcm=b"\x01\x02\x03",
                frames=1,
                sample_rate=24000,
            ).accepted
        )
        with self.assertRaises(LipTimelineError):
            proc.observe_cue("not-a-cue")
        proc.close()
        proc.close()  # idempotent
        self.assertTrue(proc.closed)
        with self.assertRaises(TypeError):
            LipSyncProcessor(enabled=1)  # type: ignore[arg-type]
        with self.assertRaises(LipTimelineError):
            LipSyncProcessor(enabled=True, voice_enabled=True, lip_capable=True, sample_rate=0)

    def test_engine_rejects_invalid_processor_and_default_engine_still_compatible(self):
        sink = DeterministicSilentSink(PcmFormat(sample_rate=24000))
        tr = SimulatedTransport(audio_factory=lambda segment, fmt: tone_pcm_frames(2400, amplitude=0.3, freq_hz=440.0))
        with self.assertRaises(TypeError):
            PlaybackEngine(tr, sink, lip_sync_processor=object())
        # Default engine remains V01-compatible and has no V08 processor state.
        engine = PlaybackEngine(tr, sink)
        handle = engine.start_turn("v01", [SegmentSpec(0, "text", "s")])
        tr.deliver_all()
        for _ in range(40):
            if engine.active_handle is None:
                break
            engine.advance(10)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(engine.current_mouth, 0.0)
        self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
        engine.close()

    def test_explicit_binding_turn_and_binding_generation_reset_rules(self):
        pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="strict", character_id="synthetic",
        )
        # Never auto-bind on an unfamiliar playback_id.
        result = proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="turn-a"),
            pcm=pcm, frames=2400, sample_rate=24000,
        )
        self.assertFalse(result.accepted)
        self.assertIn(result.reason, ("not_bound", "awaiting_new_binding"))
        self.assertIsNone(proc.playback_id)
        self.assertEqual(proc.timeline_points, [])
        self.assertEqual(proc.current_openness, 0.0)
        # Explicit bind is required even when all gates are enabled.
        self.assertTrue(proc.begin_playback(1, "turn-a", origin_ms=0))
        token1 = proc.binding_generation
        self.assertGreater(token1, 0)
        # Wrong turn_id rejected for audio and reset, without mutation.
        wrong_turn = proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="turn-b"),
            pcm=pcm, frames=2400, sample_rate=24000,
        )
        self.assertFalse(wrong_turn.accepted)
        self.assertEqual(wrong_turn.reason, "turn_id_mismatch")
        wrong_reset_turn = proc.observe_cue(
            LipSyncCue(1, "turn-b", None, "reset", 0, 0, 0.0, 0.0, "interrupted"),
            binding_generation=token1,
        )
        self.assertFalse(wrong_reset_turn.accepted)
        self.assertEqual(wrong_reset_turn.reason, "turn_id_mismatch")
        self.assertTrue(proc.active)
        # Correct token + turn opens the mouth.
        ok = proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="turn-a"),
            pcm=pcm, frames=2400, sample_rate=24000,
            binding_generation=token1,
        )
        self.assertTrue(ok.accepted)
        self.assertGreater(proc.current_openness, 0.5)
        # Wrong binding generation rejected.
        bad_token = proc.observe_cue(
            _cue_for(1, 1, 100, 110, pcm[:480], turn="turn-a"),
            pcm=pcm[:480], frames=240, sample_rate=24000,
            binding_generation=token1 + 7,
        )
        self.assertFalse(bad_token.accepted)
        self.assertEqual(bad_token.reason, "binding_generation_mismatch")
        self.assertTrue(proc.active)
        self.assertGreater(proc.current_openness, 0.5)
        # No-token direct reset must match the current playback clock.
        wrong_time_reset = proc.observe_cue(
            LipSyncCue(1, "turn-a", None, "reset", 500, 500, 0.0, 0.0, "interrupted")
        )
        self.assertFalse(wrong_time_reset.accepted)
        self.assertEqual(wrong_time_reset.reason, "reset_time_mismatch")
        self.assertTrue(proc.active)
        self.assertGreater(proc.current_openness, 0.5)
        accepted_reset = proc.observe_cue(
            LipSyncCue(1, "turn-a", None, "reset", 100, 100, 0.0, 0.0, "completed"),
            binding_generation=token1,
        )
        self.assertTrue(accepted_reset.accepted)
        self.assertEqual(proc.current_openness, 0.0)
        self.assertFalse(proc.active)
        self.assertFalse(proc.binding_valid)
        # Duplicate / old cues cannot revive after terminal reset.
        self.assertFalse(
            proc.observe_cue(
                _cue_for(1, 0, 100, 110, pcm[:480], turn="turn-a"),
                pcm=pcm[:480], frames=240, sample_rate=24000,
                binding_generation=token1,
            ).accepted
        )
        self.assertFalse(
            proc.observe_cue(
                LipSyncCue(1, "turn-a", None, "reset", 100, 100, 0.0, 0.0, "completed"),
                binding_generation=token1,
            ).accepted
        )
        self.assertEqual(proc.current_openness, 0.0)

    def test_restart_same_ids_old_token_audio_and_reset_cannot_pollute_new_round(self):
        pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="reuse-old", character_id="char-old",
        )
        proc.begin_playback(1, "same-turn", origin_ms=0)
        token1 = proc.binding_generation
        ok = proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="same-turn"),
            pcm=pcm, frames=2400, sample_rate=24000,
            binding_generation=token1,
        )
        self.assertTrue(ok.accepted)
        self.assertGreater(proc.current_openness, 0.5)
        proc.restart(
            scope_id="reuse-new", character_id="char-new",
            lip_capable=True, voice_enabled=True,
        )
        self.assertEqual(proc.timeline_points, [])
        self.assertFalse(proc.binding_valid)
        self.assertFalse(
            proc.observe_cue(
                _cue_for(1, 0, 0, 100, pcm, turn="same-turn"),
                pcm=pcm, frames=2400, sample_rate=24000,
                binding_generation=token1,
            ).accepted
        )
        # Explicit bind with identical playback_id/turn_id gets a new token.
        proc.begin_playback(1, "same-turn", origin_ms=0)
        token2 = proc.binding_generation
        self.assertGreater(token2, token1)
        old_audio = proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="same-turn"),
            pcm=pcm, frames=2400, sample_rate=24000,
            binding_generation=token1,
        )
        self.assertFalse(old_audio.accepted)
        self.assertEqual(old_audio.reason, "binding_generation_mismatch")
        new_audio = proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="same-turn"),
            pcm=pcm, frames=2400, sample_rate=24000,
            binding_generation=token2,
        )
        self.assertTrue(new_audio.accepted)
        self.assertGreater(proc.current_openness, 0.5)
        # Old reset with same IDs/turn/time token is rejected and never zeros new.
        old_reset = proc.observe_cue(
            LipSyncCue(1, "same-turn", None, "reset", 100, 100, 0.0, 0.0, "interrupted"),
            binding_generation=token1,
        )
        self.assertFalse(old_reset.accepted)
        self.assertEqual(old_reset.reason, "binding_generation_mismatch")
        self.assertTrue(proc.active)
        self.assertGreater(proc.current_openness, 0.5)
        # Old no-token reset with stale time also rejected by timing check.
        old_time_reset = proc.observe_cue(
            LipSyncCue(1, "same-turn", None, "reset", 50, 50, 0.0, 0.0, "interrupted")
        )
        self.assertFalse(old_time_reset.accepted)
        self.assertEqual(old_time_reset.reason, "reset_time_mismatch")
        self.assertTrue(proc.active)
        self.assertGreater(proc.current_openness, 0.5)
        # New token reset still works.
        new_reset = proc.observe_cue(
            LipSyncCue(1, "same-turn", None, "reset", 100, 100, 0.0, 0.0, "completed"),
            binding_generation=token2,
        )
        self.assertTrue(new_reset.accepted)
        self.assertEqual(proc.current_openness, 0.0)
        self.assertFalse(proc.active)
        self.assertEqual(proc.export_timeline()["playback_id"], 1)

    def test_character_switch_and_ineligible_new_round_never_export_old_data(self):
        pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="scope-a", character_id="char-a",
        )
        proc.begin_playback(1, "turn-a", origin_ms=0)
        token1 = proc.binding_generation
        proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="turn-a"),
            pcm=pcm, frames=2400, sample_rate=24000,
            binding_generation=token1,
        )
        self.assertGreater(proc.current_openness, 0.5)
        self.assertGreater(len(proc.timeline_points), 10)
        proc.set_character("char-b", lip_capable=False)
        self.assertFalse(proc.active)
        self.assertEqual(proc.current_openness, 0.0)
        self.assertEqual(proc.timeline_points, [])
        self.assertIsNone(proc.playback_id)
        self.assertIsNone(proc.turn_id)
        self.assertFalse(proc.binding_valid)
        with self.assertRaises(LipTimelineError) as cm:
            proc.export_timeline()
        self.assertEqual(cm.exception.code, "invalid_playback_id")
        self.assertFalse(
            proc.observe_cue(
                _cue_for(1, 0, 0, 100, pcm, turn="turn-a"),
                pcm=pcm, frames=2400, sample_rate=24000,
                binding_generation=token1,
            ).accepted
        )
        self.assertFalse(
            proc.observe_cue(
                LipSyncCue(1, "turn-a", None, "reset", 100, 100, 0.0, 0.0, "interrupted"),
                binding_generation=token1,
            ).accepted
        )
        # Ineligible new round binds metadata and clears old timeline, all zero.
        self.assertFalse(proc.on_playback_started(3, "turn-b", clock_ms=1000))
        self.assertEqual(proc.playback_id, 3)
        self.assertEqual(proc.turn_id, "turn-b")
        token3 = proc.binding_generation
        self.assertGreater(token3, token1)
        timeline = proc.export_timeline()
        self.assertEqual(timeline["character_id"], "char-b")
        self.assertEqual(len(timeline["points"]), 1)
        self.assertEqual(timeline["points"][0]["ms"], 1000.0)
        self.assertEqual(timeline["points"][0]["value"], 0.0)
        self.assertTrue(timeline["window"]["complete"])
        self.assertEqual(proc.current_openness, 0.0)
        self.assertFalse(
            proc.observe_cue(
                _cue_for(3, 0, 1000, 1010, pcm[:480], turn="turn-b"),
                pcm=pcm[:480], frames=240, sample_rate=24000,
                binding_generation=token3,
            ).accepted
        )
        # Capable new character clears again and requires new explicit bind.
        proc.set_character("char-c", lip_capable=True)
        self.assertIsNone(proc.playback_id)
        self.assertEqual(proc.timeline_points, [])
        self.assertFalse(
            proc.observe_cue(
                _cue_for(4, 0, 2000, 2100, pcm, turn="turn-c"),
                pcm=pcm, frames=2400, sample_rate=24000,
            ).accepted
        )
        self.assertTrue(proc.on_playback_started(4, "turn-c", clock_ms=2000))
        token4 = proc.binding_generation
        self.assertTrue(
            proc.observe_cue(
                _cue_for(4, 0, 2000, 2100, pcm, turn="turn-c"),
                pcm=pcm, frames=2400, sample_rate=24000,
                binding_generation=token4,
            ).accepted
        )
        self.assertGreater(proc.current_openness, 0.5)
        timeline = proc.export_timeline()
        self.assertEqual(timeline["character_id"], "char-c")
        self.assertGreaterEqual(
            min(float(p["ms"]) for p in timeline["points"]), 2000.0
        )
        self.assertGreater(
            max(float(p["value"]) for p in timeline["points"]), 0.5
        )
        self.assertTrue(
            proc.observe_cue(
                LipSyncCue(4, "turn-c", None, "reset", 2100, 2100, 0.0, 0.0, "completed"),
                binding_generation=token4,
            ).accepted
        )

    def test_truncated_window_queries_metadata_and_fixture_refusal(self):
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="window", character_id="synthetic",
            max_timeline_points=16, timeline_resolution_ms=2.0,
        )
        proc.begin_playback(1, "window-turn", origin_ms=0)
        token = proc.binding_generation
        pcm = tone_pcm_frames(4800, amplitude=0.5, freq_hz=440.0)  # 200 ms
        for k in range(20):
            chunk = pcm[k * 480 : k * 480 + 480]
            result = proc.observe_cue(
                _cue_for(1, k, k * 10, k * 10 + 10, chunk, turn="window-turn"),
                pcm=chunk, frames=240, sample_rate=24000,
                binding_generation=token,
            )
            self.assertTrue(result.accepted)
        diag = proc.diagnostics()
        self.assertLessEqual(diag["timeline_points"], 16)
        self.assertLessEqual(diag["raw_points"], 16)
        self.assertGreater(diag["timeline_truncated_count"], 0)
        self.assertGreater(diag["raw_timeline_truncated_count"], 0)
        window = diag["window"]
        self.assertFalse(window["complete"])
        retained = float(window["retained_from_ms"])
        raw_retained = float(window["raw_retained_from_ms"])
        self.assertGreater(retained, 0.0)
        self.assertIsNotNone(window["dropped_through_ms"])
        self.assertLess(float(window["dropped_through_ms"]), retained)
        # Dropped/left-of-window queries return zero, never the earliest
        # surviving nonzero point projected backward.
        self.assertEqual(proc.sample_at(0.0), 0.0)
        self.assertEqual(proc.sample_at(retained - 0.5), 0.0)
        self.assertEqual(proc.raw_rms_at(0.0), 0.0)
        self.assertEqual(proc.raw_rms_at(raw_retained - 0.5), 0.0)
        self.assertGreater(proc.sample_at(retained + 1.0), 0.2)
        self.assertGreater(proc.raw_rms_at(raw_retained + 1.0), 0.01)
        timeline = proc.export_timeline()
        self.assertFalse(timeline["window"]["complete"])
        self.assertEqual(timeline["window"]["retained_from_ms"], retained)
        self.assertEqual(timeline["window"]["max_timeline_points"], 16)
        self.assertGreater(timeline["window"]["dropped_point_count"], 0)
        self.assertEqual(timeline["window"]["retained_to_ms"], 200.0)
        with self.assertRaises(LipTimelineError) as cm30:
            proc.export_fixture(fps=30)
        self.assertEqual(cm30.exception.code, "timeline_truncated")
        with self.assertRaises(LipTimelineError) as cm60:
            proc.export_fixture(fps=60)
        self.assertEqual(cm60.exception.code, "timeline_truncated")
        # Reset keeps the bounded window metadata and still refuses full export.
        accepted = proc.observe_cue(
            LipSyncCue(1, "window-turn", None, "reset", 200, 200, 0.0, 0.0, "completed"),
            binding_generation=token,
        )
        self.assertTrue(accepted)
        self.assertFalse(proc.export_timeline()["window"]["complete"])
        with self.assertRaises(LipTimelineError) as cm_after:
            proc.export_fixture(fps=30)
        self.assertEqual(cm_after.exception.code, "timeline_truncated")
        # Engine stream result also refuses a truncated full fixture and still
        # closes its processor resources on the explicit failure path.
        small_proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="window-stream", character_id="synthetic",
            max_timeline_points=16, timeline_resolution_ms=2.0,
        )
        with self.assertRaises(LipTimelineError) as cm_stream:
            run_python_lipsync_stream(
                tone_pcm_frames(4800, amplitude=0.5, freq_hz=440.0),
                turn_id="trunc-stream",
                processor=small_proc,
            )
        self.assertEqual(cm_stream.exception.code, "timeline_truncated")
        self.assertTrue(small_proc.closed)

    def test_nan_unreasonable_clock_and_bounded_loops(self):
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="clock", character_id="synthetic",
        )
        proc.begin_playback(1, "turn-clock", origin_ms=0)
        token = proc.binding_generation
        before_token = proc.binding_generation
        for bad in (
            float("nan"),
            float("inf"),
            float("-inf"),
            -1.0,
            1_000_000_000_001.0,
            "not-a-number",
        ):
            with self.assertRaises(LipTimelineError):
                proc.begin_playback(9, "turn-clock", origin_ms=bad)
            with self.assertRaises(LipTimelineError):
                proc.on_playback_started(9, "turn-clock", clock_ms=bad)
            with self.assertRaises(LipTimelineError):
                proc.sample_at(bad)
            with self.assertRaises(LipTimelineError):
                proc.raw_rms_at(bad)
            with self.assertRaises(LipTimelineError):
                proc.observe_cue(
                    LipSyncCue(1, "turn-clock", 0, "audio", bad, 10, 0.1, 0.1, None)
                )
        self.assertEqual(proc.binding_generation, before_token)
        # Huge finite fallback span is rejected before allocation/loop.
        pcm = tone_pcm_frames(480, amplitude=0.5, freq_hz=440.0)
        huge_span = proc.observe_cue(
            LipSyncCue(1, "turn-clock", 0, "audio", 0, 70_000, 0.5, 0.5, None),
            binding_generation=token,
        )
        self.assertFalse(huge_span.accepted)
        self.assertEqual(huge_span.reason, "cue_span_too_large")
        self.assertTrue(proc.active)
        # Huge finite clock on a valid underrun is handled in bounded O(1)
        # skipped-silence work (no per-ms loop over 1,000,000 ms).
        underrun = proc.observe_cue(
            LipSyncCue(1, "turn-clock", None, "underrun", 0, 1_000_000, 0.0, 0.0, None),
            binding_generation=token,
        )
        self.assertTrue(underrun.accepted)
        self.assertAlmostEqual(underrun.playback_ms, 1_000_000.0, places=3)
        self.assertEqual(proc.sample_at(999_999.0), 0.0)
        self.assertLessEqual(proc.diagnostics()["timeline_points"], 8192)
        # Coarse grid + long duration complete timeline: fixture frame guard
        # refuses quickly instead of looping over the whole duration.
        long_proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="long", character_id="synthetic",
            max_timeline_points=8, timeline_resolution_ms=20_000.0,
        )
        long_proc.begin_playback(1, "long-turn", origin_ms=0)
        long_token = long_proc.binding_generation
        res = long_proc.observe_cue(
            LipSyncCue(1, "long-turn", None, "underrun", 0, 1_000_000, 0.0, 0.0, None),
            binding_generation=long_token,
        )
        self.assertTrue(res.accepted)
        self.assertTrue(long_proc.export_timeline()["window"]["complete"])
        with self.assertRaises(LipTimelineError) as cm:
            long_proc.export_fixture(fps=30)
        self.assertEqual(cm.exception.code, "fixture_too_long")
        fixture = _interrupt_fixture()
        adapter = AvatarLipTimelineAdapter(fixture)
        with self.assertRaises(LipTimelineError):
            adapter.sample_at(float("nan"))
        with self.assertRaises(LipTimelineError):
            adapter.force_zero(at_ms=float("nan"))
        with self.assertRaises(LipTimelineError):
            sample_fixture_at(fixture, float("inf"))

    def test_engine_processor_hooks_respect_reentrancy_and_finite_clock(self):
        events = []
        errors = []
        holder = {}

        class ReentrantProcessor:
            def on_playback_started(self, playback_id, turn_id, clock_ms):
                events.append(("start", playback_id, turn_id, clock_ms))
                try:
                    holder["engine"].start_turn(
                        "inner", [SegmentSpec(0, "inner", "inner-seg")]
                    )
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    raise

            def observe_cue(self, cue, **kwargs):
                events.append(("cue", cue.kind))
                try:
                    holder["engine"].advance(10)
                except Exception as exc:
                    errors.append(type(exc).__name__)
                    raise

        pcm = tone_pcm_frames(4800, amplitude=0.4, freq_hz=440.0)  # 200 ms
        sink = DeterministicSilentSink(PcmFormat(sample_rate=24000))
        tr = SimulatedTransport(
            chunk_ms=20, audio_factory=lambda segment, fmt: pcm, plan_on_start=True
        )
        engine = PlaybackEngine(
            tr,
            sink,
            block_ms=10,
            lip_sync_processor=ReentrantProcessor(),
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        holder["engine"] = engine
        handle = engine.start_turn("outer", [SegmentSpec(0, "outer", "outer-seg")])
        tr.deliver_all()
        for _ in range(40):
            if engine.active_handle is None:
                break
            engine.advance(10)
        self.assertIsNone(engine.active_handle)
        self.assertEqual(len(engine.turn_receipts), 1)
        self.assertEqual(engine.turn_receipts[0].turn_id, "outer")
        self.assertEqual(engine.turn_receipts[0].playback_id, handle.playback_id)
        self.assertEqual(engine.turn_receipts[0].state, "completed")
        self.assertTrue(any(e[0] == "start" for e in events))
        self.assertTrue(any(e[0] == "cue" for e in events))
        self.assertGreaterEqual(engine.diagnostics().callback_errors, 2)
        self.assertGreaterEqual(len(errors), 2)
        self.assertTrue(all(name == "EngineReentrancyError" for name in errors))
        engine.close()

        # Non-finite sink clock never reaches the processor hook and does not hang.
        class BadClockSink(DeterministicSilentSink):
            @property
            def now_ms(self):
                return float("nan")

        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="bad-clock", character_id="synthetic",
        )
        bad_sink = BadClockSink(PcmFormat(sample_rate=24000))
        bad_tr = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, fmt: tone_pcm_frames(
                2400, amplitude=0.4, freq_hz=440.0
            ),
            plan_on_start=True,
        )
        bad_engine = PlaybackEngine(
            bad_tr,
            bad_sink,
            block_ms=10,
            lip_sync_processor=proc,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        bad_engine.start_turn("bad-clock", [SegmentSpec(0, "text", "bad-clock-seg")])
        self.assertIsNone(proc.playback_id)
        self.assertGreaterEqual(bad_engine.diagnostics().callback_errors, 1)
        bad_cue_result = proc.observe_cue(
            _cue_for(1, 0, 0, 10, tone_pcm_frames(240, amplitude=0.4, freq_hz=440.0)),
            pcm=tone_pcm_frames(240, amplitude=0.4, freq_hz=440.0),
            frames=240,
            sample_rate=24000,
        )
        self.assertFalse(bad_cue_result.accepted)
        bad_engine.close()


class FixtureAdapterTests(unittest.TestCase):
    def test_fixture_30_60fps_validation_absolute_sampling_and_breakpoints(self):
        fixture = _interrupt_fixture()
        validate_avatar_lip_fixture(fixture)
        self.assertEqual(fixture["schema"], V08_FIXTURE_SCHEMA)
        self.assertTrue(fixture["playback_id"])
        self.assertEqual(fixture["fps"], 30)
        self.assertEqual(fixture["duration_ms"], 100.0)
        self.assertEqual(fixture["timeline"][-1]["ms"], 100.0)
        self.assertEqual(fixture["timeline"][-1]["value"], 0.0)
        self.assertGreater(sample_fixture_at(fixture, 50.0), 0.1)
        self.assertLess(sample_fixture_at(fixture, 99.0), 0.1)
        self.assertEqual(sample_fixture_at(fixture, 100.0), 0.0)
        self.assertEqual(sample_fixture_at(fixture, 150.0), 0.0)
        self.assertTrue(
            all(0.0 <= float(p["value"]) <= 1.0 for p in fixture["timeline"])
        )
        self.assertTrue(
            any(
                abs(float(p["ms"]) - 100.0) <= 1e-6 and float(p["value"]) == 0.0
                for p in fixture["timeline"]
            )
        )
        adapter = AvatarLipTimelineAdapter(fixture)
        self.assertAlmostEqual(adapter.sample_frame(9, fps=30), 0.0, places=6)
        before = adapter.apply_frame(9, fps=30)
        stale = adapter.apply_frame(2, fps=30)
        self.assertTrue(before["applied"])
        self.assertFalse(stale["applied"])
        self.assertEqual(stale["reason"], "stale_frame")
        self.assertEqual(adapter.stale_skipped, 1)
        adapter.force_zero(reason="revoke")
        self.assertEqual(adapter.current_value, 0.0)
        mismatch = adapter.apply_frame(12, fps=30, playback_id="other")
        self.assertFalse(mismatch["applied"])
        self.assertEqual(mismatch["reason"], "playback_id_mismatch")
        # 30 vs 60 fps clock positions are computed from absolute frame indices.
        self.assertEqual(frame_playback_ms(0, 30), 0.0)
        self.assertAlmostEqual(frame_playback_ms(30, 30), 1000.0, places=9)
        self.assertAlmostEqual(frame_playback_ms(60, 60), 1000.0, places=9)
        self.assertAlmostEqual(
            frame_playback_ms(30 * 3600 + 7, 30), (30 * 3600 + 7) * 1000.0 / 30.0, places=6
        )
        with self.assertRaises(LipTimelineError):
            frame_playback_ms(-1, 30)
        with self.assertRaises(LipTimelineError):
            frame_playback_ms(1, 24)
        bad = json.loads(json.dumps(fixture))
        bad["playback_id"] = ""
        with self.assertRaises(LipTimelineError):
            validate_avatar_lip_fixture(bad)
        bad2 = json.loads(json.dumps(fixture))
        bad2["timeline"][0]["value"] = 1.5
        with self.assertRaises(LipTimelineError):
            validate_avatar_lip_fixture(bad2)
        bad3 = json.loads(json.dumps(fixture))
        bad3["timeline"][1]["ms"] = -1
        with self.assertRaises(LipTimelineError):
            validate_avatar_lip_fixture(bad3)

    def test_resample_fixture_frames_and_no_drift(self):
        fixture = _interrupt_fixture()
        f30 = fixture
        f60 = AvatarLipTimelineAdapter(fixture)  # sampling at 60fps from same fixture
        frames30 = resample_fixture_frames(f30, fps=30)
        frames60 = resample_fixture_frames(f30, fps=60)
        self.assertGreater(len(frames60), len(frames30))
        self.assertEqual(frames30[0]["ms"], 0.0)
        self.assertLessEqual(frames30[-1]["ms"], 100.0 + 1e-6)
        self.assertLessEqual(frames60[-1]["ms"], 100.0 + 1e-6)
        for rec in frames60:
            self.assertAlmostEqual(
                rec["ms"], round(rec["frame_index"] * 1000.0 / 60.0, 6), places=6
            )
        self.assertAlmostEqual(f60.sample_frame(3, fps=60), sample_fixture_at(f30, 50.0), places=6)

    def test_svg_static_contrast_no_script_or_external_assets(self):
        from lip_scene import render_lip_comparison_svg

        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True, scope_id="svg",
            character_id="synthetic",
        )
        pcm = default_synthetic_stream_pcm()
        proc.begin_playback(1, "svg", origin_ms=0)
        for k in range(0, len(pcm) // 2, 240):
            chunk = pcm[k * 2 : k * 2 + 480]
            proc.observe_cue(
                _cue_for(1, k // 240, k // 24, k // 24 + 10, chunk, turn="svg"),
                pcm=chunk,
                frames=len(chunk) // 2,
                sample_rate=24000,
            )
        proc.observe_cue(LipSyncCue(1, "svg", None, "reset", 1210, 1210, 0.0, 0.0, "completed"))
        svg1 = render_lip_comparison_svg(proc.export_timeline())
        svg2 = render_lip_comparison_svg(proc.export_timeline())
        self.assertEqual(svg1, svg2)
        self.assertTrue(svg1.startswith("<svg"))
        self.assertIn("</svg>", svg1)
        self.assertIn("<polyline", svg1)
        self.assertIn("raw RMS", svg1)
        self.assertIn("refined openness", svg1)
        self.assertIn("zero breakpoint", svg1)
        self.assertIn("1210ms", svg1)
        self.assertNotIn("<script", svg1.lower())
        self.assertNotIn("href", svg1.lower())
        self.assertNotIn("xlink:href", svg1.lower())
        self.assertNotIn("url(", svg1.lower())
        self.assertNotIn("<image", svg1.lower())
        proc.close()

    @unittest.skipUnless(NODE, "node unavailable for JS example test")
    def test_js_example_absolute_frames_stale_and_breakpoint_zero(self):
        fixture = _interrupt_fixture()
        script = r"""
const fs = require('fs');
const {sampleAt, framePlaybackMs, AvatarLipFrameGate} = require(process.argv[1]);
const fx = JSON.parse(fs.readFileSync(0, 'utf8'));
const out = {
  f30: [framePlaybackMs(0,30), framePlaybackMs(30,30), framePlaybackMs(60,30)],
  f60: [framePlaybackMs(0,60), framePlaybackMs(60,60), framePlaybackMs(120,60)],
  before: sampleAt(fx, 50),
  atBreak: sampleAt(fx, 100),
  after: sampleAt(fx, 120),
};
const g = new AvatarLipFrameGate(fx);
let activeFrame = null;
for (let i = 0; i < 20; i++) {
  const r = g.applyFrame(i, 30);
  if (r.value > 0.2) { activeFrame = i; break; }
}
const held = g.current;
const stale = g.applyFrame(0, 30);
const mismatch = g.applyFrame(10, 30, 'other-playback');
out.heldAfterStale = g.current;
g.forceZero(100);
out.activeFrame = activeFrame;
out.held = held;
out.staleApplied = stale.applied;
out.staleReason = stale.reason;
out.mismatchApplied = mismatch.applied;
out.forced = g.current;
console.log(JSON.stringify(out));
"""
        proc = subprocess.run(
            [NODE, "-e", script, str(EXAMPLE_JS)],
            input=json.dumps(fixture).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=5,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr.decode("utf-8", "replace"))
        report = json.loads(proc.stdout.decode("utf-8"))
        self.assertEqual(report["f30"], [0, 1000, 2000])
        self.assertEqual(report["f60"], [0, 1000, 2000])
        self.assertGreater(report["before"], 0.2)
        self.assertEqual(report["atBreak"], 0)
        self.assertEqual(report["after"], 0)
        self.assertIsNotNone(report["activeFrame"])
        self.assertEqual(report["staleApplied"], False)
        self.assertEqual(report["staleReason"], "stale_frame")
        self.assertEqual(report["heldAfterStale"], report["held"])
        self.assertEqual(report["mismatchApplied"], False)
        self.assertEqual(report["forced"], 0)

    @unittest.skipUnless(NODE and COORDINATOR_JS.is_file(), "node/coordinator unavailable")
    def test_existing_coordinator_js_readonly_contract_with_fixture(self):
        fixture = _interrupt_fixture()
        before_hash = _sha256(COORDINATOR_JS)
        report = validate_fixture_with_coordinator_js(fixture)
        self.assertEqual(report["status"], "checked")
        self.assertTrue(report["verified"])
        self.assertTrue(report["read_only_reference"])
        self.assertEqual(report["present_status"], "completed")
        self.assertEqual(report["pending_cancel_status"], "interrupted")
        self.assertEqual(report["missing_playback_status"], "unsupported")
        self.assertTrue(report["zero_on_cancel_interrupt"])
        self.assertTrue(report["played_playback_id_matches"])
        self.assertTrue(report["played_points_match"])
        self.assertEqual(_sha256(COORDINATOR_JS), before_hash)

    def test_error_bounds_distinguish_timeline_grid_and_render_sampling(self):
        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="bounds", character_id="synthetic",
        )
        proc.begin_playback(1, "bounds-turn", origin_ms=0)
        token = proc.binding_generation
        pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        proc.observe_cue(
            _cue_for(1, 0, 0, 100, pcm, turn="bounds-turn"),
            pcm=pcm, frames=2400, sample_rate=24000,
            binding_generation=token,
        )
        proc.observe_cue(
            LipSyncCue(1, "bounds-turn", None, "reset", 100, 100, 0.0, 0.0, "completed"),
            binding_generation=token,
        )
        timeline = proc.export_timeline()
        grid_bound = 2.0 + 1.0 + 1000.0 / 24000.0
        tb = timeline["error_bounds"]
        self.assertEqual(tb["timeline_resolution_ms"], 2.0)
        self.assertAlmostEqual(tb["timeline_grid_error_bound_ms"], grid_bound, places=6)
        self.assertAlmostEqual(tb["bound_ms"], grid_bound, places=6)
        self.assertEqual(tb["playback_clock_quantization_ms"], 1.0)
        f30 = proc.export_fixture(fps=30)
        f60 = proc.export_fixture(fps=60)
        for fixture, fps, interval in ((f30, 30, 1000.0 / 30.0), (f60, 60, 1000.0 / 60.0)):
            eb = fixture["error_bounds"]
            self.assertEqual(eb["fps"], fps)
            self.assertEqual(eb["timeline_resolution_ms"], 2.0)
            self.assertAlmostEqual(
                eb["timeline_grid_error_bound_ms"], grid_bound, places=6
            )
            self.assertAlmostEqual(
                eb["render_sampling_interval_ms"], round(interval, 6), places=6
            )
            self.assertEqual(
                fixture["render_sampling_interval_ms"],
                eb["render_sampling_interval_ms"],
            )
            self.assertAlmostEqual(
                eb["render_time_error_bound_ms"],
                round(grid_bound + round(interval, 6), 6),
                places=6,
            )
            self.assertGreater(
                eb["render_sampling_interval_ms"],
                eb["timeline_grid_error_bound_ms"],
            )
            self.assertAlmostEqual(
                fixture["time_error_bound_ms"],
                eb["timeline_grid_error_bound_ms"],
                places=6,
            )
        self.assertNotAlmostEqual(
            f30["error_bounds"]["render_sampling_interval_ms"],
            f60["error_bounds"]["render_sampling_interval_ms"],
        )
        self.assertNotAlmostEqual(
            f30["error_bounds"]["render_time_error_bound_ms"],
            f60["error_bounds"]["render_time_error_bound_ms"],
        )

    def test_svg_origin_relative_last_breakpoint_label_inside_and_no_internal_source_code(self):
        from lip_scene import (
            build_report_payload,
            compute_stream_metrics,
            render_lip_comparison_svg,
            run_python_lipsync_stream,
        )

        proc = LipSyncProcessor(
            enabled=True, voice_enabled=True, lip_capable=True,
            scope_id="svg-origin", character_id="synthetic",
        )
        proc.begin_playback(1, "svg-origin-turn", origin_ms=500)
        token = proc.binding_generation
        pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        proc.observe_cue(
            _cue_for(1, 0, 500, 600, pcm, turn="svg-origin-turn"),
            pcm=pcm, frames=2400, sample_rate=24000,
            binding_generation=token,
        )
        proc.observe_cue(
            LipSyncCue(1, "svg-origin-turn", None, "reset", 600, 600, 0.0, 0.0, "interrupted"),
            binding_generation=token,
        )
        timeline = proc.export_timeline()
        self.assertEqual(timeline["playback_origin_ms"], 500.0)
        self.assertEqual(timeline["duration_ms"], 100.0)
        svg = render_lip_comparison_svg(
            timeline,
            title="V08 raw energy vs refined mouth openness",
        )
        self.assertTrue(svg.startswith("<svg"))
        self.assertIn("</svg>", svg)
        self.assertNotIn("input_wav", svg)
        self.assertNotIn("<script", svg.lower())
        self.assertNotIn("xlink:href", svg.lower())
        # Breakpoint is at absolute 600 ms = relative 100 ms; old absolute-ms
        # mapping would have failed/clamped differently.
        self.assertIn("0 @ 100ms (interrupted)", svg)
        self.assertNotIn("0 @ 600ms", svg)
        self.assertIn(
            '<line x1="924.00" y1="48" x2="924.00" y2="288" stroke="#c23b22"',
            svg,
        )
        bp_label = re.search(
            r'<text x="([0-9.]+)" y="327" text-anchor="([a-z]+)"[^>]*>0 @ 100ms \(interrupted\)</text>',
            svg,
        )
        self.assertIsNotNone(bp_label)
        assert bp_label is not None
        self.assertEqual(bp_label.group(2), "end")
        self.assertLessEqual(float(bp_label.group(1)), 924.0)
        self.assertGreaterEqual(float(bp_label.group(1)), 0.0)
        # First/last x ticks keep inside padding and use inward anchors.
        first_tick = re.search(
            r'<text x="([0-9.]+)" y="306" text-anchor="start"[^>]*>0 ms</text>', svg
        )
        last_tick = re.search(
            r'<text x="([0-9.]+)" y="306" text-anchor="end"[^>]*>100 ms</text>', svg
        )
        self.assertIsNotNone(first_tick)
        self.assertIsNotNone(last_tick)
        assert first_tick is not None and last_tick is not None
        self.assertGreaterEqual(float(first_tick.group(1)), 76.0)
        self.assertLessEqual(float(last_tick.group(1)), 960.0 - 36.0 + 1e-6)
        self.assertNotIn(">500 ms<", svg)

        result = run_python_lipsync_stream(
            tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0),
            turn_id="svg-build",
        )
        payload = build_report_payload(
            source_kind="input_wav",
            selected=result,
            pure_metrics=compute_stream_metrics(result),
            fps=30,
            synthetic_regression=None,
            native_status="skipped_offline_only",
        )
        payload_svg = payload["svg"]
        self.assertNotIn("input_wav", payload_svg)
        self.assertNotIn("synthetic", payload_svg)
        self.assertIn("V08 raw energy vs refined mouth openness", payload_svg)
        self.assertIn("raw RMS", payload_svg)
        self.assertIn("refined openness", payload_svg)
        self.assertNotIn("<script", payload_svg.lower())
        self.assertNotIn("xlink:href", payload_svg.lower())
        self.assertNotIn("<image", payload_svg.lower())
        metrics_eb = payload["metrics"]["error_bounds"]
        self.assertEqual(metrics_eb["timeline_resolution_ms"], 2.0)
        self.assertAlmostEqual(
            metrics_eb["timeline_grid_error_bound_ms"], 2.0 + 1.0 + 1000.0 / 24000.0, places=6
        )
        self.assertEqual(metrics_eb["fixture_fps"], 30)
        self.assertAlmostEqual(
            metrics_eb["render_sampling_interval_ms"], round(1000.0 / 30.0, 6), places=6
        )
        self.assertAlmostEqual(
            metrics_eb["render_time_error_bound_ms"],
            round(
                (2.0 + 1.0 + 1000.0 / 24000.0) + round(1000.0 / 30.0, 6),
                6,
            ),
            places=6,
        )


class SceneNativeAndCliTests(unittest.TestCase):
    def test_default_synthetic_pure_and_native_streams(self):
        pcm = default_synthetic_stream_pcm()
        pure = run_python_lipsync_stream(pcm, turn_id="test-pure", scope_id="test")
        self.assertEqual(pure["turn_state"], "completed")
        self.assertEqual(pure["input_frames"], 28810)
        self.assertEqual(pure["turn_receipt"]["consumed_frames"], 28810)
        self.assertEqual(pure["turn_receipt"]["consumed_bytes"], len(pcm))
        self.assertEqual(pure["engine_now_ms"], 1210)
        self.assertEqual(pure["sink"]["underrun_silence_frames_total"], 230)
        self.assertEqual(pure["sink"]["rendered_frames_total"], 29040)
        self.assertEqual(pure["timeline"]["duration_ms"], 1210.0)
        self.assertEqual(sample_timeline_dict(pure["timeline"], 1210.0), 0.0)
        metrics = compute_stream_metrics(pure)
        self.assertGreater(metrics["max_openness"], 0.5)
        self.assertGreater(metrics["raw_max_rms"], 0.01)
        self.assertEqual(metrics["final_openness"], 0.0)
        self.assertTrue(pure["processor_diagnostics"]["closed"])
        self.assertEqual(pure["processor_diagnostics"]["current_openness_after_close"], 0.0)

        with tempfile.TemporaryDirectory(prefix="v08_native_missing_", dir=str(BUILD_DIR)) as td:
            missing = Path(td) / "missing_helper"
            with self.assertRaises(NativeAudioUnavailableError):
                run_native_lipsync_stream(pcm, helper_path=missing)

        if not DEFAULT_HELPER_PATH.is_file():
            self.skipTest("V06 native helper unavailable; pure path passed")
        native = run_native_lipsync_stream(pcm, turn_id="test-native", scope_id="test-native")
        self.assertEqual(native["mode"], "native_v06_offline_manual_rendering")
        self.assertEqual(native["native"]["engine"], "AVAudioEngine")
        self.assertEqual(native["native"]["manual_rendering_mode"], "offline")
        self.assertFalse(native["native"]["hardware_clock_connected"])
        self.assertTrue(native["native"]["native_sample_time_continuous"])
        self.assertEqual(native["turn_receipt"]["consumed_frames"], 28810)
        self.assertEqual(native["turn_receipt"]["consumed_bytes"], len(pcm))
        self.assertEqual(native["native"]["native_rendered_frames_total"], 29040)
        self.assertEqual(native["native"]["native_source_frames_consumed_total"], 28810)
        self.assertEqual(native["native"]["native_underrun_silence_frames_total"], 230)
        self.assertEqual(native["native"]["render_clock_ms"], 1210)
        self.assertEqual(native["native"]["native_max_abs_waveform_error_lsb"], 0)
        self.assertTrue(native["cleanup_ok"])
        self.assertEqual(
            native["processor_diagnostics"]["current_openness_after_close"], 0.0
        )
        self.assertTrue(native["processor_diagnostics"]["closed"])
        nt = native["timeline"]
        pt = pure["timeline"]
        diffs = []
        t = 0.0
        while t <= 1210.0:
            diffs.append(
                abs(sample_timeline_dict(nt, t) - sample_timeline_dict(pt, t))
            )
            t += 2.0
        self.assertLessEqual(max(diffs), 1e-6)
        # Non-whole-tick native tail (250 frames = 10.4167 ms, 121 fill frames).
        tiny = tone_pcm_frames(250, amplitude=0.5, freq_hz=440.0)
        n250p = run_python_lipsync_stream(tiny, turn_id="tiny-pure")
        n250n = run_native_lipsync_stream(tiny, turn_id="tiny-native")
        self.assertEqual(n250n["turn_receipt"]["consumed_frames"], 250)
        self.assertEqual(n250n["engine_now_ms"], 20)
        self.assertEqual(n250n["native"]["native_rendered_frames_total"], 480)
        self.assertEqual(n250n["native"]["native_underrun_silence_frames_total"], 230)
        self.assertLessEqual(
            max(
                abs(sample_timeline_dict(n250n["timeline"], t) - sample_timeline_dict(n250p["timeline"], t))
                for t in (0, 2, 5, 8, 10, 10.5, 12, 15, 18, 20)
            ),
            1e-6,
        )

    def _run_cli(self, argv):
        from demo_v08_lip_timeline import main

        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_default_synthetic_artifacts_and_no_overwrite(self):
        with tempfile.TemporaryDirectory(prefix="v08_cli_syn_", dir=str(BUILD_DIR)) as td:
            outdir = Path(td) / "out"
            code, stdout, _ = self._run_cli(
                ["--output-dir", str(outdir), "--fps", "30", "--json"]
            )
            self.assertEqual(code, 0, stdout)
            summary = json.loads(stdout)
            self.assertTrue(summary["ok"])
            self.assertEqual(summary["source_kind"], "synthetic")
            self.assertEqual(summary["fps"], 30)
            self.assertTrue(summary["selected_gates_passed"])
            self.assertTrue(summary["synthetic_regression"]["passed"])
            if DEFAULT_HELPER_PATH.is_file():
                self.assertEqual(summary["native"]["status"], "verified")
                self.assertTrue(summary["native"]["verified"])
                self.assertTrue(summary["native"]["timeline_matches_pure"])
            else:
                self.assertEqual(summary["native"]["status"], "unavailable")
                self.assertFalse(summary["native"]["verified"])
            if NODE and COORDINATOR_JS.is_file():
                self.assertEqual(summary["coordinator"]["status"], "checked")
                self.assertTrue(summary["coordinator"]["verified"])
            self.assertEqual(summary["artifacts"], [
                "lip_timeline.json", "lip_fixture.json", "lip_metrics.json", "lip_comparison.svg"
            ])
            files = {name: outdir / name for name in summary["artifacts"]}
            for path in files.values():
                self.assertTrue(path.is_file())
                self.assertGreater(path.stat().st_size, 0)
            timeline = json.loads(files["lip_timeline.json"].read_text("utf-8"))
            fixture = json.loads(files["lip_fixture.json"].read_text("utf-8"))
            metrics = json.loads(files["lip_metrics.json"].read_text("utf-8"))
            self.assertEqual(timeline["schema"], V08_TIMELINE_SCHEMA)
            self.assertEqual(fixture["schema"], V08_FIXTURE_SCHEMA)
            self.assertEqual(metrics["schema"], V08_METRICS_SCHEMA)
            self.assertEqual(fixture["fps"], 30)
            self.assertTrue(fixture["playback_id"])
            self.assertTrue(fixture["timeline"])
            self.assertEqual(fixture["timeline"][0]["ms"], 0.0)
            self.assertEqual(fixture["timeline"][-1]["ms"], fixture["duration_ms"])
            self.assertEqual(fixture["timeline"][-1]["value"], 0.0)
            self.assertEqual(timeline["time_origin"], "absolute_playback_clock_ms")
            self.assertEqual(timeline["time_unit"], "ms")
            self.assertEqual(timeline["value_unit"], "normalized_openness")
            self.assertIn("not_phoneme_or_viseme", timeline["signal_basis"])
            self.assertTrue(metrics["selected_gates_passed"])
            self.assertTrue(metrics["synthetic_regression_passed"])
            self.assertGreater(metrics["selected_stream"]["raw_max_openness"], 0.1)
            all_text = (
                files["lip_timeline.json"].read_text("utf-8")
                + files["lip_fixture.json"].read_text("utf-8")
                + files["lip_metrics.json"].read_text("utf-8")
                + files["lip_comparison.svg"].read_text("utf-8")
            )
            self.assertNotIn(str(outdir), all_text)
            self.assertNotIn("/Volumes", all_text)
            self.assertNotIn("live01.wav", all_text)
            self.assertNotIn("live-final.wav", all_text)
            svg = files["lip_comparison.svg"].read_text("utf-8")
            self.assertIn("<svg", svg)
            self.assertIn("<polyline", svg)
            self.assertNotIn("<script", svg.lower())
            self.assertNotIn("href", svg.lower())
            # Existing evidence is never overwritten (O_EXCL conflict).
            before = {name: _sha256(path) for name, path in files.items()}
            code2, stdout2, _ = self._run_cli(
                ["--output-dir", str(outdir), "--json"]
            )
            self.assertEqual(code2, 2)
            self.assertEqual(json.loads(stdout2)["error"], "output_conflict")
            self.assertEqual({name: _sha256(path) for name, path in files.items()}, before)
            # Symlink protected name refused and untouched.
            outdir2 = Path(td) / "symlink_out"
            outdir2.mkdir()
            target = Path(td) / "outside_target"
            (outdir2 / "lip_fixture.json").symlink_to(target)
            code3, stdout3, _ = self._run_cli(
                ["--output-dir", str(outdir2), "--offline-only", "--json"]
            )
            self.assertEqual(code3, 2)
            self.assertEqual(json.loads(stdout3)["error"], "output_conflict")
            self.assertFalse(target.exists())
            self.assertTrue((outdir2 / "lip_fixture.json").is_symlink())
            # Stale/concurrent lock refused.
            outdir3 = Path(td) / "locked_out"
            outdir3.mkdir()
            (outdir3 / ".v08_lip.lock").write_text("lock", encoding="utf-8")
            code4, stdout4, _ = self._run_cli(
                ["--output-dir", str(outdir3), "--offline-only", "--json"]
            )
            self.assertEqual(code4, 2)
            self.assertEqual(json.loads(stdout4)["error"], "output_busy")
            self.assertEqual(sorted(p.name for p in outdir3.iterdir()), [".v08_lip.lock"])
            # Pure Python explicitly available and native never faked.
            code5, stdout5, _ = self._run_cli(
                ["--offline-only", "--require-native", "--json"]
            )
            self.assertEqual(code5, 3)
            summary5 = json.loads(stdout5)
            self.assertFalse(summary5["ok"])
            self.assertEqual(summary5["native"]["status"], "skipped_offline_only")
            self.assertFalse(summary5["native"]["verified"])
            code6, stdout6, _ = self._run_cli(
                [
                    "--offline-only",
                    "--helper-path",
                    str(Path(td) / "missing"),
                    "--fps",
                    "60",
                    "--output-dir",
                    str(Path(td) / "out60"),
                    "--json",
                ]
            )
            self.assertEqual(code6, 0, stdout6)
            summary6 = json.loads(stdout6)
            self.assertEqual(summary6["fps"], 60)
            fx60 = json.loads((Path(td) / "out60" / "lip_fixture.json").read_text("utf-8"))
            self.assertEqual(fx60["fps"], 60)
            # Missing input WAV / bad args are sanitized exit 2.
            code7, stdout7, _ = self._run_cli(
                ["--input-wav", str(Path(td) / "missing.wav"), "--json"]
            )
            self.assertEqual(code7, 2)
            self.assertEqual(json.loads(stdout7)["error"], "wav_unreadable")

    def test_cli_input_wav_nonwhole_and_checked_materials_readonly(self):
        with tempfile.TemporaryDirectory(prefix="v08_cli_wav_", dir=str(BUILD_DIR)) as td:
            wav_path = Path(td) / "synthetic_nonwhole.wav"
            pcm = tone_pcm_frames(2500, amplitude=0.4, freq_hz=440.0)
            wav_path.write_bytes(wav_bytes_24k_mono(pcm))
            before = _sha256(wav_path)
            outdir = Path(td) / "out"
            code, stdout, _ = self._run_cli(
                [
                    "--input-wav", str(wav_path),
                    "--output-dir", str(outdir),
                    "--fps", "30",
                    "--json",
                ]
            )
            self.assertEqual(code, 0, stdout)
            summary = json.loads(stdout)
            self.assertTrue(summary["ok"])
            self.assertEqual(summary["source_kind"], "input_wav")
            self.assertIsNone(summary["synthetic_regression"])
            self.assertEqual(summary["selected"]["consumed_frames"], 2500)
            self.assertEqual(summary["selected"]["engine_now_ms"], 110)
            self.assertEqual(summary["selected"]["fixture_last_ms"], 110.0)
            self.assertEqual(_sha256(wav_path), before)
            metrics = json.loads((outdir / "lip_metrics.json").read_text("utf-8"))
            self.assertEqual(metrics["selected_stream"]["wav"]["sample_rate"], 24000)
            self.assertEqual(metrics["selected_stream"]["wav"]["channels"], 1)
            self.assertEqual(metrics["selected_stream"]["wav"]["frames"], 2500)
            all_text = "".join(
                (outdir / name).read_text("utf-8")
                for name in (
                    "lip_timeline.json", "lip_fixture.json",
                    "lip_metrics.json", "lip_comparison.svg",
                )
            )
            self.assertNotIn(str(wav_path), all_text)
            self.assertNotIn(str(td), all_text)
            # Read-only V04 checked regression materials (when present locally).
            checked = [CHECKED_WAV_DIR / "live01.wav", CHECKED_WAV_DIR / "live-final.wav"]
            if not all(p.is_file() for p in checked):
                self.skipTest("checked V04 WAV regression materials not present")
            for idx, path in enumerate(checked):
                h_before = _sha256(path)
                frames = len(load_pcm16_wav_24k_readonly(path)[0]) // 2
                expected_ticks = (frames + 239) // 240
                out_i = Path(td) / f"checked_{idx}"
                code_i, stdout_i, _ = self._run_cli(
                    [
                        "--input-wav", str(path),
                        "--output-dir", str(out_i),
                        "--fps", "30",
                        "--json",
                    ]
                )
                self.assertEqual(code_i, 0, stdout_i)
                sum_i = json.loads(stdout_i)
                self.assertTrue(sum_i["ok"])
                self.assertEqual(sum_i["selected"]["consumed_frames"], frames)
                self.assertEqual(sum_i["selected"]["engine_now_ms"], expected_ticks * 10)
                self.assertEqual(sum_i["selected"]["fixture_last_ms"], expected_ticks * 10.0)
                self.assertGreater(sum_i["selected"]["max_openness"], 0.1)
                self.assertGreater(sum_i["selected"]["raw_max_rms"], 0.01)
                self.assertEqual(sum_i["selected"]["final_openness"], 0.0)
                if DEFAULT_HELPER_PATH.is_file():
                    self.assertEqual(sum_i["native"]["status"], "verified")
                    self.assertTrue(sum_i["native"]["verified"])
                else:
                    self.assertEqual(sum_i["native"]["status"], "unavailable")
                    self.assertFalse(sum_i["native"]["verified"])
                fixture = json.loads((out_i / "lip_fixture.json").read_text("utf-8"))
                validate_avatar_lip_fixture(fixture)
                self.assertGreater(len(fixture["timeline"]), 10)
                self.assertEqual(fixture["timeline"][-1]["value"], 0.0)
                self.assertEqual(_sha256(path), h_before)


if __name__ == "__main__":
    unittest.main()
