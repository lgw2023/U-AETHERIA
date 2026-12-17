#!/usr/bin/env python3
"""Short V11 buffered duplex demo CLI (pure Python or required V06 native).

Demonstrates arbitrary odd-sized input chunking and an independent integer-ms
output clock driving the V11 adapter over V10 actual rendered reference:
echo-only suppression, double-talk barge-in once with ASR engineering events,
same-business turn-id recovery, and lip reset to zero. The summary is
sanitized (no raw audio, paths, credentials, or helper details).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from buffered_voice import BufferedVoiceSession
from duplex_fixture import (
    OfflineDuplexFixture,
    make_default_echo_channel,
    place_16k_pcm_ticks,
    plan_rendered_24k_ticks,
)
from echo_eval import synthetic_voice_pcm
from native_audio import NativeAudioError, NativeAudioUnavailableError
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport
from voice_session import (
    V09_ASR_MODEL,
    V09_ASR_SERVICE,
    V09_TTS_MODEL,
    V09_TTS_SERVICE,
    V09_TTS_VOICE,
    VoiceSessionEvent,
)


DEMO_REPORT_SCHEMA = "v11.buffered-demo-report.v1"
DEMO_SUMMARY_SCHEMA = "v11.buffered-demo.v1"

_TURN_ID = "v11-demo-turn"
_PHASE1_TICKS = 30
_NEAR_ONSET_TICK = 10
_NEAR_DURATION_TICKS = 12
_BARGE_TICK = _NEAR_ONSET_TICK + 4  # expected VAD onset alignment
_PHASE1_STOP_TICK = _BARGE_TICK
_PHASE2_TICKS = 10
_ODD_CHUNK_SIZES = (1, 3, 17, 63, 101, 257)
_CLOCK_PATTERN = ((3, 7), (4, 6), (2, 8), (5, 5))


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _summary_events(events: Sequence[VoiceSessionEvent]) -> Dict[str, object]:
    speech_starts = [
        e for e in events if e.type == "vad" and e.state == "speech_start"
    ]
    barge_interrupts = [
        e for e in events if e.type == "barge_in" and e.state == "interrupted"
    ]
    transcripts = [e for e in events if e.type == "transcript"]
    finals = [e for e in transcripts if e.is_final]
    errors = [e for e in events if e.type == "error"]
    lip_resets = [
        e for e in events if e.type == "lip" and e.state == "reset"
    ]
    lip_audio = [
        e for e in events if e.type == "lip" and e.state == "audio"
    ]
    return {
        "speech_start_count": len(speech_starts),
        "barge_interrupt_count": len(barge_interrupts),
        "first_barge_ms": (
            float(barge_interrupts[0].at_ms) if barge_interrupts else None
        ),
        "transcript_partial_count": len(
            [e for e in transcripts if not e.is_final]
        ),
        "transcript_final_count": len(finals),
        "transcript_texts": [
            e.text for e in transcripts if e.text is not None
        ],
        "error_codes": [
            e.error_code for e in errors if e.error_code is not None
        ],
        "lip_audio_count": len(lip_audio),
        "lip_reset_count": len(lip_resets),
        "max_lip_value": max(
            [float(e.lip_value or 0.0) for e in lip_audio] or [0.0]
        ),
    }


def _receipt_summary(receipt: object) -> Dict[str, object]:
    return {
        "playback_id": getattr(receipt, "playback_id", None),
        "turn_id": getattr(receipt, "turn_id", None),
        "state": getattr(receipt, "state", None),
        "reason": getattr(receipt, "reason", None),
        "consumed_frames": getattr(receipt, "consumed_frames", None),
        "position_ms": round(
            float(getattr(receipt, "position_ms", 0.0)), 3
        ),
    }


def _push_odd_chunks(session: BufferedVoiceSession, data: bytes) -> int:
    index = 0
    chunk_index = 0
    calls = 0
    while index < len(data):
        size = _ODD_CHUNK_SIZES[chunk_index % len(_ODD_CHUNK_SIZES)]
        session.push_input(data[index : index + size])
        index += size
        chunk_index += 1
        calls += 1
    return calls


def _drive_ticks(
    session: BufferedVoiceSession, ticks: int
) -> List[VoiceSessionEvent]:
    events: List[VoiceSessionEvent] = []
    for tick in range(ticks):
        first, second = _CLOCK_PATTERN[tick % len(_CLOCK_PATTERN)]
        _require(first + second == 10, "clock_pattern_not_10ms")
        events.extend(session.advance_output(first))
        events.extend(session.advance_output(second))
    return events


def run_buffered_demo(
    *,
    backend: str = "python_silent",
    helper_path: Optional[str | os.PathLike[str]] = None,
    adaptive_clock: bool = False,
) -> Dict[str, object]:
    if backend not in ("python_silent", "v06_native_silent"):
        raise ValueError("backend must be python_silent or v06_native_silent")
    remote_b = synthetic_voice_pcm(
        _PHASE1_TICKS * 240,
        sample_rate=24000,
        seed=2,
        amp=0.35,
        env_hz=(2.1, 4.1),
    )
    near_b = synthetic_voice_pcm(
        _NEAR_DURATION_TICKS * 10 * 16,
        sample_rate=16000,
        seed=9,
        amp=0.32,
        env_hz=(3.7, 5.9),
    )
    planned_b = plan_rendered_24k_ticks(
        remote_b,
        total_ticks=_PHASE1_TICKS,
        stop_tick=_PHASE1_STOP_TICK,
    )
    near_ticks = place_16k_pcm_ticks(
        _PHASE1_TICKS,
        near_b,
        start_tick=_NEAR_ONSET_TICK,
        duration_ticks=_NEAR_DURATION_TICKS,
    )
    fixture_b = OfflineDuplexFixture(
        rendered_24k_ticks=planned_b,
        near_end_16k_ticks=near_ticks,
        channel=make_default_echo_channel(seed=2),
    )
    phase1_mic_bytes = b"".join(fixture_b.mic_ticks)
    remote_c = synthetic_voice_pcm(
        _PHASE2_TICKS * 240,
        sample_rate=24000,
        seed=3,
        amp=0.35,
        env_hz=(2.6, 4.9),
    )
    planned_c = plan_rendered_24k_ticks(
        remote_c, total_ticks=_PHASE2_TICKS
    )
    fixture_c = OfflineDuplexFixture(
        rendered_24k_ticks=planned_c,
        channel=make_default_echo_channel(seed=3),
    )
    phase2_mic_bytes = b"".join(fixture_c.mic_ticks) + b"\xEE"  # odd tail byte
    all_mic_ticks = list(fixture_b.mic_ticks) + list(fixture_c.mic_ticks)

    frame_observer_stats = {"frames": 0, "by_kind": {}}

    def observer(frame: bytes, meta: Dict[str, object]) -> None:
        frame_observer_stats["frames"] += 1
        kind = str(meta.get("kind"))
        by_kind = frame_observer_stats["by_kind"]
        by_kind[kind] = by_kind.get(kind, 0) + 1

    tts = SimulatedTransport(
        chunk_ms=20,
        plan_on_start=True,
        audio_factory=lambda segment, out_fmt: (
            remote_b
            if segment.text.startswith("SYNTH_V11_DOUBLE")
            else remote_c
        ),
    )
    asr = ScriptedAsrTransport(
        [
            AsrScript(
                partials=("SYNTH_V11_NEAR_PARTIAL",),
                final="SYNTH_V11_NEAR_FINAL",
            )
        ],
        auto_emit=True,
    )
    session: Optional[BufferedVoiceSession] = None
    summary: Optional[Dict[str, object]] = None
    try:
        session = BufferedVoiceSession(
            asr_transport=asr,
            tts_transport=tts,
            render_backend=(
                "python" if backend == "python_silent" else "native"
            ),
            helper_path=helper_path,
            echo_enabled=True,
            input_clock_ppm=0,
            startup_fill_samples=(160 if adaptive_clock else 320),
            max_queue_samples=6000,
            frame_observer=observer,
            **(
                {
                    "adaptive_clock": True,
                    "adaptive_window_ticks": 20,
                    "adaptive_estimate_interval_ticks": 1,
                    "adaptive_target_samples": 162,
                    "adaptive_min_ppm": -2000,
                    "adaptive_max_ppm": 2000,
                }
                if adaptive_clock
                else {}
            ),
            voice_enabled=True,
            lip_capable=True,
            barge_in_enabled=True,
            vad_config=V06_VAD_CONFIG,
            asr_config=AsrConfig(final_timeout_ms=None),
            input_generation=1,
            input_turn_id="v11-demo-input",
            session_id="v11-demo-session",
            scope_id="v11-demo-scope",
            character_id="synthetic-character",
        )
        first_handle = session.start_text_turn(
            _TURN_ID, arm_barge_in=True
        )
        session.append_text_segment(
            "SYNTH_V11_DOUBLE_TALK", "demo-double-1"
        )
        tts.deliver_all()
        session.end_text_input()
        if adaptive_clock:
            phase1_chunks = 0
            phase1_events = []
            for tick in range(_PHASE1_TICKS):
                phase1_chunks += _push_odd_chunks(
                    session, all_mic_ticks[tick]
                )
                first, second = _CLOCK_PATTERN[
                    tick % len(_CLOCK_PATTERN)
                ]
                phase1_events.extend(session.advance_output(first))
                phase1_events.extend(session.advance_output(second))
        else:
            phase1_chunks = _push_odd_chunks(session, phase1_mic_bytes)
            phase1_events = _drive_ticks(session, _PHASE1_TICKS)
        p1 = _summary_events(phase1_events)
        phase1_receipt = session.turn_receipts[-1]
        _require(
            p1["barge_interrupt_count"] == 1
            and p1["first_barge_ms"] == float(_BARGE_TICK * 10)
            and p1["speech_start_count"] == 1,
            "buffered_demo_barge_timing_gate_failed",
        )
        _require(
            phase1_receipt.state == "interrupted"
            and phase1_receipt.reason == "barge_in"
            and phase1_receipt.consumed_frames
            == _PHASE1_STOP_TICK * 240,
            "buffered_demo_interrupt_receipt_gate_failed",
        )
        _require(
            p1["transcript_final_count"] == 1
            and "SYNTH_V11_NEAR_FINAL" in p1["transcript_texts"],
            "buffered_demo_asr_event_gate_failed",
        )
        _require(
            session.active_playback_handle is None
            and session.current_mouth == 0.0
            and int(p1["lip_reset_count"]) >= 1,
            "buffered_demo_phase1_lip_reset_gate_failed",
        )

        phase1_duplex = session.duplex_diagnostics()
        recovery_handle = session.start_text_turn(
            _TURN_ID, arm_barge_in=True
        )
        _require(
            recovery_handle.turn_id == first_handle.turn_id
            and recovery_handle.playback_id > first_handle.playback_id,
            "buffered_demo_recovery_identity_gate_failed",
        )
        session.append_text_segment(
            "SYNTH_V11_RECOVERY", "demo-recovery-2"
        )
        tts.deliver_all()
        session.end_text_input()
        if adaptive_clock:
            phase2_chunks = 0
            phase2_events = []
            for tick in range(_PHASE2_TICKS):
                phase2_chunks += _push_odd_chunks(
                    session, all_mic_ticks[_PHASE1_TICKS + tick]
                )
                first, second = _CLOCK_PATTERN[
                    tick % len(_CLOCK_PATTERN)
                ]
                phase2_events.extend(session.advance_output(first))
                phase2_events.extend(session.advance_output(second))
            _push_odd_chunks(session, b"\xEE")
        else:
            phase2_chunks = _push_odd_chunks(session, phase2_mic_bytes)
            phase2_events = _drive_ticks(session, _PHASE2_TICKS)
        p2 = _summary_events(phase2_events)
        recovery_receipt = session.turn_receipts[-1]
        _require(
            p2["barge_interrupt_count"] == 0
            and p2["speech_start_count"] == 0
            and p2["transcript_final_count"] == 0
            and p2["error_codes"] == [],
            "buffered_demo_recovery_false_trigger_gate_failed",
        )
        _require(
            recovery_receipt.state == "completed"
            and recovery_receipt.turn_id == _TURN_ID
            and recovery_receipt.playback_id == recovery_handle.playback_id
            and recovery_receipt.consumed_frames == _PHASE2_TICKS * 240,
            "buffered_demo_recovery_receipt_gate_failed",
        )
        _require(
            session.active_playback_handle is None
            and session.current_mouth == 0.0
            and int(p2["lip_reset_count"]) >= 1,
            "buffered_demo_phase2_lip_reset_gate_failed",
        )
        finish_events = session.finish_input()
        _require(
            session.buffer_diagnostics()["input_accounting"][
                "pending_odd_bytes"
            ]
            == 0,
            "buffered_demo_finish_pending_bytes",
        )
        drain_events = session.drain(10)
        _require(
            session.active_playback_handle is None
            and session.current_mouth == 0.0,
            "buffered_demo_drain_terminal_gate_failed",
        )
        buffer_diag = session.buffer_diagnostics()
        duplex_diag = session.duplex_diagnostics()
        acct = buffer_diag["input_accounting"]
        frames_diag = buffer_diag["frames"]
        clock_diag = buffer_diag["output_clock"]
        resampler = buffer_diag["resampler"]
        _require(
            acct["accepted_samples_total"] == 6400
            and acct["retired_samples_total"] == 6400
            and acct["buffered_samples"] == 0
            and acct["dropped_queued_samples_total"] == 0
            and acct["dropped_incomplete_bytes_total"] == 1
            and acct["sample_conservation_ok"]
            and acct["byte_conservation_ok"]
            and acct["output_sample_partition_ok"]
            and acct["clock_accounting_ok"],
            "buffered_demo_sample_accounting_gate_failed",
        )
        _require(
            frames_diag["rendered_total"] == 40
            and frames_diag["mapped_output_samples_total"] == 6400
            and frames_diag["underrun_frames_total"] == 0
            and frames_diag["tail_pad_samples_total"] == 0
            and resampler["position_identity_ok"]
            and resampler["correction_scaled"] == 0,
            "buffered_demo_buffer_frames_gate_failed",
        )
        _require(
            clock_diag["requested_ms_total"] == 400
            and clock_diag["rendered_ms_total"] == 400
            and clock_diag["remainder_ms"] == 0
            and clock_diag["drain_calls"] == 1
            and clock_diag["drain_ms_total"] == 10,
            "buffered_demo_clock_gate_failed",
        )
        _require(
            duplex_diag["steps_completed"] == 40
            and duplex_diag["drain_ticks_completed"] == 1
            and duplex_diag["clock"]["engine_now_ms"] == 410
            and duplex_diag["clock"]["asr_now_ms"] == 410
            and duplex_diag["clock"]["unified"]
            and duplex_diag["echo"]["processed_frames"] == 40
            and duplex_diag["echo"]["modes"] == {"active": 40}
            and duplex_diag["echo"]["echo_error"] is False,
            "buffered_demo_v10_render_echo_clock_gate_failed",
        )
        _require(
            duplex_diag["reference_16k_frames_total"] == 40 * 160
            and duplex_diag["rendered_24k_frames_total"] == 41 * 240,
            "buffered_demo_v10_reference_count_gate_failed",
        )
        adaptive_diag = buffer_diag["adaptive"]
        if adaptive_clock:
            _require(
                adaptive_diag["enabled"] is True
                and adaptive_diag["mode"] == "adaptive_clock"
                and adaptive_diag["lock_events"] >= 1
                and abs(float(adaptive_diag["estimate_ppm"])) <= 1.0
                and abs(float(adaptive_diag["raw_estimate_ppm"])) <= 1.0
                and adaptive_diag["effective_ppm"] == 0
                and abs(float(adaptive_diag["trim_ppm"])) <= 1.0
                and adaptive_diag["target_samples"] == 162
                and adaptive_diag["observed_buffer_min"] == 160
                and adaptive_diag["observed_buffer_max"] == 160
                and adaptive_diag["buffer_error_samples"] == -2
                and adaptive_diag["out_of_range"] is False
                and adaptive_diag["state"] == "finished"
                and adaptive_diag["frozen"] is True
                and adaptive_diag["generation"] == 1,
                "buffered_demo_adaptive_gate_failed",
            )
        cleanup = {
            "session_closed": False,
            "close_errors": None,
            "sink_closed": False,
        }
        lip_max = max(
            float(p1["max_lip_value"]), float(p2["max_lip_value"])
        )
        summary = {
            "schema": DEMO_SUMMARY_SCHEMA,
            "backend": backend,
            "adaptive_clock": bool(adaptive_clock),
            "fixed_profiles": {
                "tts_service": V09_TTS_SERVICE,
                "tts_model": V09_TTS_MODEL,
                "tts_voice": V09_TTS_VOICE,
                "asr_service": V09_ASR_SERVICE,
                "asr_model": V09_ASR_MODEL,
            },
            "double_talk": {
                "events": p1,
                "interrupted_receipt": _receipt_summary(phase1_receipt),
                "clock_after_phase_ms": phase1_duplex["clock"][
                    "engine_now_ms"
                ],
            },
            "recovery": {
                "same_business_turn_id": True,
                "turn_id": recovery_handle.turn_id,
                "playback_id": recovery_handle.playback_id,
                "events": p2,
                "receipt": _receipt_summary(recovery_receipt),
            },
            "lip": {
                "max_value": round(lip_max, 6),
                "final_value": round(float(session.current_mouth), 6),
                "final_state": "reset",
            },
            "input_chunking": {
                "chunk_sizes": list(_ODD_CHUNK_SIZES),
                "phase1_calls": phase1_chunks,
                "phase2_calls": phase2_chunks,
                "odd_tail_bytes_dropped": 1,
                "queue_peak_samples": acct["queue_peak_samples"],
                "max_queue_samples": buffer_diag["max_queue_samples"],
            },
            "buffer": {
                "input_accounting": acct,
                "frames": frames_diag,
                "output_clock": clock_diag,
                "resampler": resampler,
                "adaptive": adaptive_diag,
                "frame_observer": {
                    "frames": frame_observer_stats["frames"],
                    "by_kind": dict(frame_observer_stats["by_kind"]),
                },
            },
            "v10_render_reference": {
                "steps_completed": duplex_diag["steps_completed"],
                "drain_ticks_completed": duplex_diag[
                    "drain_ticks_completed"
                ],
                "clock": duplex_diag["clock"],
                "echo": duplex_diag["echo"],
                "reference_16k_frames_total": duplex_diag[
                    "reference_16k_frames_total"
                ],
                "rendered_24k_frames_total": duplex_diag[
                    "rendered_24k_frames_total"
                ],
                "finish_drain_event_items": len(finish_events)
                + len(drain_events),
            },
        }
    finally:
        if session is not None:
            session.close()
            close_diag = session.diagnostics()
            cleanup = {
                "session_closed": bool(session.closed),
                "close_errors": int(close_diag.get("close_errors", 0)),
                "sink_closed": bool(
                    session.duplex_diagnostics()["sink"]["closed"]
                ),
            }
            if backend == "v06_native_silent":
                sink = session.duplex_diagnostics()["sink"]
                raw_cleanup = sink.get("cleanup", {})
                cleanup["native_cleanup"] = {
                    key: raw_cleanup.get(key)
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
                cleanup["native_metrics_after_close"] = {
                    key: sink.get(key)
                    for key in (
                        "rendered_frames_total",
                        "source_frames_consumed_total",
                        "native_sample_time_continuous",
                        "native_sample_time_mismatch_count",
                        "native_max_abs_waveform_error_lsb",
                        "failed",
                        "closed",
                    )
                }
            else:
                sink = session.duplex_diagnostics()["sink"]
                cleanup["python_sink_metrics_after_close"] = {
                    key: sink.get(key)
                    for key in (
                        "rendered_frames_total",
                        "source_frames_consumed_total",
                        "paused_silence_frames_total",
                        "underrun_silence_frames_total",
                    )
                }
            _require(
                cleanup["session_closed"]
                and cleanup["close_errors"] == 0
                and cleanup["sink_closed"],
                "buffered_demo_cleanup_gate_failed",
            )
            if backend == "v06_native_silent":
                nc = cleanup["native_cleanup"]
                nm = cleanup["native_metrics_after_close"]
                _require(
                    nc["helper_started"] is True
                    and nc["helper_exited"] is True
                    and nc["helper_exit_code"] == 0
                    and nc["cleanup_errors"] == 0
                    and nc["queue_empty"] is True
                    and nm["native_sample_time_continuous"] is True
                    and nm["native_sample_time_mismatch_count"] == 0
                    and nm["native_max_abs_waveform_error_lsb"] == 0
                    and nm["failed"] is False,
                    "buffered_demo_native_cleanup_gate_failed",
                )
            if summary is not None:
                summary["cleanup"] = cleanup
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": True,
        "backend": backend,
        "summary": summary,
    }


def _unavailable_report(backend: str, code: str) -> Dict[str, object]:
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": False,
        "backend": backend,
        "error": code,
        "summary": None,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V11 buffered duplex / clock-skew adapter demo"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline-only",
        action="store_true",
        help="run pure-Python silent rendered path (default)",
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
    parser.add_argument(
        "--adaptive",
        "--adaptive-clock",
        dest="adaptive_clock",
        action="store_true",
        help="enable V12 adaptive clock estimation/buffer control mode",
    )
    args = parser.parse_args(argv)
    if args.helper_path is not None and not args.require_native:
        parser.error("--helper-path requires --require-native")
    backend = "v06_native_silent" if args.require_native else "python_silent"
    exit_code = 0
    try:
        report = run_buffered_demo(
            backend=backend,
            helper_path=args.helper_path,
            adaptive_clock=args.adaptive_clock,
        )
    except (NativeAudioUnavailableError, NativeAudioError) as exc:
        code = "native_unavailable"
        if isinstance(exc, NativeAudioError):
            code = getattr(exc, "code", None) or "native_error"
        report = _unavailable_report(backend, code)
        exit_code = 3 if args.require_native else 1
    except Exception:
        report = _unavailable_report(
            backend, "demo_validation_failed"
        )
        exit_code = 3 if args.require_native else 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok") is True:
            s = report["summary"]
            p1 = s["double_talk"]["events"]
            p2 = s["recovery"]["events"]
            f = s["buffer"]["frames"]
            print(
                "V11 buffered demo OK: backend=%s barge_once=%d@%sms "
                "recovery_completed=%s recovered_false_triggers=%d "
                "rendered_frames=%d mapped_samples=%d odd_dropped=%d"
                % (
                    backend,
                    p1["barge_interrupt_count"],
                    p1["first_barge_ms"],
                    s["recovery"]["receipt"]["state"],
                    p2["barge_interrupt_count"],
                    f["rendered_total"],
                    f["mapped_output_samples_total"],
                    s["input_chunking"]["odd_tail_bytes_dropped"],
                )
            )
        else:
            print(
                "V11 buffered demo failed: backend=%s error=%s"
                % (backend, report.get("error"))
            )
            exit_code = exit_code or 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
