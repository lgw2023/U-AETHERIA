import json
import struct
import subprocess
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from duplex_fixture import (
    TICK_BYTES_16K,
    TICK_BYTES_24K,
    OfflineDuplexFixture,
    make_default_echo_channel,
    place_16k_pcm_ticks,
    plan_rendered_24k_ticks,
)
from duplex_voice import (
    V10_DUPLEX_DIAGNOSTICS_SCHEMA,
    V10_INPUT_TICK_BYTES,
    V10_INPUT_TICK_FRAMES,
    V10_OUTPUT_TICK_BYTES,
    V10_OUTPUT_TICK_FRAMES,
    V10_TICK_MS,
    DuplexVoiceSession,
)
from demo_v10_duplex import (
    DEMO_REPORT_SCHEMA,
    DEMO_SUMMARY_SCHEMA,
    run_duplex_demo,
)
from echo_eval import synthetic_voice_pcm
from native_audio import DEFAULT_HELPER_PATH
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport
from voice_engine import PcmFormat, StalePlaybackError
from voice_session import VoiceSessionError


_SILENCE = b"\x00\x00" * V10_INPUT_TICK_FRAMES
_ZERO_24K = b"\x00\x00" * V10_OUTPUT_TICK_FRAMES


class _PollDeliverAsrTransport(ScriptedAsrTransport):
    def __init__(self, scripts):
        super().__init__(scripts, auto_emit=False)
        self.poll_calls = 0
        self.deliver_on_next_poll = False

    def poll(self) -> None:
        self.poll_calls += 1
        if self.deliver_on_next_poll:
            self.deliver_on_next_poll = False
            self.deliver_all()


def _remote_pcm(
    frames: int, *, seed: int = 1, amp: float = 0.35, env=(2.3, 4.7)
) -> bytes:
    return synthetic_voice_pcm(
        frames,
        sample_rate=24000,
        seed=seed,
        amp=amp,
        env_hz=env,
    )


def _make_session(
    *,
    backend: str = "python",
    helper_path=None,
    echo_enabled: bool = False,
    barge_in_enabled: bool = False,
    voice_enabled: bool = True,
    lip_capable: bool = True,
    scripts=None,
    audio_factory=None,
    auto_emit: bool = True,
    **kwargs,
):
    if scripts is None:
        scripts = [AsrScript(final="SYNTHETIC_V10_TEST")]
    if audio_factory is None:
        audio_factory = lambda segment, out_fmt: _remote_pcm(480)
    tts = SimulatedTransport(
        chunk_ms=20, audio_factory=audio_factory, plan_on_start=True
    )
    asr = ScriptedAsrTransport(list(scripts), auto_emit=auto_emit)
    session_kwargs = {
        "asr_transport": asr,
        "tts_transport": tts,
        "render_backend": backend,
        "helper_path": helper_path,
        "echo_enabled": echo_enabled,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "input_generation": 1,
        "input_turn_id": "v10-test-input",
        "session_id": "v10-test-session",
        "scope_id": "v10-test-scope",
        "character_id": "synthetic-character",
        "voice_enabled": voice_enabled,
        "lip_capable": lip_capable,
        "barge_in_enabled": barge_in_enabled,
    }
    session_kwargs.update(kwargs)
    return DuplexVoiceSession(**session_kwargs), asr, tts


