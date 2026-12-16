"""Deterministic offline V09 VoiceSession end-to-end demo.

Synthetic 16 kHz PCM -> optional/pluggable echo stage (bypassed in this baseline
demo) -> VAD -> scripted ASR -> explicit upstream incremental text -> simulated
TTS -> V02 playback receipts and V08 lip -> barge-in interrupt and recovery.
Both the pure-Python silent sink and the V06 native silent renderer are
supported. No network, microphone, speaker, credentials, or real audio data are
used.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path
from typing import Dict, List, Optional

from audio_input import VadConfig
from native_audio import (
    DEFAULT_HELPER_PATH,
    MacOSNativeAudioOutput,
    NativeAudioError,
    NativeAudioUnavailableError,
)
from simulated_transport import SimulatedTransport
from streaming_asr import AsrScript, ScriptedAsrTransport
from voice_engine import PcmFormat, SegmentSpec
from voice_session import (
    VOICE_SESSION_EVENT_TYPES,
    VoiceSession,
    VoiceSessionEvent,
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(f"V09 demo verification failed: {message}")


def synthetic_tone_pcm(
    sample_rate: int, duration_ms: int, *, frequency: float = 440.0, amplitude: float = 0.32
) -> bytes:
    frames = sample_rate * duration_ms // 1000
    samples = [
        int(round(math.sin(2.0 * math.pi * frequency * i / sample_rate) * amplitude * 32768))
        for i in range(frames)
    ]
    return struct.pack(f"<{frames}h", *samples)


def synthetic_utterance_pcm(
    sample_rate: int = 16000, speech_ms: int = 220, silence_ms: int = 100
) -> bytes:
    return synthetic_tone_pcm(sample_rate, speech_ms, amplitude=0.42) + bytes(
        sample_rate * silence_ms // 1000 * 2
    )


def _synthetic_tts_audio(segment: SegmentSpec, fmt: PcmFormat) -> bytes:
    # Two deterministic 160 ms tone pieces per segment; content ignored.
    return synthetic_tone_pcm(
        fmt.sample_rate, 160, frequency=520.0 + (segment.seq % 2) * 110.0
    )


def _event_dicts(events: List[VoiceSessionEvent], kind: str) -> List[Dict[str, object]]:
    return [event.to_dict() for event in events if event.type == kind]


def run_voice_session_demo(
    *,
    sink: Optional[object] = None,
    path_name: str = "pure_python",
) -> Dict[str, object]:
    asr_transport = ScriptedAsrTransport(
        [
            AsrScript(
                partials=("SYNTHETIC_PARTIAL_1",),
                final="SYNTHETIC_FINAL_1",
            ),
            AsrScript(
                partials=("SYNTHETIC_PARTIAL_2A", "SYNTHETIC_PARTIAL_2B"),
                final="SYNTHETIC_FINAL_2",
            ),
        ],
        auto_emit=True,
    )
    tts_transport = SimulatedTransport(
        chunk_ms=20,
        audio_factory=_synthetic_tts_audio,
        plan_on_start=True,
    )
    vad_config = VadConfig(
        onset_frames=2,
        min_silence_ms=60,
        pre_roll_ms=40,
        max_utterance_ms=2000,
    )
    session = VoiceSession(
        asr_transport=asr_transport,
        tts_transport=tts_transport,
        sink=sink,
        vad_config=vad_config,
        echo_enabled=True,
        character_id="synthetic-character",
        session_id=f"v09-{path_name}",
        scope_id=f"v09-{path_name}",
        barge_in_enabled=True,
        voice_enabled=True,
        lip_capable=True,
    )
    try:
        # 1) Input PCM -> VAD -> simulated streaming ASR -> partial/final transcripts.
        first_utterance = synthetic_utterance_pcm()
        session.push_reference_pcm(bytes(len(first_utterance)))
        session.feed_input_pcm(first_utterance)
        _require(
            session.active_playback_handle is None,
            "transcript must not auto-play",
        )
        # 2) Upstream explicitly submits incremental TTS segments.
        first_handle = session.start_text_turn("synthetic-turn-1")
        _require(session.active_playback_handle is first_handle, "first handle identity")
        session.append_text_segment("SYNTHETIC_SEGMENT_1", "seg-1")
        tts_transport.deliver_all()
        session.advance(40)
        session.append_text_segment("SYNTHETIC_SEGMENT_2", "seg-2")
        tts_transport.deliver_all()
        session.end_text_input()
        session.advance(300)
        # 3) Barge-in interrupts an active playback, then recovery reuses the
        #    same business turn_id under a new playback generation.
        barge_handle = session.start_text_turn(
            "synthetic-business-id", arm_barge_in=True
        )
        _require(session.active_playback_handle is barge_handle, "barge handle identity")
        session.append_text_segment("SYNTHETIC_BEFORE_BARGE", "barge-seg")
        tts_transport.deliver_all()
        session.end_text_input()
        session.advance(60)
        _require(session.current_mouth > 0.0, "lip must open on consumed audio")
        second_utterance = synthetic_utterance_pcm()
        session.push_reference_pcm(bytes(len(second_utterance)))
        session.feed_input_pcm(second_utterance)
        _require(session.active_playback_handle is None, "barge-in must stop playback")
        _require(session.current_mouth == 0.0, "barge-in must close lip")
        recovery_handle = session.start_text_turn(
            "synthetic-business-id", arm_barge_in=True
        )
        _require(
            session.active_playback_handle is recovery_handle,
            "recovery handle identity",
        )
        _require(
            recovery_handle.playback_id > barge_handle.playback_id,
            "recovery playback generation",
        )
        session.append_text_segment("SYNTHETIC_RECOVERY_REPLY", "recovery-seg")
        tts_transport.deliver_all()
        session.end_text_input()
        session.advance(250)
        _require(session.current_mouth == 0.0, "completed playback must close lip")
        # Late old-generation transport event must be dropped without receipts/lip.
        receipt_count_before = len(session.turn_receipts)
        tts_transport.emit_chunk(barge_handle.playback_id, 0, b"\x00\x00\x01\x00")
        session.advance(10)
        _require(
            len(session.turn_receipts) == receipt_count_before,
            "late event must not add receipt",
        )
        events = session.events
        diagnostics_before_close = session.diagnostics()
        clock_now = session.now_ms
        session.close()
        diagnostics = session.diagnostics()
        native_metrics: Optional[Dict[str, object]] = None
        cleanup_metrics: Optional[Dict[str, object]] = None
        if isinstance(sink, MacOSNativeAudioOutput):
            native_metrics = sink.native_metrics()
            cleanup_metrics = sink.cleanup_metrics()
        transcripts = _event_dicts(events, "transcript")
        receipts = _event_dicts(events, "turn_receipt")
        lip_events = _event_dicts(events, "lip")
        barge_events = _event_dicts(events, "barge_in")
        error_events = _event_dicts(events, "error")
        _require(len(error_events) == 0, "offline demo must have no engineering errors")
        _require(
            any(e.get("state") == "completed" for e in transcripts),
            "transcript completion",
        )
        _require(
            any(
                e.get("state") == "completed"
                and e.get("turn_id") == "synthetic-turn-1"
                for e in receipts
            ),
            "first turn receipt",
        )
        _require(
            any(
                e.get("state") == "interrupted"
                and e.get("reason") == "barge_in"
                and e.get("turn_id") == "synthetic-business-id"
                for e in receipts
            ),
            "barge-in turn receipt",
        )
        _require(
            any(e.get("state") == "interrupted" for e in barge_events),
            "barge-in event",
        )
        recovery_receipt = [
            e
            for e in receipts
            if e.get("state") == "completed"
            and e.get("turn_id") == "synthetic-business-id"
        ]
        _require(bool(recovery_receipt), "recovery playback must complete")
        _require(
            recovery_receipt[0]["playback_id"] > barge_handle.playback_id,
            "recovery playback id",
        )
        _require(
            not session.voice_enabled and not session.lip_capable,
            "closed capabilities must be false",
        )
        _require(bool(lip_events), "lip events present")
        _require(float(lip_events[-1]["lip_value"]) == 0.0, "final lip zero")
        _require(lip_events[-1]["state"] == "reset", "final lip reset")
        _require(
            max(float(e["lip_value"]) for e in lip_events) > 0.0,
            "lip opens on consumed audio",
        )
        _require(session.closed and diagnostics["closed"], "session closed")
        _require(
            asr_transport.closed and tts_transport.closed,
            "transports closed",
        )
        _require(session.lip_processor.closed, "lip processor closed")
        _require(not diagnostics_before_close["echo_error"], "echo no error")
        _require(
            diagnostics_before_close["echo_frames_processed"] == 64,
            "echo frame count",
        )
        _require(
            session.echo_processor is not None and session.echo_processor.closed,
            "echo closed",
        )
        echo_closed_after = diagnostics["echo"]["closed"]
        helper_summary: Optional[Dict[str, object]] = None
        if cleanup_metrics is not None:
            helper_summary = {
                key: cleanup_metrics.get(key)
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
        _require(
            all(event.type in VOICE_SESSION_EVENT_TYPES for event in events),
            "event types",
        )
        summary: Dict[str, object] = {
            "schema": "v09.voice-session-demo.v1",
            "path": path_name,
            "ok": True,
            "session": {
                "session_id": session.session_id,
                "scope_id": session.scope_id,
                "character_id": session.character_id,
            },
            "clock": {
                "now_ms": clock_now,
                "block_ms": 10,
                "unified": (
                    diagnostics_before_close["now_ms"]
                    == diagnostics_before_close["asr"]["now_ms"]
                ),
            },
            "capabilities": {
                "voice_enabled_explicit_opt_in": True,
                "lip_capable_explicit_opt_in": True,
                "echo_enabled_explicit_opt_in": True,
                "after_close": {
                    "voice_enabled": session.voice_enabled,
                    "lip_capable": session.lip_capable,
                    "echo_enabled": diagnostics["echo_enabled"],
                    "lip_active": diagnostics["lip"]["active"],
                    "lip_capable": diagnostics["lip"]["lip_capable"],
                },
            },
            "event_counts": {
                kind: sum(1 for e in events if e.type == kind)
                for kind in sorted(VOICE_SESSION_EVENT_TYPES)
                if any(e.type == kind for e in events)
            },
            "transcripts": [
                {
                    key: item[key]
                    for key in (
                        "state",
                        "text",
                        "is_final",
                        "terminal",
                        "recognition_generation",
                        "utterance_id",
                    )
                    if key in item
                }
                for item in transcripts
                if item.get("state")
                in {"partial", "completed", "failed", "cancelled", "superseded"}
            ],
            "playback": {
                "turn_receipts": [
                    {
                        key: item[key]
                        for key in (
                            "playback_id",
                            "turn_id",
                            "state",
                            "reason",
                            "consumed_frames",
                            "consumed_bytes",
                            "position_ms",
                        )
                        if key in item
                    }
                    for item in receipts
                    if item.get("terminal")
                ],
                "barge_in": barge_events,
                "dropped_late_events": diagnostics_before_close["playback"][
                    "dropped_events"
                ],
                "turn_count": len(session.turn_receipts),
                "first_playback_id": first_handle.playback_id,
                "barge_playback_id": barge_handle.playback_id,
                "recovery_playback_id": recovery_handle.playback_id,
                "same_business_turn_reused": (
                    barge_handle.turn_id == recovery_handle.turn_id
                ),
            },
            "lip": {
                "event_count": len(lip_events),
                "max_value": round(
                    max(float(e["lip_value"]) for e in lip_events), 6
                ),
                "final_value": float(lip_events[-1]["lip_value"]),
                "final_state": lip_events[-1]["state"],
                "final_reason": lip_events[-1].get("reason"),
                "timeline_points": len(session.lip_timeline_points),
            },
            "echo": {
                "enabled": True,
                "frames_processed": diagnostics_before_close[
                    "echo_frames_processed"
                ],
                "modes": diagnostics_before_close["echo_modes"],
                "generation": diagnostics_before_close["echo_generation"],
                "closed": echo_closed_after,
            },
            "cleanup": {
                "session_closed": session.closed,
                "asr_transport_closed": asr_transport.closed,
                "tts_transport_closed": tts_transport.closed,
                "lip_closed": session.lip_processor.closed,
                "helper": helper_summary,
            },
            "histories": diagnostics_before_close["histories"],
            "close_errors": diagnostics["close_errors"],
            "diagnostics_after_close": {
                "closed": diagnostics["closed"],
                "pipeline_closed": diagnostics["pipeline_closed"],
                "now_ms": diagnostics["now_ms"],
                "events_retained": diagnostics["events_retained"],
                "events_truncated": diagnostics["events_truncated"],
                "playback": {
                    key: diagnostics["playback"][key]
                    for key in (
                        "closed",
                        "active",
                        "turn_receipts",
                        "segment_receipts",
                        "dropped_events",
                        "callback_errors",
                    )
                },
            },
        }
        if native_metrics is not None:
            summary["native"] = native_metrics
        return summary
    except Exception:
        if not session.closed:
            session.close()
        raise


def run_pure_python_demo() -> Dict[str, object]:
    return run_voice_session_demo(path_name="pure_python")


def run_native_demo(helper_path: Optional[Path] = None) -> Dict[str, object]:
    helper = Path(helper_path) if helper_path is not None else DEFAULT_HELPER_PATH
    if not helper.exists():
        raise NativeAudioUnavailableError("helper_missing", "V06 native helper unavailable")
    sink = MacOSNativeAudioOutput(
        PcmFormat(sample_rate=24000), helper_path=helper
    )
    try:
        return run_voice_session_demo(sink=sink, path_name="v06_native_silent")
    finally:
        if not sink.closed:
            try:
                sink.close()
            except Exception:
                pass


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline-only",
        action="store_true",
        help="run only the pure-Python silent sink path",
    )
    mode.add_argument(
        "--require-native",
        action="store_true",
        help="fail with exit 3 if the V06 native path is unavailable",
    )
    parser.add_argument(
        "--helper-path",
        help="optional path to the V06 native renderer helper",
    )
    parser.add_argument("--json", action="store_true", help="print JSON summary")
    args = parser.parse_args(argv)
    report: Dict[str, object] = {
        "schema": "v09.voice-session-demo-report.v1",
        "pure_python": None,
        "native": None,
    }
    exit_code = 0
    try:
        report["pure_python"] = run_pure_python_demo()
    except Exception as exc:
        report["pure_python"] = {"ok": False, "error": type(exc).__name__}
        exit_code = 1
    if not args.offline_only:
        try:
            report["native"] = run_native_demo(
                Path(args.helper_path) if args.helper_path else None
            )
        except (NativeAudioUnavailableError, NativeAudioError, OSError) as exc:
            report["native"] = {
                "ok": False,
                "status": "unavailable",
                "error": getattr(exc, "code", type(exc).__name__),
            }
            if args.require_native:
                exit_code = 3
        except Exception as exc:
            report["native"] = {
                "ok": False,
                "status": "failed",
                "error": type(exc).__name__,
            }
            if args.require_native:
                exit_code = 3
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        pure = report.get("pure_python") or {}
        native = report.get("native")
        print(
            "V09 pure_python:",
            "ok" if pure.get("ok") else "FAILED",
            "events=",
            pure.get("event_counts"),
            "lip_max=",
            (pure.get("lip") or {}).get("max_value"),
        )
        if native is None:
            print("V09 native: skipped (--offline-only)")
        elif native.get("ok"):
            print(
                "V09 native: ok",
                "frames=",
                (native.get("native") or {}).get("rendered_frames_total"),
                "lip_max=",
                (native.get("lip") or {}).get("max_value"),
            )
        else:
            print("V09 native: unavailable", native.get("error"))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
