#!/usr/bin/env python3
"""Offline deterministic V10 duplex demo/CLI (pure Python or required native).

No device I/O, microphone, speaker, network, credentials, real recording, or
real audio playback is used. Both paths render only the deterministic synthetic
remote payloads through the owned sink's actual render observer; the demo's
summary contains only sanitized engineering counters and fixed synthetic
placeholders (no raw audio, paths, or sensitive content).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Dict, List, Optional, Sequence

from duplex_fixture import (
    OfflineDuplexFixture,
    make_default_echo_channel,
    place_16k_pcm_ticks,
    plan_rendered_24k_ticks,
)
from duplex_voice import (
    V10_INPUT_TICK_BYTES,
    V10_INPUT_TICK_FRAMES,
    V10_OUTPUT_TICK_FRAMES,
    V10_TICK_MS,
    DuplexVoiceSession,
)
from echo_eval import synthetic_voice_pcm
from native_audio import NativeAudioError, NativeAudioUnavailableError
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport
from voice_engine import PlaybackHandle, StalePlaybackError
from voice_session import (
    V09_ASR_ENDPOINT,
    V09_ASR_MODEL,
    V09_ASR_SERVICE,
    V09_TTS_ENDPOINT,
    V09_TTS_MODEL,
    V09_TTS_SERVICE,
    V09_TTS_VOICE,
    VoiceSession,
    VoiceSessionEvent,
)


DEMO_REPORT_SCHEMA = "v10.duplex-demo-report.v1"
DEMO_SUMMARY_SCHEMA = "v10.duplex-demo.v1"

_ECHO_ONLY_TICKS = 70
_ECHO_ONLY_PAUSE_TICKS = (25, 26)
_ECHO_ONLY_REMOTE_FRAMES = 14040  # 585 ms = 58.5 ticks -> partial tail fill
_DOUBLE_TALK_TICKS = 64
_DOUBLE_TALK_STOP_TICK = 34
_NEAR_ONSET_TICK = 30
_NEAR_DURATION_TICKS = 20
_NEAR_ONSET_MS = _NEAR_ONSET_TICK * V10_TICK_MS
_NEAR_DURATION_MS = _NEAR_DURATION_TICKS * V10_TICK_MS
_RECOVERY_TICKS = 30

_TURN_ECHO = "v10-echo-only"
_TURN_DOUBLE = "v10-double-talk"
_TURN_RECOVERY = "v10-double-talk"
_SYNTH_PLACEHOLDER = "SYNTHETIC_V10_PLACEHOLDER"
_SYNTH_ECHO_SENTINEL = "SYNTHETIC_V10_ECHO_SENTINEL"
_SYNTH_NEAR_PARTIAL = "SYNTHETIC_V10_NEAR_PARTIAL"
_SYNTH_NEAR_FINAL = "SYNTHETIC_V10_NEAR_FINAL"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _round_ms(value: object) -> float:
    return round(float(value), 3)


def _summary_events(events: Sequence[VoiceSessionEvent]) -> Dict[str, object]:
    speech_starts = [
        e for e in events if e.type == "vad" and e.state == "speech_start"
    ]
    speech_ends = [
        e for e in events if e.type == "vad" and e.state == "speech_end"
    ]
    noise_rejected = [
        e for e in events if e.type == "vad" and e.state == "noise_rejected"
    ]
    barge_interrupts = [
        e
        for e in events
        if e.type == "barge_in" and e.state == "interrupted"
    ]
    transcripts = [e for e in events if e.type == "transcript"]
    transcript_finals = [e for e in transcripts if e.is_final]
    errors = [e for e in events if e.type == "error"]
    return {
        "speech_start_count": len(speech_starts),
        "speech_end_count": len(speech_ends),
        "noise_rejected_count": len(noise_rejected),
        "barge_interrupt_count": len(barge_interrupts),
        "transcript_count": len(transcripts),
        "transcript_final_count": len(transcript_finals),
        "error_event_count": len(errors),
        "first_speech_start_ms": (
            _round_ms(speech_starts[0].audio_end_ms)
            if speech_starts and speech_starts[0].audio_end_ms is not None
            else None
        ),
        "first_barge_ms": (
            _round_ms(barge_interrupts[0].at_ms)
            if barge_interrupts
            else None
        ),
        "transcript_texts": [
            e.text for e in transcripts if e.text is not None
        ],
        "error_codes": [
            e.error_code for e in errors if e.error_code is not None
        ],
    }


def _receipt_summary(receipt: object) -> Dict[str, object]:
    return {
        "playback_id": getattr(receipt, "playback_id", None),
        "turn_id": getattr(receipt, "turn_id", None),
        "state": getattr(receipt, "state", None),
        "terminal": getattr(receipt, "terminal", None),
        "reason": getattr(receipt, "reason", None),
        "received_bytes": getattr(receipt, "received_bytes", None),
        "consumed_bytes": getattr(receipt, "consumed_bytes", None),
        "consumed_frames": getattr(receipt, "consumed_frames", None),
        "position_ms": _round_ms(getattr(receipt, "position_ms", 0.0)),
    }


def _clock_and_reference(diag: Dict[str, object]) -> Dict[str, object]:
    clock = diag["clock"]
    sink = diag["sink"]
    steps = int(diag["steps_completed"])
    expected24 = steps * V10_OUTPUT_TICK_FRAMES
    expected16 = steps * V10_INPUT_TICK_FRAMES
    rendered24 = int(diag["rendered_24k_frames_total"])
    reference16 = int(diag["reference_16k_frames_total"])
    engine_ms = int(clock["engine_now_ms"])
    asr_ms = int(clock["asr_now_ms"])
    steps_ms = int(clock["steps_clock_ms"])
    ref_ms = float(clock["reference_16k_clock_ms"])
    render_ms = float(clock["rendered_24k_clock_ms"])
    exact = (
        rendered24 == expected24
        and reference16 == expected16
        and engine_ms == asr_ms == steps_ms == steps * V10_TICK_MS
        and abs(ref_ms - steps * V10_TICK_MS) < 1e-9
        and abs(render_ms - steps * V10_TICK_MS) < 1e-9
    )
    sample_time_continuous = True
    if diag["render_backend"] == "v06_native_silent":
        sample_time_continuous = bool(
            sink.get("native_sample_time_continuous", False)
        )
    return {
        "steps_completed": steps,
        "expected_rendered_24k_frames": expected24,
        "rendered_24k_frames_total": rendered24,
        "expected_reference_16k_frames": expected16,
        "reference_16k_frames_total": reference16,
        "engine_now_ms": engine_ms,
        "asr_now_ms": asr_ms,
        "steps_clock_ms": steps_ms,
        "rendered_24k_clock_ms": render_ms,
        "reference_16k_clock_ms": ref_ms,
        "exact_counts_and_clock": exact,
        "sample_time_continuous": sample_time_continuous,
    }


def _sanitized_sink_post_close(
    session: DuplexVoiceSession, backend: str
) -> Dict[str, object]:
    diag = session.duplex_diagnostics()
    sink = diag["sink"]
    resource: Dict[str, object] = {
        "session_closed": bool(session.closed),
        "close_errors": int(session.diagnostics().get("close_errors", 0)),
        "sink_closed": bool(sink.get("closed", False))
        if backend == "python_silent"
        else bool(sink.get("closed", False)),
        "backend": backend,
    }
    if backend == "v06_native_silent":
        cleanup = sink.get("cleanup", {})
        if not isinstance(cleanup, dict):
            cleanup = {}
        resource["native_cleanup"] = {
            key: cleanup.get(key)
            for key in (
                "helper_started",
                "helper_exited",
                "helper_exit_code",
                "shutdown_acknowledged",
                "pipes_closed",
                "cleanup_errors",
                "aborted",
                "closed",
                "queue_empty",
            )
        }
        resource["native_metrics_after_close"] = {
            key: sink.get(key)
            for key in (
                "rendered_frames_total",
                "source_frames_consumed_total",
                "underrun_silence_frames_total",
                "paused_silence_frames_total",
                "native_sample_time_continuous",
                "native_sample_time_mismatch_count",
                "native_max_abs_waveform_error_lsb",
                "waveform_tolerance_lsb",
                "render_clock_ms",
                "source_clock_ms",
                "failed",
                "failed_code",
            )
        }
    else:
        resource["python_sink_metrics_after_close"] = {
            key: sink.get(key)
            for key in (
                "rendered_frames_total",
                "source_frames_consumed_total",
                "underrun_silence_frames_total",
                "paused_silence_frames_total",
                "rendered_blocks_emitted",
            )
        }
    return resource


def _make_session(
    *,
    backend: str,
    helper_path: Optional[str | os.PathLike[str]],
    echo_enabled: bool,
    scripts: Sequence[AsrScript],
    audio_factory: object,
) -> tuple[DuplexVoiceSession, SimulatedTransport]:
    tts = SimulatedTransport(
        chunk_ms=20,
        audio_factory=audio_factory,  # type: ignore[arg-type]
        plan_on_start=True,
    )
    asr = ScriptedAsrTransport(list(scripts), auto_emit=True)
    session = DuplexVoiceSession(
        asr_transport=asr,
        tts_transport=tts,
        render_backend="python" if backend == "python_silent" else "native",
        helper_path=helper_path,
        echo_enabled=echo_enabled,
        vad_config=V06_VAD_CONFIG,
        asr_config=AsrConfig(final_timeout_ms=None),
        input_generation=1,
        input_turn_id="v10-input-turn",
        session_id="v10-demo-session",
        scope_id="v10-demo-scope",
        character_id="synthetic-character",
        voice_enabled=True,
        lip_capable=True,
        barge_in_enabled=True,
    )
    return session, tts


def run_echo_only_trial(
    *,
    backend: str,
    helper_path: Optional[str | os.PathLike[str]],
    echo_enabled: bool,
) -> Dict[str, object]:
    remote_a = synthetic_voice_pcm(
        _ECHO_ONLY_REMOTE_FRAMES,
        sample_rate=24000,
        seed=1,
        amp=0.35,
        env_hz=(2.3, 4.7),
    )
    planned = plan_rendered_24k_ticks(
        remote_a,
        total_ticks=_ECHO_ONLY_TICKS,
        pause_ticks=_ECHO_ONLY_PAUSE_TICKS,
    )
    fixture = OfflineDuplexFixture(
        rendered_24k_ticks=planned,
        channel=make_default_echo_channel(seed=2),
    )
    session, tts = _make_session(
        backend=backend,
        helper_path=helper_path,
        echo_enabled=echo_enabled,
        scripts=[AsrScript(final=_SYNTH_ECHO_SENTINEL)],
        audio_factory=(lambda segment, out_fmt: remote_a),
    )
    try:
        session.start_text_turn(_TURN_ECHO, arm_barge_in=True)
        session.append_text_segment(_SYNTH_PLACEHOLDER, "echo-seg-1")
        tts.deliver_all()
        session.end_text_input()
        events: List[VoiceSessionEvent] = []
        max_lip = 0.0
        for tick, frame in enumerate(fixture.mic_ticks):
            if tick == _ECHO_ONLY_PAUSE_TICKS[0]:
                session.pause_output()
            if tick == _ECHO_ONLY_PAUSE_TICKS[-1] + 1:
                session.resume_output()
            events.extend(session.step(frame))
            max_lip = max(max_lip, float(session.current_mouth))
        diag = session.duplex_diagnostics()
        receipts = session.turn_receipts
        lip_events = [e for e in events if e.type == "lip"]
        last_lip = lip_events[-1] if lip_events else None
        summary = {
            "echo_enabled_requested": bool(echo_enabled),
            "echo_effective": bool(diag["echo"]["effective_enabled"]),
            "events": _summary_events(events),
            "receipts": [_receipt_summary(r) for r in receipts],
            "playback_completed": any(r.state == "completed" for r in receipts),
            "playback_interrupted": any(
                r.state == "interrupted" for r in receipts
            ),
            "completed_consumed_frames": next(
                (
                    int(r.consumed_frames)
                    for r in receipts
                    if r.state == "completed"
                ),
                0,
            ),
            "rendered_source_frames_total": int(
                diag["rendered_source_frames_total"]
            ),
            "rendered_silence_frames_total": int(
                diag["rendered_silence_frames_total"]
            ),
            "paused_ticks": int(diag["paused_ticks"]),
            "echo_processed_frames": int(diag["echo"]["processed_frames"]),
            "echo_bypass_frames": int(diag["echo"]["bypass_frames"]),
            "echo_modes": dict(diag["echo"]["modes"]),
            "echo_error": bool(diag["echo"]["echo_error"]),
            "max_lip": round(max_lip, 6),
            "last_lip_state": last_lip.state if last_lip is not None else None,
            "last_lip_value": round(float(session.current_mouth), 6),
            "clock_and_reference": _clock_and_reference(diag),
        }
    finally:
        session.close()
    summary["resource"] = _sanitized_sink_post_close(session, backend)
    return summary


def run_double_talk_and_recovery_trial(
    *,
    backend: str,
    helper_path: Optional[str | os.PathLike[str]],
) -> Dict[str, object]:
    remote_b = synthetic_voice_pcm(
        60 * V10_OUTPUT_TICK_FRAMES,
        sample_rate=24000,
        seed=2,
        amp=0.35,
        env_hz=(2.1, 4.1),
    )
    near_b = synthetic_voice_pcm(
        _NEAR_DURATION_MS * 16,
        sample_rate=16000,
        seed=9,
        amp=0.32,
        env_hz=(3.7, 5.9),
    )
    planned_b = plan_rendered_24k_ticks(
        remote_b,
        total_ticks=_DOUBLE_TALK_TICKS,
        stop_tick=_DOUBLE_TALK_STOP_TICK,
    )
    near_ticks = place_16k_pcm_ticks(
        _DOUBLE_TALK_TICKS,
        near_b,
        start_tick=_NEAR_ONSET_TICK,
        duration_ticks=_NEAR_DURATION_TICKS,
    )
    fixture_b = OfflineDuplexFixture(
        rendered_24k_ticks=planned_b,
        near_end_16k_ticks=near_ticks,
        channel=make_default_echo_channel(seed=2),
    )
    remote_c = synthetic_voice_pcm(
        _RECOVERY_TICKS * V10_OUTPUT_TICK_FRAMES,
        sample_rate=24000,
        seed=3,
        amp=0.35,
        env_hz=(2.6, 4.9),
    )
    planned_c = plan_rendered_24k_ticks(
        remote_c, total_ticks=_RECOVERY_TICKS
    )
    fixture_c = OfflineDuplexFixture(
        rendered_24k_ticks=planned_c,
        channel=make_default_echo_channel(seed=3),
    )

    session, tts = _make_session(
        backend=backend,
        helper_path=helper_path,
        echo_enabled=True,
        scripts=[
            AsrScript(
                partials=(_SYNTH_NEAR_PARTIAL,), final=_SYNTH_NEAR_FINAL
            )
        ],
        audio_factory=(
            lambda segment, out_fmt: (
                remote_b if segment.text.startswith("SYNTHETIC_V10_DOUBLE") else remote_c
            )
        ),
    )
    try:
        first_handle = session.start_text_turn(
            _TURN_DOUBLE, arm_barge_in=True
        )
        session.append_text_segment(
            "SYNTHETIC_V10_DOUBLE_TALK_SEG", "double-seg-1"
        )
        tts.deliver_all()
        session.end_text_input()
        phase_events: List[VoiceSessionEvent] = []
        for frame in fixture_b.mic_ticks:
            phase_events.extend(session.step(frame))
        phase_diag = session.duplex_diagnostics()
        phase_stats = _summary_events(phase_events)
        phase_receipts = list(session.turn_receipts)
        _require(bool(phase_receipts), "double_talk_missing_receipt")
        interrupted_receipt = phase_receipts[-1]
        _require(
            interrupted_receipt.state == "interrupted",
            "double_talk_playback_not_interrupted",
        )
        _require(
            int(phase_stats["transcript_final_count"]) >= 1
            and _SYNTH_NEAR_FINAL in phase_stats["transcript_texts"],
            "double_talk_missing_asr_final_event",
        )
        echo_generation_before_recovery = int(
            phase_diag["echo"]["generation"]
        )
        clock_before_recovery = int(
            phase_diag["clock"]["engine_now_ms"]
        )

        stale_handle_rejected = False
        try:
            session.append_text_segment(
                _SYNTH_PLACEHOLDER, "stale-old-handle", handle=first_handle
            )
        except StalePlaybackError:
            stale_handle_rejected = True

        recovery_handle: PlaybackHandle = session.start_text_turn(
            _TURN_RECOVERY, arm_barge_in=True
        )
        _require(
            recovery_handle.turn_id == first_handle.turn_id
            and recovery_handle.playback_id > first_handle.playback_id,
            "recovery_not_same_business_turn_new_generation",
        )
        session.append_text_segment(
            "SYNTHETIC_V10_RECOVERY_SEG", "recovery-seg-2"
        )
        tts.deliver_all()
        session.end_text_input()
        # A late old playback transport chunk must be dropped by the generation
        # check and must not create new events/reference/consumption.
        dropped_before = int(
            getattr(
                session.playback_engine.diagnostics(),
                "dropped_events",
                0,
            )
        )
        late_delivered = tts.emit_chunk(
            first_handle.playback_id, 999, b"\x11\x11" * 48
        )
        dropped_after = int(
            getattr(
                session.playback_engine.diagnostics(),
                "dropped_events",
                0,
            )
        )
        _require(
            late_delivered and dropped_after > dropped_before,
            "late_old_transport_chunk_not_dropped",
        )
        echo_generation_after_start = int(
            session.duplex_diagnostics()["echo"]["generation"]
        )
        _require(
            echo_generation_after_start > echo_generation_before_recovery,
            "recovery_echo_generation_not_advanced",
        )

        recovery_events: List[VoiceSessionEvent] = []
        max_lip_recovery = 0.0
        for frame in fixture_c.mic_ticks:
            recovery_events.extend(session.step(frame))
            max_lip_recovery = max(
                max_lip_recovery, float(session.current_mouth)
            )
        diag = session.duplex_diagnostics()
        recovery_stats = _summary_events(recovery_events)
        all_receipts = list(session.turn_receipts)
        _require(len(all_receipts) >= 2, "recovery_missing_turn_receipt")
        recovery_receipt = all_receipts[-1]
        _require(
            recovery_receipt.state == "completed"
            and recovery_receipt.playback_id == recovery_handle.playback_id
            and recovery_receipt.turn_id == _TURN_RECOVERY,
            "recovery_playback_not_completed_same_business_turn",
        )
        recovery_lip_events = [
            e for e in recovery_events if e.type == "lip"
        ]
        recovery_last_lip = (
            recovery_lip_events[-1] if recovery_lip_events else None
        )
        summary = {
            "near_end_onset_ms": float(_NEAR_ONSET_MS),
            "near_end_duration_ms": float(_NEAR_DURATION_MS),
            "double_talk": {
                "events": phase_stats,
                "interrupted_receipt": _receipt_summary(
                    interrupted_receipt
                ),
                "clock_and_reference_phase": _clock_and_reference(phase_diag),
                "clock_before_recovery_ms": clock_before_recovery,
                "stale_old_handle_rejected": stale_handle_rejected,
                "echo_generation_before_recovery": echo_generation_before_recovery,
            },
            "recovery": {
                "same_business_turn_id": True,
                "turn_id": recovery_handle.turn_id,
                "playback_id": recovery_handle.playback_id,
                "barge_in_armed": True,
                "events": recovery_stats,
                "receipt": _receipt_summary(recovery_receipt),
                "late_old_transport_chunk_dropped": bool(
                    dropped_after > dropped_before
                ),
                "echo_generation_after_start": echo_generation_after_start,
                "echo_processed_frames_phase": (
                    int(diag["echo"]["processed_frames"])
                    - int(phase_diag["echo"]["processed_frames"])
                ),
                "max_lip": round(max_lip_recovery, 6),
                "last_lip_state": (
                    recovery_last_lip.state
                    if recovery_last_lip is not None
                    else None
                ),
                "last_lip_value": round(
                    float(session.current_mouth), 6
                ),
            },
            "clock_and_reference_total": _clock_and_reference(diag),
            "echo": {
                "generation_final": int(diag["echo"]["generation"]),
                "processed_frames_total": int(
                    diag["echo"]["processed_frames"]
                ),
                "bypass_frames_total": int(diag["echo"]["bypass_frames"]),
                "modes": dict(diag["echo"]["modes"]),
                "echo_error": bool(diag["echo"]["echo_error"]),
            },
            "rendered_source_frames_total": int(
                diag["rendered_source_frames_total"]
            ),
            "rendered_silence_frames_total": int(
                diag["rendered_silence_frames_total"]
            ),
        }
    finally:
        session.close()
    summary["resource"] = _sanitized_sink_post_close(session, backend)
    return summary


def run_duplex_demo(
    *,
    backend: str = "python_silent",
    helper_path: Optional[str | os.PathLike[str]] = None,
) -> Dict[str, object]:
    """Run V10 echo-only control/suppressed and double-talk recovery scenarios."""

    if backend not in ("python_silent", "v06_native_silent"):
        raise ValueError("backend must be python_silent or v06_native_silent")
    baseline = run_echo_only_trial(
        backend=backend, helper_path=helper_path, echo_enabled=False
    )
    suppressed = run_echo_only_trial(
        backend=backend, helper_path=helper_path, echo_enabled=True
    )
    double_talk = run_double_talk_and_recovery_trial(
        backend=backend, helper_path=helper_path
    )

    b_events = baseline["events"]
    s_events = suppressed["events"]
    dt_events = double_talk["double_talk"]["events"]
    rec_events = double_talk["recovery"]["events"]
    _require(
        baseline["echo_effective"] is False
        and suppressed["echo_effective"] is True,
        "echo_gating_not_explicit",
    )
    _require(
        b_events["speech_start_count"] > 0
        and b_events["barge_interrupt_count"] > 0
        and baseline["playback_interrupted"] is True,
        "unsuppressed_echo_control_did_not_false_trigger",
    )
    _require(
        s_events["speech_start_count"] == 0
        and s_events["speech_end_count"] == 0
        and s_events["barge_interrupt_count"] == 0
        and s_events["transcript_final_count"] == 0
        and suppressed["playback_completed"] is True
        and suppressed["echo_processed_frames"] == _ECHO_ONLY_TICKS
        and suppressed["echo_error"] is False,
        "suppressed_echo_false_triggered",
    )
    _require(
        suppressed["completed_consumed_frames"] == _ECHO_ONLY_REMOTE_FRAMES
        and suppressed["rendered_source_frames_total"]
        == _ECHO_ONLY_REMOTE_FRAMES
        and suppressed["paused_ticks"] == len(_ECHO_ONLY_PAUSE_TICKS)
        and suppressed["rendered_silence_frames_total"]
        == _ECHO_ONLY_TICKS * V10_OUTPUT_TICK_FRAMES
        - _ECHO_ONLY_REMOTE_FRAMES,
        "suppressed_echo_render_or_consumption_mismatch",
    )
    _require(
        suppressed["max_lip"] > 0.0
        and suppressed["last_lip_state"] == "reset"
        and suppressed["last_lip_value"] == 0.0,
        "suppressed_echo_lip_not_consumption_gated_terminal_zero",
    )
    _require(
        dt_events["barge_interrupt_count"] == 1
        and dt_events["speech_start_count"] == 1
        and dt_events["transcript_final_count"] >= 1
        and _SYNTH_NEAR_FINAL in dt_events["transcript_texts"]
        and dt_events["first_barge_ms"] is not None
        and float(dt_events["first_barge_ms"]) >= _NEAR_ONSET_MS
        and double_talk["double_talk"]["interrupted_receipt"]["state"]
        == "interrupted"
        and double_talk["double_talk"]["interrupted_receipt"]["reason"]
        == "barge_in"
        and double_talk["double_talk"]["interrupted_receipt"]["consumed_frames"]
        == _DOUBLE_TALK_STOP_TICK * V10_OUTPUT_TICK_FRAMES
        and double_talk["double_talk"]["clock_before_recovery_ms"]
        == _DOUBLE_TALK_TICKS * V10_TICK_MS
        and double_talk["double_talk"]["stale_old_handle_rejected"] is True,
        "double_talk_barge_or_asr_gate_failed",
    )
    _require(
        rec_events["speech_start_count"] == 0
        and rec_events["barge_interrupt_count"] == 0
        and rec_events["transcript_final_count"] == 0
        and double_talk["recovery"]["receipt"]["state"] == "completed"
        and double_talk["recovery"]["receipt"]["consumed_frames"]
        == _RECOVERY_TICKS * V10_OUTPUT_TICK_FRAMES
        and double_talk["recovery"]["same_business_turn_id"] is True
        and double_talk["recovery"]["late_old_transport_chunk_dropped"] is True
        and double_talk["recovery"]["max_lip"] > 0.0
        and double_talk["recovery"]["last_lip_state"] == "reset"
        and double_talk["recovery"]["last_lip_value"] == 0.0,
        "recovery_or_old_event_isolation_gate_failed",
    )
    _require(
        double_talk["echo"]["echo_error"] is False
        and double_talk["echo"]["processed_frames_total"]
        == _DOUBLE_TALK_TICKS + _RECOVERY_TICKS
        and double_talk["echo"]["modes"] == {
            "active": _DOUBLE_TALK_TICKS + _RECOVERY_TICKS
        },
        "double_talk_echo_counters_mismatch",
    )
    _require(
        double_talk["rendered_source_frames_total"]
        == (_DOUBLE_TALK_STOP_TICK + _RECOVERY_TICKS)
        * V10_OUTPUT_TICK_FRAMES
        and double_talk["rendered_silence_frames_total"]
        == (_DOUBLE_TALK_TICKS - _DOUBLE_TALK_STOP_TICK)
        * V10_OUTPUT_TICK_FRAMES,
        "double_talk_render_reference_counters_mismatch",
    )
    all_exact = all(
        entry["exact_counts_and_clock"] is True
        and entry["sample_time_continuous"] is True
        for entry in (
            baseline["clock_and_reference"],
            suppressed["clock_and_reference"],
            double_talk["double_talk"]["clock_and_reference_phase"],
            double_talk["clock_and_reference_total"],
        )
    )
    _require(all_exact, "reference_clock_drift_detected")
    resources = [
        baseline["resource"],
        suppressed["resource"],
        double_talk["resource"],
    ]
    all_closed = all(
        r.get("session_closed") is True
        and r.get("sink_closed") is True
        and r.get("close_errors") == 0
        for r in resources
    )
    _require(all_closed, "resource_close_gate_failed")
    if backend == "v06_native_silent":
        for res in resources:
            cleanup = res.get("native_cleanup", {})
            _require(
                cleanup.get("helper_started") is True
                and cleanup.get("helper_exited") is True
                and cleanup.get("helper_exit_code") == 0
                and cleanup.get("shutdown_acknowledged") is True
                and cleanup.get("pipes_closed") is True
                and cleanup.get("cleanup_errors") == 0
                and cleanup.get("aborted") is False
                and cleanup.get("queue_empty") is True,
                "native_cleanup_gate_failed",
            )
            metrics = res.get("native_metrics_after_close", {})
            _require(
                metrics.get("native_sample_time_continuous") is True
                and metrics.get("native_sample_time_mismatch_count") == 0
                and metrics.get("native_max_abs_waveform_error_lsb") == 0
                and metrics.get("failed") is False,
                "native_render_quality_gate_failed",
            )
    total_steps = (
        _ECHO_ONLY_TICKS * 2 + _DOUBLE_TALK_TICKS + _RECOVERY_TICKS
    )
    summary = {
        "schema": DEMO_SUMMARY_SCHEMA,
        "backend": backend,
        "fixed_profiles": {
            "tts_service": V09_TTS_SERVICE,
            "tts_model": V09_TTS_MODEL,
            "tts_voice": V09_TTS_VOICE,
            "asr_service": V09_ASR_SERVICE,
            "asr_model": V09_ASR_MODEL,
        },
        "comparison_basis": {
            "same_precomputed_input_pair": True,
            "post_interrupt_fixture_input_is_not_real_feedback": True,
            "core_metric": "first_barge_in_before_any_interrupt",
            "note": (
                "Unsuppressed and suppressed echo-only replays use the same "
                "deterministic precomputed microphone fixture generated from "
                "the planned rendered timeline and synthetic channel. After "
                "the baseline false interrupt, the fixture keeps supplying "
                "the remaining precomputed input, which is not real acoustic "
                "feedback from the stopped render; the core comparison is "
                "the first speech_start/barge-in event before any interrupt "
                "(40 ms baseline vs none suppressed)."
            ),
        },
        "echo_only": {
            "baseline_unsuppressed": baseline,
            "suppressed_v07": suppressed,
        },
        "double_talk_recovery": double_talk,
        "reference_and_clock": {
            "tick_ms": V10_TICK_MS,
            "input_tick_bytes_16k": V10_INPUT_TICK_BYTES,
            "output_tick_frames_24k": V10_OUTPUT_TICK_FRAMES,
            "reference_tick_frames_16k": V10_INPUT_TICK_FRAMES,
            "all_exact_counts_and_clock": True,
            "total_steps": total_steps,
            "total_reference_16k_frames": total_steps
            * V10_INPUT_TICK_FRAMES,
            "total_rendered_24k_frames": total_steps
            * V10_OUTPUT_TICK_FRAMES,
            "sample_time_continuous": True,
        },
        "resource": {
            "all_sessions_closed": True,
            "all_sink_cleanup_ok": True,
            "phases": resources,
        },
    }
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": True,
        "backend": backend,
        "summary": summary,
    }


def _unavailable_report(
    backend: str, code: str
) -> Dict[str, object]:
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": False,
        "backend": backend,
        "error": code,
        "summary": None,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V10 strict 10 ms synchronous duplex offline demo"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline-only",
        action="store_true",
        help="run the pure-Python silent rendered path (default)",
    )
    mode.add_argument(
        "--require-native",
        action="store_true",
        help="require V06 native offline AVFoundation rendering; exit 3 if unavailable/failed",
    )
    parser.add_argument(
        "--helper-path",
        default=None,
        help="optional V06 native helper path (requires --require-native)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit sanitized JSON report"
    )
    args = parser.parse_args(argv)
    if args.helper_path is not None and not args.require_native:
        parser.error("--helper-path requires --require-native")
    backend = "v06_native_silent" if args.require_native else "python_silent"
    helper_path = args.helper_path
    exit_code = 0
    report: Dict[str, object]
    try:
        report = run_duplex_demo(
            backend=backend, helper_path=helper_path
        )
    except (NativeAudioUnavailableError, NativeAudioError) as exc:
        code = "native_unavailable"
        if isinstance(exc, NativeAudioError):
            code = getattr(exc, "code", None) or "native_error"
        report = _unavailable_report(backend, code)
        exit_code = 3 if args.require_native else 1
    except Exception as exc:
        report = _unavailable_report(
            backend, "demo_validation_failed"
        )
        exit_code = 3 if args.require_native else 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok") is True:
            summary = report["summary"]
            echo_only = summary["echo_only"]
            suppressed = echo_only["suppressed_v07"]
            baseline = echo_only["baseline_unsuppressed"]
            dt = summary["double_talk_recovery"]
            print(
                "V10 duplex demo OK: backend=%s "
                "baseline_false_barge=%d suppressed_false_barge=%d "
                "double_talk_barge=%d recovery_completed=%s "
                "steps=%d reference16k_frames=%d"
                % (
                    backend,
                    baseline["events"]["barge_interrupt_count"],
                    suppressed["events"]["barge_interrupt_count"],
                    dt["double_talk"]["events"]["barge_interrupt_count"],
                    dt["recovery"]["receipt"]["state"],
                    summary["reference_and_clock"]["total_steps"],
                    summary["reference_and_clock"]["total_reference_16k_frames"],
                )
            )
        else:
            print(
                "V10 duplex demo failed: backend=%s error=%s"
                % (backend, report.get("error"))
            )
            exit_code = exit_code or 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