class DuplexVoicePureTests(unittest.TestCase):
    def test_defaults_constructor_validation_strict_frames_and_manual_exclusion(self) -> None:
        session, _, _ = _make_session(
            voice_enabled=False,
            lip_capable=False,
            echo_enabled=False,
            barge_in_enabled=False,
        )
        try:
            self.assertEqual(session.render_backend, "python_silent")
            self.assertFalse(session.voice_enabled)
            self.assertFalse(session.lip_capable)
            self.assertIsNone(session.echo_processor)
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["schema"], V10_DUPLEX_DIAGNOSTICS_SCHEMA)
            self.assertEqual(diag["mode"], "strict_10ms_sync")
            self.assertEqual(diag["steps_completed"], 0)
            self.assertEqual(diag["rendered_24k_frames_total"], 0)
            self.assertEqual(diag["reference_16k_frames_total"], 0)
            self.assertEqual(diag["clock"]["engine_now_ms"], 0)
            self.assertEqual(diag["clock"]["asr_now_ms"], 0)
            self.assertFalse(diag["echo"]["effective_enabled"])
            self.assertEqual(diag["sink"]["rendered_frames_total"], 0)

            # Input is gated off by default (V09 opt-in preserved).
            with self.assertRaises(VoiceSessionError) as ctx:
                session.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "voice_disabled")
            self.assertEqual(session.duplex_diagnostics()["steps_completed"], 0)
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "voice_disabled"
                    for e in session.events
                )
            )

            session.set_voice_enabled(True)
            session.set_lip_capable(True)
            # Strict frame size/type rejection happens before any render/copy
            # side effect and leaves step/clock/reference counters unchanged.
            before_events = len(session.events)
            for bad in (b"", b"\x00" * 319, b"\x00" * 321):
                with self.assertRaises(VoiceSessionError) as ctx:
                    session.step(bad)
                self.assertEqual(
                    ctx.exception.code, "duplex_input_frame_size"
                )
            with self.assertRaises(TypeError):
                session.step(None)
            with self.assertRaises(TypeError):
                session.step("not-bytes")
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 0)
            self.assertEqual(diag["clock"]["engine_now_ms"], 0)
            self.assertEqual(diag["clock"]["asr_now_ms"], 0)
            self.assertEqual(diag["rendered_24k_frames_total"], 0)
            self.assertEqual(diag["reference_16k_frames_total"], 0)
            self.assertGreater(len(session.events), before_events)
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "duplex_input_frame_size"
                    for e in session.events
                )
            )
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "duplex_input_frame_invalid"
                    for e in session.events
                )
            )

            event = session.step(memoryview(_SILENCE))
            self.assertIsInstance(event, list)
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 1)
            self.assertEqual(diag["clock"]["engine_now_ms"], 10)
            self.assertEqual(diag["clock"]["asr_now_ms"], 10)
            self.assertEqual(diag["rendered_24k_frames_total"], 240)
            self.assertEqual(diag["reference_16k_frames_total"], 160)
            self.assertEqual(
                diag["last_step"]["silence_fill_frames_24k"], 240
            )

            # Original V09 drivers/manual reference are mutually exclusive
            # with the V10 strict step driver and leave counters untouched.
            for action in (
                lambda: session.advance(10),
                lambda: session.poll(),
                lambda: session.feed_input_pcm(_SILENCE),
                lambda: session.push_reference_pcm(_SILENCE),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    action()
                self.assertEqual(ctx.exception.code, "duplex_mode_active")
                self.assertTrue(
                    any(
                        e.type == "error"
                        and e.error_code == "duplex_mode_active"
                        for e in session.events
                    )
                )
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 1)
            self.assertEqual(diag["clock"]["engine_now_ms"], 10)
            self.assertEqual(diag["clock"]["asr_now_ms"], 10)
            self.assertFalse(diag["failed"])

            session.step(_SILENCE)
            self.assertEqual(session.duplex_diagnostics()["steps_completed"], 2)
            session.finish_input()
            self.assertTrue(session.duplex_diagnostics()["failed"] is False)
            with self.assertRaises(VoiceSessionError) as ctx:
                session.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "input_finished")
            self.assertEqual(session.duplex_diagnostics()["steps_completed"], 2)
            self.assertEqual(
                session.duplex_diagnostics()["clock"]["engine_now_ms"], 20
            )
        finally:
            session.close()
        with self.assertRaises(VoiceSessionError) as ctx:
            session.step(_SILENCE)
        self.assertEqual(ctx.exception.code, "closed")
        post = session.duplex_diagnostics()
        self.assertTrue(post["sink"]["closed"])
        self.assertTrue(session.closed)
        self.assertEqual(session.diagnostics()["close_errors"], 0)
        session.close()

        # Constructor validation and fixed format ownership.
        tts = SimulatedTransport(chunk_ms=20)
        asr = ScriptedAsrTransport([AsrScript()], auto_emit=True)
        base = {"asr_transport": asr, "tts_transport": tts}
        with self.assertRaises(ValueError):
            DuplexVoiceSession(**base, render_backend="other")
        with self.assertRaises(ValueError):
            DuplexVoiceSession(
                **base, helper_path="missing-helper-for-python"
            )
        with self.assertRaises(ValueError):
            DuplexVoiceSession(**base, sink=object())
        with self.assertRaises(ValueError):
            DuplexVoiceSession(**base, echo_processor=object())
        with self.assertRaises(ValueError):
            DuplexVoiceSession(**base, block_ms=20)
        with self.assertRaises(ValueError):
            DuplexVoiceSession(
                **base, output_format=PcmFormat(sample_rate=16000)
            )
        with self.assertRaises(ValueError):
            DuplexVoiceSession(
                **base, input_format=PcmFormat(sample_rate=24000)
            )
        for bad_limit in (0, 1, 319, -320, True, 320.0):
            with self.assertRaises(ValueError):
                DuplexVoiceSession(
                    **base, max_input_chunk_bytes=bad_limit
                )
        with self.assertRaises(ValueError):
            DuplexVoiceSession(
                **base,
                block_ms=10,
                output_format=PcmFormat(sample_rate=24000),
                input_format=PcmFormat(sample_rate=16000),
                render_backend="python",
                echo_enabled=False,
                voice_enabled=False,
                lip_capable=False,
                helper_path="x",
            )
        limited, _, _ = _make_session(
            echo_enabled=False, max_input_chunk_bytes=320
        )
        try:
            self.assertEqual(
                limited.duplex_diagnostics()["max_input_chunk_bytes"], 320
            )
            limited.step(_SILENCE)
            self.assertEqual(
                limited.duplex_diagnostics()["steps_completed"], 1
            )
        finally:
            limited.close()

    def test_pure_render_reference_counts_pause_underrun_partial_tail_and_consumption_lip(self) -> None:
        remote = _remote_pcm(840, seed=4, amp=0.4, env=(2.0, 4.0))
        session, _, tts = _make_session(
            echo_enabled=False,
            barge_in_enabled=False,
            lip_capable=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            session.start_text_turn("v10-partial-turn", arm_barge_in=False)
            session.append_text_segment("SYNTHETIC_V10_PARTIAL", "partial-1")
            tts.deliver_all()
            session.end_text_input()
            step_reports = []
            lip_audio_ticks = []
            all_events = []
            for index in range(8):
                if index == 1:
                    session.pause_output()
                if index == 2:
                    session.resume_output()
                if index == 4:
                    session.pause_output()
                if index == 5:
                    session.resume_output()
                events = session.step(_SILENCE)
                all_events.extend(events)
                step_reports.append(
                    dict(session.duplex_diagnostics()["last_step"])
                )
                if any(
                    e.type == "lip" and e.state == "audio" for e in events
                ):
                    lip_audio_ticks.append(index)
            self.assertEqual(
                [(s["source_frames_24k"], s["silence_fill_frames_24k"], s["paused"]) for s in step_reports],
                [
                    (240, 0, False),
                    (0, 240, True),
                    (240, 0, False),
                    (240, 0, False),
                    (0, 240, True),
                    (120, 120, False),
                    (0, 240, False),
                    (0, 240, False),
                ],
            )
            self.assertEqual(lip_audio_ticks, [0, 2, 3, 5])
            self.assertEqual(
                [
                    e.state
                    for e in all_events
                    if e.type == "lip" and e.state == "audio"
                ],
                ["audio"] * 4,
            )
            # Pause/underrun ticks never produce consumed audio/lip energy.
            for index in (1, 4, 6, 7):
                self.assertFalse(
                    any(
                        e.type == "lip" and e.state == "audio"
                        for e in all_events
                        if e.at_ms == (index + 1) * 10
                    )
                )
            self.assertGreater(
                max(
                    (e.lip_value or 0.0)
                    for e in all_events
                    if e.type == "lip" and e.state == "audio"
                ),
                0.0,
            )
            receipts = list(session.turn_receipts)
            self.assertEqual(len(receipts), 1)
            receipt = receipts[0]
            self.assertEqual(receipt.state, "completed")
            self.assertEqual(receipt.consumed_frames, 840)
            self.assertEqual(receipt.consumed_bytes, 1680)
            self.assertEqual(receipt.position_ms, 35.0)
            self.assertTrue(session.segment_receipts)
            self.assertEqual(
                max(
                    r.consumed_frames for r in session.segment_receipts
                ),
                840,
            )
            self.assertEqual(
                session.segment_receipts[-1].state, "completed"
            )
            self.assertEqual(session.current_mouth, 0.0)
            lip_events = [e for e in all_events if e.type == "lip"]
            self.assertEqual(lip_events[-1].state, "reset")
            self.assertEqual(lip_events[-1].lip_value, 0.0)
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 8)
            self.assertEqual(diag["rendered_24k_frames_total"], 8 * 240)
            self.assertEqual(diag["reference_16k_frames_total"], 8 * 160)
            self.assertEqual(diag["rendered_source_frames_total"], 840)
            self.assertEqual(diag["rendered_silence_frames_total"], 1080)
            self.assertEqual(diag["paused_ticks"], 2)
            self.assertEqual(diag["echo"]["effective_enabled"], False)
            self.assertEqual(diag["echo"]["bypass_frames"], 8)
            self.assertTrue(
                diag["clock"]["engine_now_ms"]
                == diag["clock"]["asr_now_ms"]
                == diag["clock"]["steps_clock_ms"]
                == 80
            )
            self.assertEqual(diag["sink"]["source_frames_consumed_total"], 840)
            self.assertEqual(
                diag["sink"]["paused_silence_frames_total"], 2 * 240
            )
            self.assertEqual(diag["sink"]["rendered_frames_total"], 8 * 240)
            self.assertEqual(
                diag["clock"]["expected_render_sample_time"], 8 * 240
            )
        finally:
            session.close()
        self.assertTrue(session.duplex_diagnostics()["sink"]["closed"])

    def test_pause_future_queued_audio_not_used_as_reference_and_manual_ref_rejected(self) -> None:
        remote = _remote_pcm(24 * 240, seed=1)
        planned_future = plan_rendered_24k_ticks(remote, total_ticks=10)
        fixture = OfflineDuplexFixture(
            rendered_24k_ticks=planned_future,
            channel=make_default_echo_channel(seed=2),
        )
        session, _, tts = _make_session(
            echo_enabled=True,
            barge_in_enabled=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            session.start_text_turn("v10-future-turn", arm_barge_in=True)
            session.append_text_segment("SYNTHETIC_V10_FUTURE", "future-1")
            tts.deliver_all()
            session.end_text_input()
            session.pause_output()
            all_events = []
            for frame in fixture.mic_ticks:
                all_events.extend(session.step(frame))
            diag = session.duplex_diagnostics()
            # Actual rendered reference is all silence while paused; queued
            # future source bytes must never enter the reference path.
            self.assertEqual(diag["rendered_source_frames_total"], 0)
            self.assertEqual(diag["rendered_silence_frames_total"], 10 * 240)
            self.assertEqual(diag["paused_ticks"], 10)
            self.assertEqual(diag["reference_16k_frames_total"], 10 * 160)
            self.assertEqual(diag["echo"]["processed_frames"], 10)
            self.assertEqual(diag["echo"]["modes"], {"active": 10})
            self.assertEqual(
                diag["last_step"]["source_frames_24k"], 0
            )
            self.assertEqual(
                diag["last_step"]["silence_fill_frames_24k"], 240
            )
            self.assertTrue(diag["last_step"]["paused"])
            # With zero reference, the fixture's hypothetical future-source
            # echo cannot be cancelled and triggers VAD/barge if armed.
            self.assertEqual(
                len(
                    [
                        e
                        for e in all_events
                        if e.type == "vad" and e.state == "speech_start"
                    ]
                ),
                1,
            )
            self.assertEqual(
                len(
                    [
                        e
                        for e in all_events
                        if e.type == "barge_in"
                        and e.state == "interrupted"
                    ]
                ),
                1,
            )
            receipt = session.turn_receipts[-1]
            self.assertEqual(receipt.state, "interrupted")
            self.assertEqual(receipt.consumed_frames, 0)
            self.assertEqual(receipt.reason, "barge_in")
            # Manual reference/drive APIs remain rejected even in this state.
            for action in (
                lambda: session.push_reference_pcm(_SILENCE),
                lambda: session.feed_input_pcm(_SILENCE),
                lambda: session.advance(10),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    action()
                self.assertEqual(ctx.exception.code, "duplex_mode_active")
            self.assertFalse(session.duplex_diagnostics()["failed"])
        finally:
            session.close()

    def test_echo_toggle_cancel_generation_and_clock_continuity(self) -> None:
        remote = _remote_pcm(20 * 240, seed=5)
        session, _, tts = _make_session(
            echo_enabled=True,
            barge_in_enabled=False,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            first = session.start_text_turn("v10-toggle-turn")
            session.append_text_segment("SYNTHETIC_V10_TOGGLE_1", "t1")
            tts.deliver_all()
            session.end_text_input()
            session.step(_SILENCE)
            session.step(_SILENCE)
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["echo"]["processed_frames"], 2)
            self.assertEqual(diag["clock"]["engine_now_ms"], 20)
            session.set_echo_enabled(False)
            session.step(_SILENCE)
            diag = session.duplex_diagnostics()
            self.assertFalse(diag["echo"]["effective_enabled"])
            self.assertEqual(diag["echo"]["bypass_frames"], 1)
            self.assertEqual(diag["clock"]["engine_now_ms"], 30)
            session.set_echo_enabled(True)
            session.step(_SILENCE)
            diag = session.duplex_diagnostics()
            self.assertTrue(diag["echo"]["effective_enabled"])
            self.assertEqual(diag["echo"]["processed_frames"], 3)
            self.assertEqual(diag["clock"]["engine_now_ms"], 40)
            self.assertEqual(diag["clock"]["asr_now_ms"], 40)
            self.assertEqual(diag["reference_16k_frames_total"], 4 * 160)

            # cancel_input resets input state without breaking strict clock.
            self.assertEqual(session.cancel_input("v10_cancel"), 0)
            session.step(_SILENCE)
            self.assertEqual(
                session.duplex_diagnostics()["clock"]["engine_now_ms"], 50
            )
            self.assertEqual(
                session.duplex_diagnostics()["reference_16k_frames_total"],
                5 * 160,
            )

            # Cancel old generation and reopen same business turn: echo
            # generation advances; old handle remains stale rejected.
            self.assertTrue(session.cancel_playback("v10_cancel_playback"))
            cancelled = session.turn_receipts[-1]
            self.assertEqual(cancelled.state, "cancelled")
            self.assertIsNone(session.active_playback_handle)
            gen_before = session.duplex_diagnostics()["echo"]["generation"]
            second = session.start_text_turn("v10-toggle-turn")
            self.assertEqual(second.turn_id, first.turn_id)
            self.assertGreater(second.playback_id, first.playback_id)
            self.assertGreater(
                session.duplex_diagnostics()["echo"]["generation"],
                gen_before,
            )
            session.append_text_segment("SYNTHETIC_V10_TOGGLE_2", "t2")
            tts.deliver_all()
            session.end_text_input()
            with self.assertRaises(StalePlaybackError):
                session.append_text_segment(
                    "STALE", "stale", handle=first
                )
            for _ in range(20):
                session.step(_SILENCE)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            diag = session.duplex_diagnostics()
            self.assertFalse(diag["failed"])
            self.assertEqual(
                diag["clock"]["engine_now_ms"],
                diag["clock"]["asr_now_ms"],
            )
            self.assertEqual(
                diag["rendered_24k_frames_total"],
                diag["steps_completed"] * 240,
            )
            self.assertEqual(
                diag["reference_16k_frames_total"],
                diag["steps_completed"] * 160,
            )
        finally:
            session.close()

    def test_render_clock_desync_and_echo_failure_fail_closed_without_input_advance(self) -> None:
        # External engine drive while idle: observer callback outside step and
        # clock desync are detected without feeding input.
        s1, _, _ = _make_session(echo_enabled=False)
        try:
            s1.playback_engine.advance(10)
            with self.assertRaises(VoiceSessionError) as ctx:
                s1.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "duplex_unexpected_render")
            self.assertTrue(s1.duplex_failed)
            self.assertTrue(s1.closed)
            with self.assertRaises(VoiceSessionError) as ctx2:
                s1.step(_SILENCE)
            self.assertEqual(ctx2.exception.code, "duplex_unexpected_render")
            diag = s1.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 0)
            self.assertEqual(diag["unexpected_render_callbacks"], 1)
            self.assertEqual(diag["rendered_24k_frames_total"], 0)
            self.assertEqual(diag["reference_16k_frames_total"], 0)
            self.assertEqual(diag["clock"]["engine_now_ms"], 10)
            self.assertEqual(diag["clock"]["asr_now_ms"], 0)
            self.assertFalse(diag["clock"]["unified"])
            self.assertEqual(diag["failure_code"], "duplex_unexpected_render")
            self.assertEqual(diag["failure_reason"], "rendered_block_outside_step")
            self.assertTrue(diag["terminated"])
            self.assertIsNone(s1.active_playback_handle)
            self.assertEqual(s1.current_mouth, 0.0)
            self.assertTrue(s1.input_pipeline.closed)
            self.assertTrue(diag["sink"]["closed"])
            self.assertEqual(s1.diagnostics()["close_errors"], 0)
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript") for e in s1.events
                )
            )
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "duplex_unexpected_render"
                    for e in s1.events
                )
            )
        finally:
            s1.close()
        s1.close()

        # External input-pipeline clock drive is also rejected before render.
        s2, _, _ = _make_session(echo_enabled=False)
        try:
            s2.input_pipeline.advance(10)
            with self.assertRaises(VoiceSessionError) as ctx:
                s2.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "duplex_clock_desync")
            self.assertTrue(s2.duplex_failed)
            self.assertTrue(s2.closed)
            with self.assertRaises(VoiceSessionError) as ctx2:
                s2.step(_SILENCE)
            self.assertEqual(ctx2.exception.code, "duplex_clock_desync")
            diag2 = s2.duplex_diagnostics()
            self.assertEqual(diag2["steps_completed"], 0)
            self.assertEqual(diag2["clock"]["engine_now_ms"], 0)
            self.assertEqual(diag2["clock"]["asr_now_ms"], 10)
            self.assertFalse(diag2["clock"]["unified"])
            self.assertEqual(diag2["failure_code"], "duplex_clock_desync")
            self.assertIsNone(s2.active_playback_handle)
            self.assertEqual(s2.current_mouth, 0.0)
            self.assertTrue(s2.input_pipeline.closed)
            self.assertTrue(diag2["sink"]["closed"])
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript") for e in s2.events
                )
            )
        finally:
            s2.close()
        s2.close()

        # Active playback sink render failure: engine fails the active turn,
        # V10 records render failure, and the mic input is never fed/retried.
        remote = _remote_pcm(480, seed=6)
        s3, _, tts3 = _make_session(
            echo_enabled=False,
            lip_capable=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            s3.start_text_turn("v10-render-fail")
            s3.append_text_segment("SYNTHETIC_V10_RENDER_FAIL", "rf1")
            tts3.deliver_all()
            s3.end_text_input()

            def broken_advance(ms):
                raise RuntimeError("synthetic render failure")

            s3._rendered_sink.advance = broken_advance  # type: ignore[method-assign]
            with self.assertRaises(VoiceSessionError) as ctx:
                s3.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "duplex_render_failed")
            self.assertTrue(s3.duplex_failed)
            self.assertTrue(s3.closed)
            self.assertIsNone(s3.active_playback_handle)
            self.assertEqual(s3.current_mouth, 0.0)
            self.assertTrue(s3.input_pipeline.closed)
            self.assertTrue(s3.playback_engine.diagnostics().closed)
            with self.assertRaises(VoiceSessionError) as ctx2:
                s3.step(_SILENCE)
            self.assertEqual(ctx2.exception.code, "duplex_render_failed")
            diag = s3.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 0)
            self.assertEqual(diag["rendered_24k_frames_total"], 0)
            self.assertEqual(diag["reference_16k_frames_total"], 0)
            self.assertEqual(diag["clock"]["engine_now_ms"], 0)
            self.assertEqual(diag["clock"]["asr_now_ms"], 0)
            self.assertEqual(s3.asr_results, [])
            self.assertEqual(diag["failure_code"], "duplex_render_failed")
            self.assertTrue(diag["terminated"])
            self.assertTrue(diag["sink"]["closed"])
            self.assertEqual(s3.diagnostics()["close_errors"], 0)
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript") for e in s3.events
                )
            )
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "duplex_render_failed"
                    for e in s3.events
                )
            )
        finally:
            s3.close()
        s3.close()

        # Echo processing failure after render/clock advance must not feed the
        # input frame or permit a duplicate retry.
        s4, _, tts4 = _make_session(
            echo_enabled=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            s4.start_text_turn("v10-echo-fail")
            s4.append_text_segment("SYNTHETIC_V10_ECHO_FAIL", "ef1")
            tts4.deliver_all()
            s4.end_text_input()

            def broken_echo(*args, **kwargs):
                raise RuntimeError("synthetic echo failure")

            s4.echo_processor.process_frame = broken_echo  # type: ignore[method-assign]
            with self.assertRaises(VoiceSessionError) as ctx:
                s4.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "duplex_echo_failed")
            self.assertTrue(s4.duplex_failed)
            self.assertTrue(s4.closed)
            with self.assertRaises(VoiceSessionError) as ctx2:
                s4.step(_SILENCE)
            self.assertEqual(ctx2.exception.code, "duplex_echo_failed")
            diag = s4.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 0)
            self.assertEqual(diag["rendered_24k_frames_total"], 0)
            self.assertEqual(diag["reference_16k_frames_total"], 0)
            self.assertEqual(diag["clock"]["engine_now_ms"], 10)
            self.assertEqual(diag["clock"]["asr_now_ms"], 0)
            self.assertFalse(diag["clock"]["unified"])
            self.assertEqual(diag["failure_code"], "duplex_echo_failed")
            self.assertIsNone(s4.active_playback_handle)
            self.assertEqual(s4.current_mouth, 0.0)
            self.assertTrue(s4.input_pipeline.closed)
            self.assertTrue(s4.echo_processor.closed)
            self.assertTrue(diag["sink"]["closed"])
            self.assertEqual(s4.asr_results, [])
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript") for e in s4.events
                )
            )
        finally:
            s4.close()
        s4.close()

    def test_fatal_failure_terminates_active_playback_lip_and_waiting_asr(self) -> None:
        remote = _remote_pcm(80 * 240, seed=2, env=(2.1, 4.1))
        near = synthetic_voice_pcm(
            200 * 16,
            sample_rate=16000,
            seed=9,
            amp=0.32,
            env_hz=(3.7, 5.9),
        )
        mic_ticks = [
            near[i * 320 : (i + 1) * 320] if i < 20 else _SILENCE
            for i in range(40)
        ]
        session, asr, tts = _make_session(
            echo_enabled=False,
            barge_in_enabled=False,
            lip_capable=True,
            scripts=[
                AsrScript(
                    partials=("SYNTH_PARTIAL",),
                    final="SYNTH_SHOULD_NOT_FINAL",
                )
            ],
            auto_emit=False,
            audio_factory=lambda segment, out_fmt: remote,
            asr_config=AsrConfig(final_timeout_ms=500),
        )
        try:
            session.start_text_turn("v10-fatal-active")
            session.append_text_segment("SYNTHETIC_V10_FATAL", "fatal-1")
            tts.deliver_all()
            session.end_text_input()
            for tick in range(30):
                session.step(mic_ticks[tick])
            self.assertIsNotNone(session.active_playback_handle)
            self.assertGreater(session.current_mouth, 0.0)
            self.assertEqual(asr.end_audio_counts, ((1, 1),))
            self.assertTrue(asr.active_generations)
            before_diag = session.duplex_diagnostics()
            self.assertEqual(before_diag["clock"]["engine_now_ms"], 300)
            self.assertEqual(before_diag["clock"]["asr_now_ms"], 300)
            asr_clock_before = session.input_pipeline.asr.now_ms
            end_calls_before = asr.end_audio_counts
            self.assertEqual(
                [
                    e
                    for e in session.events
                    if e.type == "transcript" and e.is_final
                ],
                [],
            )

            with patch(
                "duplex_voice.resample_24k_to_16k",
                side_effect=RuntimeError("synthetic resample failure"),
            ):
                with self.assertRaises(VoiceSessionError) as ctx:
                    session.step(mic_ticks[30])
            self.assertEqual(
                ctx.exception.code, "duplex_reference_resample_failed"
            )
            self.assertTrue(session.closed)
            self.assertTrue(session.duplex_failed)
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertFalse(session.voice_enabled)
            self.assertFalse(session.lip_capable)
            self.assertTrue(session.input_pipeline.closed)
            self.assertTrue(asr.closed)
            self.assertEqual(
                session.input_pipeline.asr.now_ms, asr_clock_before
            )
            self.assertEqual(asr.end_audio_counts, end_calls_before)
            self.assertEqual(asr.active_generations, ())
            self.assertFalse(
                any(
                    e.type == "transcript"
                    and (e.is_final or e.state == "completed")
                    for e in session.events
                )
            )
            self.assertEqual(
                [r.state for r in session.asr_results if r.is_final], []
            )
            self.assertEqual(session.asr_results[-1].state, "cancelled")
            self.assertEqual(
                session.asr_results[-1].reason, "session_closed"
            )
            self.assertEqual(session.turn_receipts[-1].state, "cancelled")
            self.assertEqual(
                session.turn_receipts[-1].reason, "engine_closed"
            )
            self.assertTrue(
                any(
                    e.type == "lip"
                    and e.state == "reset"
                    and e.lip_value == 0.0
                    for e in session.events
                )
            )
            diag = session.duplex_diagnostics()
            self.assertEqual(
                diag["failure_code"], "duplex_reference_resample_failed"
            )
            self.assertEqual(diag["failure_reason"], "resample_exception")
            self.assertTrue(diag["terminated"])
            self.assertTrue(diag["closed"])
            self.assertEqual(diag["steps_completed"], 30)
            self.assertEqual(diag["drain_ticks_completed"], 0)
            self.assertEqual(diag["rendered_24k_frames_total"], 30 * 240)
            self.assertEqual(diag["reference_16k_frames_total"], 30 * 160)
            self.assertEqual(diag["clock"]["engine_now_ms"], 310)
            self.assertEqual(diag["clock"]["asr_now_ms"], 300)
            self.assertFalse(diag["clock"]["unified"])
            self.assertFalse(diag["drain"]["pending_active_playback"])
            self.assertEqual(diag["drain"]["pending_asr_active"], 0)
            self.assertTrue(diag["sink"]["closed"])
            self.assertEqual(session.diagnostics()["close_errors"], 0)
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "duplex_reference_resample_failed"
                    for e in session.events
                )
            )
            for action in (
                lambda: session.step(mic_ticks[0]),
                lambda: session.drain(10),
                lambda: session.finish_input(),
                lambda: session.start_text_turn("after-fatal"),
                lambda: session.append_text_segment("X", "x"),
                lambda: session.end_text_input(),
                lambda: session.cancel_playback("after-fatal"),
                lambda: session.arm_barge_in(),
                lambda: session.set_voice_enabled(False),
                lambda: session.set_lip_capable(False),
                lambda: session.set_echo_enabled(False),
                lambda: session.pause_output(),
            ):
                with self.assertRaises(VoiceSessionError) as reject:
                    action()
                self.assertEqual(
                    reject.exception.code,
                    "duplex_reference_resample_failed",
                )
        finally:
            session.close()
        session.close()
        post = session.duplex_diagnostics()
        self.assertEqual(
            post["failure_code"], "duplex_reference_resample_failed"
        )
        self.assertTrue(post["sink"]["closed"])
        self.assertEqual(session.diagnostics()["close_errors"], 0)

    def test_explicit_echo_enabled_unusable_fails_closed_without_vad_bypass(self) -> None:
        remote = _remote_pcm(1200, seed=12)
        speech = synthetic_voice_pcm(
            160, sample_rate=16000, seed=13, amp=0.8
        )
        s1, _, tts1 = _make_session(
            echo_enabled=True,
            lip_capable=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            s1.start_text_turn("v10-echo-closed")
            s1.append_text_segment("SYNTHETIC_V10_ECHO_CLOSED", "ec1")
            tts1.deliver_all()
            s1.end_text_input()
            s1.step(_SILENCE)
            self.assertIsNotNone(s1.active_playback_handle)
            self.assertGreater(s1.current_mouth, 0.0)
            s1.echo_processor.close()
            self.assertTrue(
                s1.duplex_diagnostics()["echo"]["requested_enabled"]
            )
            self.assertFalse(
                s1.duplex_diagnostics()["echo"]["effective_enabled"]
            )
            before_vad = len(
                [e for e in s1.events if e.type == "vad"]
            )
            before_tx = len(
                [e for e in s1.events if e.type == "transcript"]
            )
            with self.assertRaises(VoiceSessionError) as ctx:
                s1.step(speech)
            self.assertEqual(ctx.exception.code, "duplex_echo_unavailable")
            diag = s1.duplex_diagnostics()
            self.assertTrue(s1.closed)
            self.assertEqual(diag["failure_code"], "duplex_echo_unavailable")
            self.assertEqual(
                diag["failure_reason"], "echo_processor_closed"
            )
            self.assertIsNone(s1.active_playback_handle)
            self.assertEqual(s1.current_mouth, 0.0)
            self.assertTrue(s1.input_pipeline.closed)
            self.assertTrue(s1.echo_processor.closed)
            self.assertTrue(diag["sink"]["closed"])
            self.assertEqual(
                len([e for e in s1.events if e.type == "vad"]), before_vad
            )
            self.assertEqual(
                len([e for e in s1.events if e.type == "transcript"]),
                before_tx,
            )
            self.assertFalse(
                any(
                    e.type == "transcript"
                    and (e.is_final or e.state == "completed")
                    for e in s1.events
                )
            )
        finally:
            s1.close()
        s1.close()

        s2, _, tts2 = _make_session(
            echo_enabled=True,
            lip_capable=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            def broken_begin_generation(*args, **kwargs):
                raise RuntimeError("synthetic generation failure")

            s2.echo_processor.begin_generation = broken_begin_generation  # type: ignore[method-assign]
            s2.start_text_turn("v10-echo-gen-fail")
            self.assertFalse(s2.duplex_failed)
            self.assertTrue(
                any(
                    e.type == "error"
                    and e.error_code == "echo_generation_failed"
                    for e in s2.events
                )
            )
            before_vad = len(
                [e for e in s2.events if e.type == "vad"]
            )
            with self.assertRaises(VoiceSessionError) as ctx:
                s2.step(speech)
            self.assertEqual(ctx.exception.code, "duplex_echo_unavailable")
            diag = s2.duplex_diagnostics()
            self.assertTrue(s2.closed)
            self.assertEqual(
                diag["failure_reason"],
                "echo_processing_or_generation_error",
            )
            self.assertIsNone(s2.active_playback_handle)
            self.assertEqual(s2.current_mouth, 0.0)
            self.assertTrue(s2.input_pipeline.closed)
            self.assertTrue(s2.echo_processor.closed)
            self.assertTrue(diag["sink"]["closed"])
            self.assertEqual(
                len([e for e in s2.events if e.type == "vad"]), before_vad
            )
            self.assertFalse(
                any(
                    e.type == "transcript"
                    and (e.is_final or e.state == "completed")
                    for e in s2.events
                )
            )
        finally:
            s2.close()
        s2.close()

    def test_render_sample_time_missing_invalid_and_discontinuity_fatal(self) -> None:
        base_remote = _remote_pcm(4 * 240, seed=14)
        cases = [
            (
                {"sample_time_before": None},
                "sample_time_missing_or_invalid",
            ),
            (
                {"sample_time_after": None},
                "sample_time_missing_or_invalid",
            ),
            (
                {"sample_time_before": True},
                "sample_time_missing_or_invalid",
            ),
            (
                {"sample_time_after": 241},
                "sample_time_delta_mismatch",
            ),
            (
                {"sample_time_before": 1, "sample_time_after": 241},
                "sample_time_discontinuous",
            ),
        ]
        for changes, reason in cases:
            session, _, tts = _make_session(
                echo_enabled=False,
                lip_capable=True,
                audio_factory=lambda segment, out_fmt: base_remote,
            )
            try:
                session.start_text_turn("v10-sample-time")
                session.append_text_segment("SYNTHETIC_V10_TIME", "st1")
                tts.deliver_all()
                session.end_text_input()
                sink = session._rendered_sink
                orig_observer = sink._v10_observer

                def wrap_observer(block, _orig=orig_observer, _changes=changes):
                    _orig(replace(block, **_changes))

                sink._v10_observer = wrap_observer  # type: ignore[method-assign]
                with self.assertRaises(VoiceSessionError) as ctx:
                    session.step(_SILENCE)
                self.assertEqual(
                    ctx.exception.code, "duplex_render_clock_invalid"
                )
                self.assertTrue(session.closed)
                self.assertTrue(session.duplex_failed)
                diag = session.duplex_diagnostics()
                self.assertEqual(
                    diag["failure_code"], "duplex_render_clock_invalid"
                )
                self.assertEqual(diag["failure_reason"], reason)
                self.assertIsNone(session.active_playback_handle)
                self.assertEqual(session.current_mouth, 0.0)
                self.assertTrue(session.input_pipeline.closed)
                self.assertTrue(diag["sink"]["closed"])
                self.assertEqual(diag["steps_completed"], 0)
                self.assertEqual(diag["rendered_24k_frames_total"], 0)
                self.assertEqual(diag["reference_16k_frames_total"], 0)
                self.assertFalse(
                    any(
                        e.type in ("vad", "transcript")
                        for e in session.events
                    )
                )
                with self.assertRaises(VoiceSessionError) as again:
                    session.step(_SILENCE)
                self.assertEqual(
                    again.exception.code, "duplex_render_clock_invalid"
                )
            finally:
                session.close()
            session.close()

        session, _, tts = _make_session(
            echo_enabled=False,
            lip_capable=True,
            audio_factory=lambda segment, out_fmt: base_remote,
        )
        try:
            session.start_text_turn("v10-cross-frame")
            session.append_text_segment("SYNTHETIC_V10_CROSS", "cf1")
            tts.deliver_all()
            session.end_text_input()
            session.step(_SILENCE)
            self.assertEqual(
                session.duplex_diagnostics()["clock"][
                    "expected_render_sample_time"
                ],
                240,
            )
            sink = session._rendered_sink
            orig_observer = sink._v10_observer

            def wrap_cross(block):
                orig_observer(
                    replace(
                        block,
                        sample_time_before=0,
                        sample_time_after=240,
                    )
                )

            sink._v10_observer = wrap_cross  # type: ignore[method-assign]
            with self.assertRaises(VoiceSessionError) as ctx:
                session.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "duplex_render_clock_invalid")
            diag = session.duplex_diagnostics()
            self.assertEqual(
                diag["failure_reason"], "sample_time_discontinuous"
            )
            self.assertEqual(diag["steps_completed"], 1)
            self.assertEqual(diag["rendered_24k_frames_total"], 240)
            self.assertEqual(diag["reference_16k_frames_total"], 160)
            self.assertTrue(session.closed)
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript")
                    for e in session.events
                )
            )
        finally:
            session.close()

    def test_finish_input_drain_output_asr_timeout_and_subsequent_submission(self) -> None:
        remote = _remote_pcm(20 * 240, seed=2, env=(2.1, 4.1))
        near = synthetic_voice_pcm(
            150 * 16,
            sample_rate=16000,
            seed=9,
            amp=0.32,
            env_hz=(3.7, 5.9),
        )
        mic_ticks = [near[i * 320 : (i + 1) * 320] for i in range(15)]
        session, asr, tts = _make_session(
            echo_enabled=True,
            barge_in_enabled=False,
            lip_capable=True,
            scripts=[
                AsrScript(
                    partials=("SYNTH_PARTIAL",),
                    final="SYNTH_SHOULD_TIME_OUT",
                )
            ],
            auto_emit=False,
            audio_factory=lambda segment, out_fmt: remote,
            asr_config=AsrConfig(final_timeout_ms=50),
        )
        try:
            session.start_text_turn("v10-drain-turn")
            session.append_text_segment("SYNTHETIC_V10_DRAIN", "d1")
            tts.deliver_all()
            session.end_text_input()
            for frame in mic_ticks:
                session.step(frame)
            self.assertIsNotNone(session.active_playback_handle)
            self.assertGreater(session.current_mouth, 0.0)
            self.assertTrue(asr.active_generations)
            self.assertEqual(
                session.duplex_diagnostics()["clock"]["engine_now_ms"], 150
            )
            with self.assertRaises(VoiceSessionError) as ctx:
                session.drain(10)
            self.assertEqual(ctx.exception.code, "duplex_drain_input_open")
            self.assertEqual(
                session.duplex_diagnostics()["steps_completed"], 15
            )
            self.assertEqual(
                session.duplex_diagnostics()["clock"]["engine_now_ms"], 150
            )
            finished = session.finish_input()
            self.assertTrue(
                any(
                    e.type == "vad" and e.state == "speech_end"
                    for e in finished
                )
            )
            self.assertEqual(asr.end_audio_counts, ((1, 1),))
            with self.assertRaises(VoiceSessionError) as ctx:
                session.step(mic_ticks[0])
            self.assertEqual(ctx.exception.code, "input_finished")
            self.assertEqual(
                session.duplex_diagnostics()["steps_completed"], 15
            )
            for bad_ms in (0, 15, -10, True):
                with self.assertRaises(ValueError):
                    session.drain(bad_ms)
            with self.assertRaises(VoiceSessionError) as ctx:
                session.drain(60010)
            self.assertEqual(ctx.exception.code, "clock_advance_limit")
            self.assertEqual(
                session.duplex_diagnostics()["drain_ticks_completed"], 0
            )
            probe_diag = session.duplex_diagnostics()
            ref_before = probe_diag["reference_16k_frames_total"]
            echo_before = probe_diag["echo"]["processed_frames"]

            drained = session.drain(60)
            self.assertTrue(
                any(
                    e.type == "turn_receipt"
                    and e.state == "completed"
                    and e.turn_id == "v10-drain-turn"
                    for e in drained
                )
            )
            timeout_tx = [
                e
                for e in drained
                if e.type == "transcript"
                and e.state == "failed"
                and e.reason == "asr_timeout"
            ]
            self.assertEqual(len(timeout_tx), 1)
            self.assertFalse(timeout_tx[0].is_final)
            self.assertNotIn(
                "SYNTH_SHOULD_TIME_OUT",
                [
                    e.text
                    for e in session.events
                    if e.type == "transcript"
                ],
            )
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 15)
            self.assertEqual(diag["drain_ticks_completed"], 6)
            self.assertEqual(diag["total_ticks_completed"], 21)
            self.assertEqual(diag["clock"]["engine_now_ms"], 210)
            self.assertEqual(diag["clock"]["asr_now_ms"], 210)
            self.assertEqual(diag["clock"]["steps_clock_ms"], 210)
            self.assertTrue(diag["clock"]["unified"])
            self.assertEqual(diag["rendered_24k_frames_total"], 21 * 240)
            self.assertEqual(diag["reference_16k_frames_total"], ref_before)
            self.assertEqual(
                diag["reference_16k_frames_total"], 15 * 160
            )
            self.assertEqual(
                diag["echo"]["processed_frames"], echo_before
            )
            self.assertEqual(diag["echo"]["processed_frames"], 15)
            self.assertEqual(diag["echo"]["bypass_frames"], 0)
            self.assertEqual(diag["rendered_source_frames_total"], 4800)
            self.assertEqual(diag["rendered_silence_frames_total"], 240)
            self.assertEqual(
                diag["last_drain_tick"]["reference_frames_16k"], 0
            )
            self.assertFalse(diag["last_drain_tick"]["echo_applied"])
            self.assertFalse(diag["drain"]["pending_active_playback"])
            self.assertFalse(diag["drain"]["pending_asr_active"])
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            self.assertEqual(
                session.turn_receipts[-1].consumed_frames, 4800
            )
            self.assertEqual(
                [(r.state, r.reason) for r in session.asr_results],
                [("failed", "asr_timeout")],
            )
            self.assertEqual(
                session.duplex_diagnostics()["last_step"]["clock_ms"], 150
            )

            session.start_text_turn("v10-after-finish")
            session.append_text_segment("SYNTHETIC_V10_AFTER", "after-1")
            tts.deliver_all()
            session.end_text_input()
            with self.assertRaises(VoiceSessionError) as ctx:
                session.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "input_finished")
            after_events = session.drain(210)
            self.assertTrue(
                any(
                    e.type == "turn_receipt"
                    and e.state == "completed"
                    and e.turn_id == "v10-after-finish"
                    for e in after_events
                )
            )
            after_diag = session.duplex_diagnostics()
            self.assertEqual(after_diag["steps_completed"], 15)
            self.assertEqual(after_diag["drain_ticks_completed"], 27)
            self.assertEqual(after_diag["total_ticks_completed"], 42)
            self.assertEqual(after_diag["clock"]["engine_now_ms"], 420)
            self.assertEqual(after_diag["clock"]["asr_now_ms"], 420)
            self.assertTrue(after_diag["clock"]["unified"])
            self.assertEqual(
                after_diag["reference_16k_frames_total"], 15 * 160
            )
            self.assertEqual(
                after_diag["echo"]["processed_frames"], 15
            )
            self.assertEqual(
                after_diag["rendered_24k_frames_total"], 42 * 240
            )
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            self.assertEqual(
                session.turn_receipts[-1].consumed_frames, 4800
            )
        finally:
            session.close()

        poll_asr = _PollDeliverAsrTransport(
            [AsrScript(final="SYNTH_POLL_FINAL")]
        )
        tts2 = SimulatedTransport(
            chunk_ms=20,
            plan_on_start=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        session2 = DuplexVoiceSession(
            asr_transport=poll_asr,
            tts_transport=tts2,
            echo_enabled=False,
            voice_enabled=True,
            lip_capable=True,
            barge_in_enabled=False,
            vad_config=V06_VAD_CONFIG,
            asr_config=AsrConfig(final_timeout_ms=500),
        )
        try:
            session2.start_text_turn("v10-poll-final")
            session2.append_text_segment("SYNTHETIC_V10_POLL", "p1")
            tts2.deliver_all()
            session2.end_text_input()
            for frame in mic_ticks[:10]:
                session2.step(frame)
            self.assertTrue(poll_asr.active_generations)
            session2.finish_input()
            self.assertTrue(poll_asr.active_generations)
            poll_asr.deliver_on_next_poll = True
            events = session2.drain(10)
            self.assertGreaterEqual(poll_asr.poll_calls, 1)
            final_events = [
                e
                for e in events
                if e.type == "transcript"
                and e.is_final
                and e.state == "completed"
            ]
            self.assertEqual(len(final_events), 1)
            self.assertEqual(final_events[0].text, "SYNTH_POLL_FINAL")
            diag2 = session2.duplex_diagnostics()
            self.assertEqual(diag2["clock"]["engine_now_ms"], 110)
            self.assertEqual(diag2["clock"]["asr_now_ms"], 110)
            self.assertTrue(diag2["clock"]["unified"])
            self.assertEqual(diag2["reference_16k_frames_total"], 10 * 160)
            session2.drain(100)
            self.assertIsNone(session2.active_playback_handle)
            self.assertEqual(session2.current_mouth, 0.0)
            self.assertEqual(session2.turn_receipts[-1].state, "completed")
        finally:
            session2.close()

        # Fatal render failure during drain also fails closed cleanly.
        session3, _, tts3 = _make_session(
            echo_enabled=False,
            lip_capable=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            session3.start_text_turn("v10-drain-fail")
            session3.append_text_segment("SYNTHETIC_V10_DRAIN_FAIL", "df1")
            tts3.deliver_all()
            session3.end_text_input()
            session3.finish_input()

            def broken_advance(ms):
                raise RuntimeError("synthetic drain render failure")

            session3._rendered_sink.advance = broken_advance  # type: ignore[method-assign]
            with self.assertRaises(VoiceSessionError) as ctx:
                session3.drain(10)
            self.assertEqual(ctx.exception.code, "duplex_render_failed")
            self.assertTrue(session3.closed)
            self.assertIsNone(session3.active_playback_handle)
            self.assertEqual(session3.current_mouth, 0.0)
            self.assertTrue(session3.input_pipeline.closed)
            self.assertTrue(
                session3.duplex_diagnostics()["sink"]["closed"]
            )
            self.assertEqual(
                session3.duplex_diagnostics()["failure_code"],
                "duplex_render_failed",
            )
            with self.assertRaises(VoiceSessionError) as again:
                session3.drain(10)
            self.assertEqual(again.exception.code, "duplex_render_failed")
        finally:
            session3.close()
        session3.close()

    def test_cross_session_revoke_close_and_callback_reentrancy_bounded(self) -> None:
        # Two sessions with identical IDs/turns remain isolated.
        a, _, tts_a = _make_session(
            echo_enabled=False,
            audio_factory=lambda segment, out_fmt: _remote_pcm(1200, seed=7),
            session_id="same-id",
            scope_id="same-scope",
        )
        b, _, tts_b = _make_session(
            echo_enabled=False,
            audio_factory=lambda segment, out_fmt: _remote_pcm(1200, seed=8),
            session_id="same-id",
            scope_id="same-scope",
        )
        try:
            ha = a.start_text_turn("same-business")
            hb = b.start_text_turn("same-business")
            self.assertEqual(ha, hb)
            self.assertIsNot(ha, hb)
            a.append_text_segment("A", "a1")
            tts_a.deliver_all()
            a.end_text_input()
            b.append_text_segment("B", "b1")
            tts_b.deliver_all()
            b.end_text_input()
            a.step(_SILENCE)
            self.assertEqual(
                a.duplex_diagnostics()["steps_completed"], 1
            )
            self.assertEqual(
                b.duplex_diagnostics()["steps_completed"], 0
            )
            with self.assertRaises(StalePlaybackError):
                b.append_text_segment("BAD", "bad", handle=ha)
            b.step(_SILENCE)
            self.assertEqual(
                b.duplex_diagnostics()["steps_completed"], 1
            )

            # revoke clears active work and blocks steps/input with no clock.
            a.revoke("v10_revoke")
            with self.assertRaises(VoiceSessionError) as ctx:
                a.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "revoked")
            self.assertIsNone(a.active_playback_handle)
            self.assertEqual(a.current_mouth, 0.0)
            self.assertEqual(
                a.duplex_diagnostics()["clock"]["engine_now_ms"], 10
            )
            a.close()
            # Closing A does not affect B.
            b.step(_SILENCE)
            self.assertEqual(
                b.duplex_diagnostics()["steps_completed"], 2
            )
        finally:
            a.close()
            b.close()
        self.assertTrue(a.closed)
        self.assertTrue(b.closed)
        self.assertEqual(a.diagnostics()["close_errors"], 0)
        self.assertEqual(b.diagnostics()["close_errors"], 0)
        self.assertTrue(b.duplex_diagnostics()["sink"]["closed"])

        # Close active session directly is idempotent and cleans resources.
        c, _, tts_c = _make_session(
            echo_enabled=False,
            audio_factory=lambda segment, out_fmt: _remote_pcm(480, seed=9),
        )
        try:
            c.start_text_turn("close-active")
            c.append_text_segment("C", "c1")
            tts_c.deliver_all()
            c.end_text_input()
            c.step(_SILENCE)
        finally:
            c.close()
        c.close()
        self.assertTrue(c.closed)
        self.assertIsNone(c.active_playback_handle)
        self.assertEqual(c.current_mouth, 0.0)
        self.assertEqual(c.diagnostics()["close_errors"], 0)
        self.assertTrue(c.duplex_diagnostics()["sink"]["closed"])

        # Callback reentrancy is contained (no nested step/mutation) and
        # bounded event/history limits truncate safely.
        attempts = []
        callback_done = {"value": False}
        holder = {}

        def on_event(event) -> None:
            if callback_done["value"]:
                return
            callback_done["value"] = True
            for name, action in (
                ("step", lambda: holder["s"].step(_SILENCE)),
                ("advance", lambda: holder["s"].advance(10)),
                (
                    "feed",
                    lambda: holder["s"].feed_input_pcm(_SILENCE),
                ),
                ("turn", lambda: holder["s"].start_text_turn("nested")),
            ):
                try:
                    action()
                except VoiceSessionError as exc:
                    attempts.append((name, exc.code))
            raise RuntimeError("synthetic callback reentrancy attempt")

        cb, _, tts_cb = _make_session(
            echo_enabled=False,
            audio_factory=lambda segment, out_fmt: _remote_pcm(1200, seed=10),
            on_event=on_event,
            max_events=3,
            max_lipsync_history=2,
            max_segment_receipts=2,
            max_turn_receipts=1,
            max_asr_results=1,
        )
        holder["s"] = cb
        try:
            cb.start_text_turn("cb-turn")
            cb.append_text_segment("SYNTHETIC_V10_CB", "cb1")
            tts_cb.deliver_all()
            cb.end_text_input()
            for _ in range(5):
                cb.step(_SILENCE)
            self.assertEqual(
                attempts,
                [
                    ("step", "callback_reentrant"),
                    ("advance", "callback_reentrant"),
                    ("feed", "callback_reentrant"),
                    ("turn", "callback_reentrant"),
                ],
            )
            self.assertGreater(
                cb.diagnostics()["event_callback_errors"], 0
            )
            self.assertFalse(cb.duplex_failed)
            self.assertEqual(cb.duplex_diagnostics()["steps_completed"], 5)
            self.assertEqual(
                cb.duplex_diagnostics()["clock"]["engine_now_ms"], 50
            )
            self.assertLessEqual(len(cb.events), 3)
            self.assertGreater(cb.diagnostics()["events_truncated"], 0)
            self.assertEqual(cb._rendered_blocks, [])
            histories = cb.diagnostics()["histories"]
            self.assertLessEqual(histories["events"]["retained"], 3)
            self.assertLessEqual(histories["turn_receipts"]["retained"], 1)
            self.assertLessEqual(
                histories["segment_receipts"]["retained"], 2
            )
            self.assertLessEqual(histories["asr_results"]["retained"], 1)
            self.assertLessEqual(
                histories["lipsync_cues"]["retained"], 2
            )
        finally:
            cb.close()

    def test_pure_demo_summary_gates_and_sanitization(self) -> None:
        report = run_duplex_demo(backend="python_silent")
        self.assertEqual(report["schema"], DEMO_REPORT_SCHEMA)
        self.assertTrue(report["ok"])
        self.assertEqual(report["backend"], "python_silent")
        summary = report["summary"]
        self.assertEqual(summary["schema"], DEMO_SUMMARY_SCHEMA)
        self.assertTrue(
            summary["comparison_basis"][
                "post_interrupt_fixture_input_is_not_real_feedback"
            ]
        )
        self.assertEqual(
            summary["comparison_basis"]["core_metric"],
            "first_barge_in_before_any_interrupt",
        )
        baseline = summary["echo_only"]["baseline_unsuppressed"]
        suppressed = summary["echo_only"]["suppressed_v07"]
        self.assertFalse(baseline["echo_effective"])
        self.assertGreater(baseline["events"]["barge_interrupt_count"], 0)
        self.assertGreater(baseline["events"]["speech_start_count"], 0)
        self.assertTrue(baseline["playback_interrupted"])
        self.assertTrue(suppressed["echo_effective"])
        self.assertEqual(suppressed["events"]["speech_start_count"], 0)
        self.assertEqual(suppressed["events"]["barge_interrupt_count"], 0)
        self.assertEqual(suppressed["events"]["transcript_final_count"], 0)
        self.assertTrue(suppressed["playback_completed"])
        self.assertEqual(suppressed["completed_consumed_frames"], 14040)
        self.assertEqual(suppressed["rendered_source_frames_total"], 14040)
        self.assertEqual(suppressed["rendered_silence_frames_total"], 2760)
        self.assertEqual(suppressed["paused_ticks"], 2)
        self.assertEqual(suppressed["echo_processed_frames"], 70)
        self.assertEqual(suppressed["echo_modes"], {"active": 70})
        self.assertGreater(suppressed["max_lip"], 0.0)
        self.assertEqual(suppressed["last_lip_state"], "reset")
        self.assertEqual(suppressed["last_lip_value"], 0.0)
        dt = summary["double_talk_recovery"]
        self.assertEqual(
            dt["double_talk"]["events"]["barge_interrupt_count"], 1
        )
        self.assertEqual(
            dt["double_talk"]["events"]["transcript_final_count"], 1
        )
        self.assertIn(
            "SYNTHETIC_V10_NEAR_FINAL",
            dt["double_talk"]["events"]["transcript_texts"],
        )
        self.assertGreaterEqual(
            dt["double_talk"]["events"]["first_barge_ms"], 300.0
        )
        self.assertEqual(
            dt["double_talk"]["interrupted_receipt"]["consumed_frames"], 8160
        )
        self.assertEqual(dt["double_talk"]["clock_before_recovery_ms"], 640)
        self.assertTrue(dt["double_talk"]["stale_old_handle_rejected"])
        self.assertTrue(dt["recovery"]["same_business_turn_id"])
        self.assertEqual(dt["recovery"]["receipt"]["state"], "completed")
        self.assertEqual(dt["recovery"]["receipt"]["consumed_frames"], 7200)
        self.assertEqual(dt["recovery"]["events"]["barge_interrupt_count"], 0)
        self.assertEqual(dt["recovery"]["events"]["speech_start_count"], 0)
        self.assertTrue(dt["recovery"]["late_old_transport_chunk_dropped"])
        self.assertEqual(dt["recovery"]["echo_processed_frames_phase"], 30)
        self.assertGreater(dt["recovery"]["max_lip"], 0.0)
        self.assertEqual(dt["recovery"]["last_lip_state"], "reset")
        self.assertEqual(dt["recovery"]["last_lip_value"], 0.0)
        self.assertEqual(dt["echo"]["processed_frames_total"], 94)
        self.assertEqual(dt["echo"]["modes"], {"active": 94})
        self.assertEqual(dt["echo"]["generation_final"], 3)
        self.assertEqual(dt["rendered_source_frames_total"], 15360)
        self.assertEqual(dt["rendered_silence_frames_total"], 7200)
        self.assertTrue(
            dt["clock_and_reference_total"]["exact_counts_and_clock"]
        )
        self.assertEqual(
            dt["clock_and_reference_total"]["steps_completed"], 94
        )
        self.assertEqual(
            dt["clock_and_reference_total"]["reference_16k_frames_total"],
            94 * 160,
        )
        ref = summary["reference_and_clock"]
        self.assertTrue(ref["all_exact_counts_and_clock"])
        self.assertTrue(ref["sample_time_continuous"])
        self.assertEqual(ref["total_steps"], 234)
        self.assertEqual(ref["total_reference_16k_frames"], 234 * 160)
        self.assertEqual(ref["total_rendered_24k_frames"], 234 * 240)
        self.assertTrue(summary["resource"]["all_sessions_closed"])
        self.assertTrue(summary["resource"]["all_sink_cleanup_ok"])
        raw = json.dumps(report, ensure_ascii=False)
        for forbidden in (
            '"pcm"',
            "/Volumes",
            "live01",
            "live-final",
            "DASHSCOPE",
            "API_KEY",
            "helper_path",
        ):
            self.assertNotIn(forbidden, raw)

    def test_fixture_helpers_validation_and_edge_timeline(self) -> None:
        source = _remote_pcm(840, seed=11)
        planned = plan_rendered_24k_ticks(
            source,
            total_ticks=7,
            pause_ticks=(1,),
            stop_tick=6,
            start_tick=0,
        )
        self.assertEqual(len(planned), 7)
        self.assertTrue(all(len(block) == TICK_BYTES_24K for block in planned))
        # Non-paused ticks consume source sequentially; partial last + stop.
        self.assertEqual(planned[1], _ZERO_24K)
        self.assertEqual(planned[5][240:], b"\x00" * 240)
        self.assertEqual(planned[6], _ZERO_24K)
        near = place_16k_pcm_ticks(
            7,
            b"\x01\x00" * 320,
            start_tick=2,
            duration_ticks=2,
        )
        self.assertEqual(near[0], b"\x00" * TICK_BYTES_16K)
        self.assertEqual(near[2][:4], b"\x01\x00\x01\x00")
        no_echo = OfflineDuplexFixture(
            rendered_24k_ticks=planned, near_end_16k_ticks=near
        )
        self.assertEqual(
            no_echo.mic_ticks, tuple(near)
        )
        with_echo = OfflineDuplexFixture(
            rendered_24k_ticks=planned,
            near_end_16k_ticks=near,
            channel=make_default_echo_channel(seed=2),
        )
        self.assertEqual(len(with_echo.mic_ticks), 7)
        self.assertTrue(
            all(len(t) == TICK_BYTES_16K for t in with_echo.mic_ticks)
        )
        self.assertNotEqual(with_echo.mic_ticks, no_echo.mic_ticks)
        for bad_call in (
            lambda: plan_rendered_24k_ticks(b"\x00", total_ticks=1),
            lambda: plan_rendered_24k_ticks(source, total_ticks=-1),
            lambda: plan_rendered_24k_ticks(
                source, total_ticks=2, pause_ticks=(2,)
            ),
            lambda: plan_rendered_24k_ticks(
                source, total_ticks=2, stop_tick=3
            ),
            lambda: place_16k_pcm_ticks(
                2, b"\x00\x00" * 10, start_tick=0, duration_ticks=0
            ),
            lambda: place_16k_pcm_ticks(
                2, b"\x00\x00" * 20, start_tick=2, duration_ticks=1
            ),
            lambda: OfflineDuplexFixture(rendered_24k_ticks=[b"\x00"]),
            lambda: OfflineDuplexFixture(rendered_24k_ticks=planned, near_end_16k_ticks=[b"\x00"]),
        ):
            with self.assertRaises(ValueError):
                bad_call()


class DuplexVoiceCliAndNativeTests(unittest.TestCase):
    def test_native_fatal_failure_terminates_active_and_releases_helper(self) -> None:
        helper = Path(DEFAULT_HELPER_PATH)
        self.assertTrue(
            helper.exists(),
            "V06 native helper must be built for V10 native fatal cleanup test",
        )
        remote = _remote_pcm(20 * 240, seed=21)
        session, asr, tts = _make_session(
            backend="native",
            helper_path=str(helper),
            echo_enabled=True,
            lip_capable=True,
            audio_factory=lambda segment, out_fmt: remote,
        )
        try:
            session.start_text_turn("v10-native-fatal")
            session.append_text_segment("SYNTHETIC_V10_NATIVE_FATAL", "nf1")
            tts.deliver_all()
            session.end_text_input()
            session.step(_SILENCE)
            session.step(_SILENCE)
            self.assertIsNotNone(session.active_playback_handle)
            self.assertGreater(session.current_mouth, 0.0)

            def broken_echo(*args, **kwargs):
                raise RuntimeError("synthetic native echo failure")

            session.echo_processor.process_frame = broken_echo  # type: ignore[method-assign]
            with self.assertRaises(VoiceSessionError) as ctx:
                session.step(_SILENCE)
            self.assertEqual(ctx.exception.code, "duplex_echo_failed")
            self.assertTrue(session.closed)
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertTrue(session.input_pipeline.closed)
            self.assertTrue(asr.closed)
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["failure_code"], "duplex_echo_failed")
            self.assertTrue(diag["terminated"])
            self.assertEqual(diag["clock"]["engine_now_ms"], 30)
            self.assertEqual(diag["clock"]["asr_now_ms"], 20)
            self.assertFalse(diag["clock"]["unified"])
            self.assertEqual(diag["last_step"]["echo_mode"], "active")
            self.assertEqual(diag["last_step"]["clock_ms"], 20)
            sink = diag["sink"]
            self.assertTrue(sink["closed"])
            cleanup = sink["cleanup"]
            self.assertTrue(cleanup["helper_started"])
            self.assertTrue(cleanup["helper_exited"])
            self.assertEqual(cleanup["helper_exit_code"], 0)
            self.assertTrue(cleanup["shutdown_acknowledged"])
            self.assertTrue(cleanup["pipes_closed"])
            self.assertEqual(cleanup["cleanup_errors"], 0)
            self.assertFalse(cleanup["aborted"])
            self.assertTrue(cleanup["queue_empty"])
            self.assertEqual(session.diagnostics()["close_errors"], 0)
            with self.assertRaises(VoiceSessionError) as again:
                session.start_text_turn("after-native-fatal")
            self.assertEqual(again.exception.code, "duplex_echo_failed")
        finally:
            session.close()
        session.close()
        post = session.duplex_diagnostics()
        self.assertEqual(post["failure_code"], "duplex_echo_failed")
        self.assertTrue(post["sink"]["cleanup"]["helper_exited"])
        self.assertEqual(session.diagnostics()["close_errors"], 0)

    def test_cli_pure_required_native_missing_helper_mutual_exclusion_and_O_mode(self) -> None:
        demo = str(Path(__file__).with_name("demo_v10_duplex.py"))
        helper = Path(DEFAULT_HELPER_PATH)
        missing_helper = str(
            Path(__file__).with_name(".build_v06").joinpath(
                "v10-nonexistent-helper-for-cli-test"
            )
        )
        conflict = subprocess.run(
            [
                sys.executable,
                demo,
                "--offline-only",
                "--require-native",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(conflict.returncode, 2)
        self.assertEqual(conflict.stdout.strip(), "")
        self.assertNotIn("v10.duplex-demo-report.v1", conflict.stdout)
        helper_without_native = subprocess.run(
            [
                sys.executable,
                demo,
                "--helper-path",
                str(helper),
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(helper_without_native.returncode, 2)

        pure = subprocess.run(
            [sys.executable, demo, "--offline-only", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(pure.returncode, 0, pure.stderr)
        pure_report = json.loads(pure.stdout)
        self.assertEqual(pure_report["schema"], DEMO_REPORT_SCHEMA)
        self.assertTrue(pure_report["ok"])
        self.assertEqual(pure_report["backend"], "python_silent")
        self.assertEqual(
            pure_report["summary"]["schema"], DEMO_SUMMARY_SCHEMA
        )
        self.assertEqual(
            pure_report["summary"]["echo_only"]["suppressed_v07"]["events"][
                "speech_start_count"
            ],
            0,
        )

        missing = subprocess.run(
            [
                sys.executable,
                demo,
                "--require-native",
                "--helper-path",
                missing_helper,
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(missing.returncode, 3, missing.stderr)
        missing_report = json.loads(missing.stdout)
        self.assertEqual(missing_report["schema"], DEMO_REPORT_SCHEMA)
        self.assertFalse(missing_report["ok"])
        self.assertEqual(missing_report["backend"], "v06_native_silent")
        self.assertIsNone(missing_report["summary"])
        self.assertNotIn('"ok": true', missing.stdout.lower())

        optimized_missing = subprocess.run(
            [
                sys.executable,
                "-O",
                demo,
                "--require-native",
                "--helper-path",
                missing_helper,
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(
            optimized_missing.returncode, 3, optimized_missing.stderr
        )
        optimized_missing_report = json.loads(optimized_missing.stdout)
        self.assertFalse(optimized_missing_report["ok"])
        self.assertIsNone(optimized_missing_report["summary"])

        optimized_pure = subprocess.run(
            [sys.executable, "-O", demo, "--offline-only", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(optimized_pure.returncode, 0, optimized_pure.stderr)
        optimized_report = json.loads(optimized_pure.stdout)
        self.assertTrue(optimized_report["ok"])

        self.assertTrue(
            helper.exists(),
            "V06 native helper must be built for V10 native CLI verification",
        )
        native = subprocess.run(
            [
                sys.executable,
                demo,
                "--require-native",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(native.returncode, 0, native.stderr)
        native_report = json.loads(native.stdout)
        self.assertEqual(native_report["schema"], DEMO_REPORT_SCHEMA)
        self.assertTrue(native_report["ok"])
        self.assertEqual(native_report["backend"], "v06_native_silent")
        native_summary = native_report["summary"]
        self.assertTrue(
            native_summary["reference_and_clock"][
                "all_exact_counts_and_clock"
            ]
        )
        self.assertTrue(
            native_summary["reference_and_clock"]["sample_time_continuous"]
        )
        self.assertEqual(
            native_summary["echo_only"]["suppressed_v07"]["events"][
                "speech_start_count"
            ],
            0,
        )
        self.assertEqual(
            native_summary["double_talk_recovery"]["double_talk"]["events"][
                "barge_interrupt_count"
            ],
            1,
        )
        self.assertEqual(
            native_summary["double_talk_recovery"]["recovery"]["receipt"][
                "state"
            ],
            "completed",
        )
        self.assertTrue(
            native_summary["resource"]["all_sessions_closed"]
        )
        for phase in native_summary["resource"]["phases"]:
            cleanup = phase["native_cleanup"]
            self.assertTrue(cleanup["helper_started"])
            self.assertTrue(cleanup["helper_exited"])
            self.assertEqual(cleanup["helper_exit_code"], 0)
            self.assertTrue(cleanup["shutdown_acknowledged"])
            self.assertTrue(cleanup["pipes_closed"])
            self.assertEqual(cleanup["cleanup_errors"], 0)
            self.assertFalse(cleanup["aborted"])
            self.assertTrue(cleanup["queue_empty"])
            metrics = phase["native_metrics_after_close"]
            self.assertTrue(metrics["native_sample_time_continuous"])
            self.assertEqual(
                metrics["native_sample_time_mismatch_count"], 0
            )
            self.assertEqual(
                metrics["native_max_abs_waveform_error_lsb"], 0
            )
            self.assertFalse(metrics["failed"])
        raw = native.stdout
        for forbidden in (
            "/Volumes",
            "helper_path",
            "helper_info",
            "macos_audio_renderer",
            '"pcm"',
            "live01",
            "DASHSCOPE",
        ):
            self.assertNotIn(forbidden, raw)


if __name__ == "__main__":
    unittest.main()
