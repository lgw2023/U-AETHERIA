"""V06 reusable native offline verification and silent bidirectional scene.

Everything here is synthetic/offline: the native output uses the compiled
AVAudioEngine manual-rendering helper (no hardware I/O), V03 input receives
independent 16 kHz synthetic PCM, VAD is the existing energy VAD, ASR is the
existing scripted simulator, and barge-in is the existing explicitly bound
BargeInController. There is no real duplex device, no microphone, no speaker,
no acoustic echo cancellation, no network, and no dialogue/character policy.
"""

from __future__ import annotations

import io
import os
import struct
import wave
from typing import Dict, List, Optional, Tuple

from audio_input import VadConfig, VadEvent
from barge_in import BargeInController, BargeInResult
from native_audio import MacOSNativeAudioOutput
from simulated_transport import SimulatedTransport
from streaming_asr import (
    AsrConfig,
    AsrResult,
    AsrScript,
    ScriptedAsrTransport,
    VoiceInputPipeline,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
    TurnReceipt,
)

FMT16 = PcmFormat(sample_rate=16000)
FMT24 = PcmFormat(sample_rate=24000)
DEFAULT_BLOCK_MS = 10
DEFAULT_CHUNK_MS = 20
DEFAULT_WAV_MAX_BYTES = 8 * 1024 * 1024
V06_VAD_CONFIG = VadConfig(
    onset_frames=2,
    min_silence_ms=60,
    pre_roll_ms=40,
    max_utterance_ms=2000,
)


class NativeSceneError(RuntimeError):
    """Sanitized failure from a V06 native verification/scene check."""

    def __init__(self, code: str, message: Optional[str] = None) -> None:
        self.code = code
        super().__init__(message or f"V06 scene failed: {code}")


class WavInputError(ValueError):
    """Read-only explicit WAV input rejected with a fixed safe code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"WAV input rejected: {code}")


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise NativeSceneError(code)


def decode_pcm16_wav_24k_bytes(data: bytes) -> Tuple[bytes, Dict[str, object]]:
    """Decode a 24 kHz mono uncompressed PCM16LE WAV from bytes (no I/O)."""

    if not isinstance(data, (bytes, bytearray, memoryview)):
        raise WavInputError("wav_invalid")
    raw = bytes(data)
    if not raw:
        raise WavInputError("wav_invalid")
    try:
        with wave.open(io.BytesIO(raw), "rb") as wav_file:
            channels = wav_file.getnchannels()
            sample_width = wav_file.getsampwidth()
            sample_rate = wav_file.getframerate()
            compression = wav_file.getcomptype()
            declared_frames = wav_file.getnframes()
            if (
                channels != 1
                or sample_width != 2
                or sample_rate != 24000
                or compression != "NONE"
            ):
                raise WavInputError("wav_format_invalid")
            if declared_frames <= 0:
                raise WavInputError("wav_empty")
            pcm = wav_file.readframes(declared_frames)
            extra = wav_file.readframes(1)
    except WavInputError:
        raise
    except Exception:
        raise WavInputError("wav_invalid") from None
    if extra:
        raise WavInputError("wav_invalid")
    if len(pcm) != declared_frames * 2:
        raise WavInputError("wav_truncated")
    info: Dict[str, object] = {
        "sample_rate": sample_rate,
        "channels": channels,
        "sample_width": sample_width,
        "encoding": "PCM16LE",
        "frames": declared_frames,
        "duration_ms": round(declared_frames * 1000.0 / sample_rate, 3),
        "bytes": len(pcm),
    }
    return pcm, info


def load_pcm16_wav_24k_readonly(
    input_wav: str | os.PathLike[str],
    *,
    max_bytes: int = DEFAULT_WAV_MAX_BYTES,
) -> Tuple[bytes, Dict[str, object]]:
    """Read an explicit 24k mono PCM16LE WAV once, read-only and bounded."""

    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    try:
        handle = open(os.fspath(input_wav), "rb")
    except (OSError, TypeError):
        raise WavInputError("wav_unreadable") from None
    with handle:
        try:
            data = handle.read(max_bytes + 1)
        except OSError:
            raise WavInputError("wav_unreadable") from None
    if len(data) > max_bytes:
        raise WavInputError("wav_too_large")
    return decode_pcm16_wav_24k_bytes(data)


def default_synthetic_output_pcm() -> bytes:
    """245 ms (5880 frames) 24k tone -> 25 native 10 ms ticks with 120 fill frames."""

    return tone_pcm(
        245,
        freq_hz=440.0,
        amplitude=0.35,
        sample_rate=24000,
    )


def _native_cleanup_ok(cleanup: Dict[str, object]) -> bool:
    return bool(
        cleanup.get("closed")
        and cleanup.get("helper_started")
        and cleanup.get("helper_exited")
        and cleanup.get("pipes_closed")
        and cleanup.get("queue_empty")
        and cleanup.get("shutdown_acknowledged")
        and int(cleanup.get("cleanup_errors", 1)) == 0
    )


def _safe_cleanup(cleanup: Dict[str, object]) -> Dict[str, object]:
    return {
        "closed": bool(cleanup.get("closed")),
        "helper_started": bool(cleanup.get("helper_started")),
        "helper_exited": bool(cleanup.get("helper_exited")),
        "helper_exit_code": cleanup.get("helper_exit_code"),
        "shutdown_acknowledged": bool(cleanup.get("shutdown_acknowledged")),
        "pipes_closed": bool(cleanup.get("pipes_closed")),
        "queue_empty": bool(cleanup.get("queue_empty")),
        "cleanup_errors": int(cleanup.get("cleanup_errors", 0)),
    }


def _wait_turn_complete(
    engine: PlaybackEngine, playback_id: int, *, max_ticks: int, block_ms: int
) -> TurnReceipt:
    ticks = 0
    while engine.active_handle is not None and ticks < max_ticks:
        engine.advance(block_ms)
        ticks += 1
    _require(engine.active_handle is None, "verification_incomplete")
    receipts = [
        receipt
        for receipt in engine.turn_receipts
        if receipt.playback_id == playback_id
    ]
    _require(len(receipts) == 1, "turn_receipt_not_unique")
    return receipts[0]


def run_native_pcm_verification(
    pcm: bytes,
    *,
    sample_rate: int = 24000,
    helper_path: Optional[str | os.PathLike[str]] = None,
    block_ms: int = DEFAULT_BLOCK_MS,
    chunk_ms: int = DEFAULT_CHUNK_MS,
    source: str = "synthetic",
) -> Dict[str, object]:
    """Render one synthetic/caller PCM segment through native offline audio."""

    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise TypeError("pcm must be bytes-like")
    data = bytes(pcm)
    _require(len(data) > 0, "pcm_empty")
    _require(len(data) % 2 == 0, "pcm_odd_bytes")
    if sample_rate not in (16000, 24000, 48000):
        raise ValueError("sample_rate must be 16000, 24000 or 48000")
    fmt = PcmFormat(sample_rate=sample_rate)
    frames = len(data) // 2
    tick_frames = fmt.frames_for_ms(block_ms)
    _require(tick_frames > 0, "invalid_block_ms")
    max_ticks = (frames + tick_frames - 1) // tick_frames + 4
    sink = MacOSNativeAudioOutput(fmt, helper_path=helper_path)
    engine: Optional[PlaybackEngine] = None
    try:
        transport = SimulatedTransport(
            chunk_ms=chunk_ms,
            audio_factory=lambda segment, out_fmt: data,
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink,
            block_ms=block_ms,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.start_turn(
            "v06-native-verify",
            [SegmentSpec(0, "V06_NATIVE_SOURCE", "v06-native-seg")],
        )
        delivered = transport.deliver_all()
        _require(delivered > 0, "transport_no_events")
        receipt = _wait_turn_complete(
            engine, handle.playback_id, max_ticks=max_ticks, block_ms=block_ms
        )
        _require(receipt.state == "completed", "turn_not_completed")
        _require(receipt.consumed_frames == frames, "receipt_consumed_frames_mismatch")
        _require(receipt.consumed_bytes == len(data), "receipt_consumed_bytes_mismatch")
        _require(receipt.received_bytes == len(data), "receipt_received_bytes_mismatch")
        _require(
            sink.source_frames_consumed_total == frames,
            "sink_source_frames_mismatch",
        )
        _require(
            sink.source_frames_by_playback_id.get(handle.playback_id) == frames,
            "sink_generation_source_frames_mismatch",
        )
        _require(sink.pending_bytes() == 0, "sink_not_drained")
        _require(engine.now_ms == sink.now_ms, "engine_native_clock_mismatch")
        _require(engine.current_mouth == 0.0, "mouth_not_reset")
        _require(bool(engine.lipsync_timeline), "lipsync_timeline_empty")
        _require(engine.lipsync_timeline[-1].kind == "reset", "last_cue_not_reset")
        _require(engine.lipsync_timeline[-1].openness == 0.0, "reset_openness_nonzero")
        audio_cues = [c for c in engine.lipsync_timeline if c.kind == "audio"]
        _require(
            all(c.seq == 0 and c.playback_id == handle.playback_id for c in audio_cues),
            "lipsync_cue_generation_mismatch",
        )
        _require(
            all(c.openness >= 0.0 and c.openness <= 1.0 for c in audio_cues),
            "lipsync_openness_range",
        )
        native = sink.native_metrics()
        ticks = (
            sink.rendered_frames_total + tick_frames - 1
        ) // tick_frames
        expected_underrun = ticks * tick_frames - frames
        _require(
            sink.underrun_silence_frames_total == expected_underrun,
            "underrun_fill_mismatch",
        )
        _require(
            sink.rendered_frames_total
            == sink.source_frames_consumed_total
            + sink.underrun_silence_frames_total
            + sink.paused_silence_frames_total,
            "render_clock_accounting_mismatch",
        )
        _require(
            native.get("engine") == "AVAudioEngine"
            and native.get("manual_rendering_mode") == "offline",
            "native_metadata_mismatch",
        )
        metrics: Dict[str, object] = {
            "mode": "native_pcm_verification",
            "source": source,
            "engine": native.get("engine"),
            "manual_rendering_mode": native.get("manual_rendering_mode"),
            "device_io": native.get("device_io"),
            "sample_rate": sample_rate,
            "block_ms": block_ms,
            "tick_frames": tick_frames,
            "input_frames": frames,
            "input_bytes": len(data),
            "input_duration_ms": round(frames * 1000.0 / sample_rate, 3),
            "native_rendered_frames_total": sink.rendered_frames_total,
            "native_render_calls": native.get("native_render_calls"),
            "source_frames_consumed_total": sink.source_frames_consumed_total,
            "source_frames_by_playback_id": dict(sink.source_frames_by_playback_id),
            "underrun_silence_frames_total": sink.underrun_silence_frames_total,
            "paused_silence_frames_total": sink.paused_silence_frames_total,
            "silence_fill_frames_total": sink.silence_fill_frames_total,
            "render_clock_ms": sink.now_ms,
            "engine_now_ms": engine.now_ms,
            "source_clock_ms": native.get("source_clock_ms"),
            "native_non_silent_frames_total": native.get(
                "native_non_silent_frames_total"
            ),
            "native_peak": native.get("native_peak"),
            "native_rms": native.get("native_rms"),
            "native_max_abs_waveform_error_lsb": native.get(
                "native_max_abs_waveform_error_lsb"
            ),
            "native_sample_time_before_last": native.get(
                "native_sample_time_before_last"
            ),
            "native_sample_time_after_last": native.get(
                "native_sample_time_after_last"
            ),
            "native_sample_time_tick_start": native.get(
                "native_sample_time_tick_start"
            ),
            "native_sample_time_tick_end": native.get("native_sample_time_tick_end"),
            "native_sample_time_continuous": native.get(
                "native_sample_time_continuous"
            ),
            "clock_source": native.get("clock_source"),
            "hardware_clock_connected": False,
            "turn_state": receipt.state,
            "receipt_consumed_frames": receipt.consumed_frames,
            "receipt_consumed_bytes": receipt.consumed_bytes,
            "receipt_position_ms": round(receipt.position_ms, 3),
            "audio_cue_count": len(audio_cues),
            "max_mouth_openness": round(
                max((c.openness for c in audio_cues), default=0.0), 6
            ),
            "final_mouth_openness": engine.current_mouth,
            "discarded_bytes_total": sink.discarded_bytes_total,
        }
    finally:
        if engine is not None:
            engine.close()
        else:
            sink.close()
    cleanup = sink.cleanup_metrics()
    _require(_native_cleanup_ok(cleanup), "native_cleanup_failed")
    metrics["cleanup"] = _safe_cleanup(cleanup)
    metrics["cleanup_ok"] = True
    return metrics


def run_wav_native_file_verification(
    input_wav: str | os.PathLike[str],
    *,
    helper_path: Optional[str | os.PathLike[str]] = None,
    block_ms: int = DEFAULT_BLOCK_MS,
    chunk_ms: int = DEFAULT_CHUNK_MS,
    max_bytes: int = DEFAULT_WAV_MAX_BYTES,
) -> Dict[str, object]:
    """Pure offline native verification of an explicit 24k mono PCM16 WAV."""

    pcm, wav_info = load_pcm16_wav_24k_readonly(input_wav, max_bytes=max_bytes)
    metrics = run_native_pcm_verification(
        pcm,
        sample_rate=24000,
        helper_path=helper_path,
        block_ms=block_ms,
        chunk_ms=chunk_ms,
        source="explicit_wav",
    )
    metrics["wav"] = dict(wav_info)
    return metrics


def run_native_pause_resume_verification(
    *,
    helper_path: Optional[str | os.PathLike[str]] = None,
    block_ms: int = DEFAULT_BLOCK_MS,
) -> Dict[str, object]:
    """Simulate an output interruption: native silence while paused, source kept."""

    fmt = FMT24
    tick_frames = fmt.frames_for_ms(block_ms)
    pcm = tone_pcm(120, freq_hz=330.0, amplitude=0.30, sample_rate=24000)
    frames = len(pcm) // 2
    sink = MacOSNativeAudioOutput(fmt, helper_path=helper_path)
    engine: Optional[PlaybackEngine] = None
    try:
        transport = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, out_fmt: pcm,
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink,
            block_ms=block_ms,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.start_turn(
            "v06-pause-resume",
            [SegmentSpec(0, "V06_PAUSE_RESUME", "v06-pause-seg")],
        )
        transport.deliver_all()
        engine.advance(block_ms)
        engine.advance(block_ms)
        consumed_before_pause = sink.source_frames_consumed_total
        _require(consumed_before_pause == 2 * tick_frames, "pause_pre_consume_mismatch")
        _require(engine.current_mouth > 0.0, "pause_pre_mouth_zero")
        sink.pause()
        engine.advance(block_ms)
        engine.advance(block_ms)
        _require(
            sink.source_frames_consumed_total == consumed_before_pause,
            "paused_source_consumed",
        )
        _require(sink.paused_silence_frames_total == 2 * tick_frames, "paused_fill_mismatch")
        _require(engine.current_mouth == 0.0, "paused_mouth_not_zero")
        _require(sink.pending_bytes() == len(pcm) - consumed_before_pause * 2, "paused_queue_lost")
        sink.resume()
        receipt = _wait_turn_complete(
            engine,
            handle.playback_id,
            max_ticks=(frames // tick_frames) + 4,
            block_ms=block_ms,
        )
        _require(receipt.state == "completed", "pause_turn_not_completed")
        _require(receipt.consumed_frames == frames, "pause_consumed_frames_mismatch")
        _require(sink.source_frames_consumed_total == frames, "pause_source_frames_mismatch")
        _require(
            sink.rendered_frames_total == frames + 2 * tick_frames,
            "pause_render_clock_mismatch",
        )
        _require(sink.underrun_silence_frames_total == 0, "pause_unexpected_underrun")
        _require(engine.current_mouth == 0.0, "pause_final_mouth_nonzero")
        native = sink.native_metrics()
        metrics: Dict[str, object] = {
            "mode": "native_pause_resume_verification",
            "sample_rate": 24000,
            "block_ms": block_ms,
            "input_frames": frames,
            "source_frames_consumed_total": sink.source_frames_consumed_total,
            "source_frames_by_playback_id": dict(sink.source_frames_by_playback_id),
            "native_rendered_frames_total": sink.rendered_frames_total,
            "underrun_silence_frames_total": sink.underrun_silence_frames_total,
            "paused_silence_frames_total": sink.paused_silence_frames_total,
            "render_clock_ms": sink.now_ms,
            "mouth_during_pause": engine.current_mouth,
            "max_mouth_openness": round(
                max(
                    (c.openness for c in engine.lipsync_timeline if c.kind == "audio"),
                    default=0.0,
                ),
                6,
            ),
            "turn_state": receipt.state,
            "receipt_consumed_frames": receipt.consumed_frames,
            "native_non_silent_frames_total": native.get(
                "native_non_silent_frames_total"
            ),
            "native_peak": native.get("native_peak"),
            "native_max_abs_waveform_error_lsb": native.get(
                "native_max_abs_waveform_error_lsb"
            ),
            "native_sample_time_before_last": native.get(
                "native_sample_time_before_last"
            ),
            "native_sample_time_after_last": native.get(
                "native_sample_time_after_last"
            ),
            "native_sample_time_tick_start": native.get(
                "native_sample_time_tick_start"
            ),
            "native_sample_time_tick_end": native.get("native_sample_time_tick_end"),
            "native_sample_time_continuous": native.get(
                "native_sample_time_continuous"
            ),
            "clock_source": native.get("clock_source"),
            "hardware_clock_connected": False,
        }
    finally:
        if engine is not None:
            engine.close()
        else:
            sink.close()
    cleanup = sink.cleanup_metrics()
    _require(_native_cleanup_ok(cleanup), "native_cleanup_failed")
    metrics["cleanup"] = _safe_cleanup(cleanup)
    metrics["cleanup_ok"] = True
    return metrics


def _v06_barge_speech_start(input_generation: int, utterance_id: int = 1) -> VadEvent:
    return VadEvent(
        type="speech_start",
        utterance_id=utterance_id,
        input_generation=input_generation,
        sample_rate=16000,
        start_sample=0,
        end_sample=320,
        start_ms=0.0,
        end_ms=20.0,
    )


def run_bidirectional_silent_scene(
    *,
    helper_path: Optional[str | os.PathLike[str]] = None,
    block_ms: int = DEFAULT_BLOCK_MS,
) -> Dict[str, object]:
    """Synchronous native playback + independent 16k V03 input + barge-in."""

    # Independent synthetic input (16 kHz, 600 ms first phase; 300 ms consumed
    # through speech_end, with the remaining ticks idle after interruption).
    s16 = lambda ms: silence_pcm(ms, sample_rate=16000)
    t16 = lambda ms, amp=0.35: tone_pcm(
        ms, amplitude=amp, sample_rate=16000, freq_hz=520.0
    )
    first_input = s16(40) + t16(20, 0.8) + s16(80) + t16(100) + s16(60)
    second_input = s16(40) + t16(20, 0.8) + s16(140)
    input_tick_bytes = 16000 * block_ms // 1000 * 2  # 320 bytes / 10 ms
    _require(
        len(first_input) % input_tick_bytes == 0
        and len(second_input) % input_tick_bytes == 0,
        "scene_input_tick_align",
    )
    old_pcm = tone_pcm(600, freq_hz=330.0, amplitude=0.35, sample_rate=24000)
    new_pcm = tone_pcm(200, freq_hz=660.0, amplitude=0.30, sample_rate=24000)
    payloads = {
        "V06_OLD_PLAYBACK": old_pcm,
        "V06_NEW_PLAYBACK": new_pcm,
    }
    output_tick_frames = FMT24.frames_for_ms(block_ms)
    _require(len(old_pcm) % 480 == 0 and len(new_pcm) % 480 == 0, "scene_pcm_align")

    sink = MacOSNativeAudioOutput(FMT24, helper_path=helper_path)
    engine: Optional[PlaybackEngine] = None
    controller: Optional[BargeInController] = None
    old_pipeline: Optional[VoiceInputPipeline] = None
    new_pipeline: Optional[VoiceInputPipeline] = None
    try:
        transport = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, out_fmt: payloads[segment.text],
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink,
            block_ms=block_ms,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        controller = BargeInController(
            engine, enabled=True, reason="v06_barge_in"
        )
        old_asr_sim = ScriptedAsrTransport(
            [
                AsrScript(
                    partials=("v06-partial",),
                    final="SYNTHETIC_V06_BARGE",
                    partial_at_bytes=(1000,),
                ),
                AsrScript(final="SYNTHETIC_V06_RECOVERY_UNUSED"),
            ],
            auto_emit=True,
        )
        old_pipeline = VoiceInputPipeline(
            FMT16,
            frame_ms=20,
            vad_config=V06_VAD_CONFIG,
            asr_transport=old_asr_sim,
            asr_config=AsrConfig(final_timeout_ms=None),
            turn_id="v06-bidi-turn",
            input_generation=1,
        )

        first_handle = engine.start_turn(
            "v06-bidi-turn",
            [SegmentSpec(0, "V06_OLD_PLAYBACK", "v06-old")],
        )
        transport.deliver_all()
        first_binding = controller.arm(
            input_generation=1, playback_id=first_handle.playback_id
        )

        vad_counts: Dict[str, int] = {}
        barge_interrupted = 0
        barge_outcomes: List[BargeInResult] = []
        speech_start_events = 0
        speech_end_events = 0
        old_max_mouth = 0.0
        mouth_after_interrupt: Optional[float] = None
        old_asr_results: List[AsrResult] = []
        first_phase_ticks = len(first_input) // input_tick_bytes
        for tick in range(first_phase_ticks):
            chunk = first_input[
                tick * input_tick_bytes : (tick + 1) * input_tick_bytes
            ]
            events = old_pipeline.feed(chunk)
            for event in events:
                vad_counts[event.type] = vad_counts.get(event.type, 0) + 1
                if event.type == "speech_start":
                    speech_start_events += 1
                if event.type == "speech_end":
                    speech_end_events += 1
                outcome = controller.on_vad_event(first_binding, event)
                barge_outcomes.append(outcome)
                if outcome.action == "interrupted":
                    barge_interrupted += 1
                if event.type == "speech_start":
                    repeat = controller.on_vad_event(first_binding, event)
                    _require(
                        repeat.action == "ignored"
                        and repeat.reason == "already_triggered",
                        "barge_repeat_not_ignored",
                    )
                    barge_outcomes.append(repeat)
                    mouth_after_interrupt = engine.current_mouth
            engine.advance(block_ms)
            if engine.current_mouth > old_max_mouth and engine.active_handle is not None:
                old_max_mouth = engine.current_mouth
            old_asr_results.extend(old_pipeline.poll_asr())
            if (
                mouth_after_interrupt is None
                and barge_interrupted == 0
                and engine.current_mouth > 0.0
            ):
                old_max_mouth = max(old_max_mouth, engine.current_mouth)
        old_pipeline.finish_input()
        old_asr_results.extend(old_pipeline.poll_asr())

        _require(vad_counts.get("noise_rejected", 0) == 1, "short_noise_not_rejected")
        _require(speech_start_events == 1, "speech_start_not_once")
        _require(speech_end_events == 1, "speech_end_not_once")
        _require(barge_interrupted == 1, "barge_not_interrupted_once")
        _require(
            sum(1 for o in barge_outcomes if o.action == "interrupted") == 1,
            "barge_outcome_count",
        )
        _require(mouth_after_interrupt == 0.0, "mouth_not_zero_after_barge")
        _require(engine.active_handle is None, "old_playback_still_active")
        _require(sink.pending_bytes() == 0, "old_queue_not_flushed")
        _require(sink.discarded_bytes_total > 0, "old_queue_not_discarded")
        _require(
            controller.binding_triggered is True, "binding_not_consumed"
        )
        first_receipts = [
            r for r in engine.turn_receipts if r.playback_id == first_handle.playback_id
        ]
        _require(len(first_receipts) == 1, "first_receipt_count")
        _require(first_receipts[0].state == "interrupted", "first_turn_not_interrupted")
        _require(
            engine.turn_receipts[-1].state == "interrupted",
            "first_terminal_not_interrupted",
        )
        _require(
            engine.lipsync_timeline[-1].kind == "reset"
            and engine.lipsync_timeline[-1].openness == 0.0,
            "barge_lipsync_reset_missing",
        )
        first_gen_consumed = sink.source_frames_by_playback_id.get(
            first_handle.playback_id, 0
        )
        _require(
            0 < first_gen_consumed < len(old_pcm) // 2,
            "first_gen_consumed_unexpected",
        )
        old_sim_finals = [
            r
            for r in old_asr_results
            if r.terminal and r.state == "completed" and r.is_final
        ]
        _require(
            len(old_sim_finals) == 1
            and old_sim_finals[0].text == "SYNTHETIC_V06_BARGE",
            "scripted_asr_final_missing",
        )

        # New playback with a new input generation; late old events are harmless.
        new_asr_sim = ScriptedAsrTransport(
            [AsrScript(final="SYNTHETIC_V06_RECOVERY_UNUSED")], auto_emit=True
        )
        new_pipeline = VoiceInputPipeline(
            FMT16,
            frame_ms=20,
            vad_config=V06_VAD_CONFIG,
            asr_transport=new_asr_sim,
            asr_config=AsrConfig(final_timeout_ms=None),
            turn_id="v06-bidi-turn",
            input_generation=2,
        )
        second_handle = engine.start_turn(
            "v06-bidi-turn",
            [SegmentSpec(0, "V06_NEW_PLAYBACK", "v06-new")],
        )
        transport.deliver_all()
        second_binding = controller.arm(
            input_generation=2, playback_id=second_handle.playback_id
        )
        late_old_binding = controller.on_vad_event(
            first_binding,
            _v06_barge_speech_start(1),
        )
        _require(
            late_old_binding.action == "ignored"
            and late_old_binding.reason == "stale_binding",
            "late_old_binding_not_ignored",
        )
        _require(engine.active_handle == second_handle, "late_binding_interrupted_new")
        pending_before_late_transport = sink.pending_bytes()
        dropped_before_late = engine.diagnostics().dropped_events
        transport.emit_chunk(first_handle.playback_id, 0, old_pcm[:480])
        transport.emit_end(first_handle.playback_id, 0)
        transport.emit_error(first_handle.playback_id, "late_old_error", "late old")
        _require(
            engine.active_handle == second_handle,
            "late_transport_event_affected_new",
        )
        _require(
            sink.pending_bytes() == pending_before_late_transport,
            "late_transport_pending_changed",
        )
        late_dropped = engine.diagnostics().dropped_events - dropped_before_late
        _require(late_dropped == 3, "late_transport_drop_count")

        new_vad_counts: Dict[str, int] = {}
        new_barge_outcomes: List[BargeInResult] = []
        new_barge_interrupted = 0
        new_max_mouth = 0.0
        second_phase_ticks = len(second_input) // input_tick_bytes
        for tick in range(second_phase_ticks):
            chunk = second_input[
                tick * input_tick_bytes : (tick + 1) * input_tick_bytes
            ]
            events = new_pipeline.feed(chunk)
            for event in events:
                new_vad_counts[event.type] = new_vad_counts.get(event.type, 0) + 1
                outcome = controller.on_vad_event(second_binding, event)
                new_barge_outcomes.append(outcome)
                if outcome.action == "interrupted":
                    new_barge_interrupted += 1
            engine.advance(block_ms)
            if engine.active_handle is not None:
                new_max_mouth = max(new_max_mouth, engine.current_mouth)
        new_pipeline.finish_input()
        new_pipeline.poll_asr()
        _require(new_vad_counts.get("speech_start", 0) == 0, "recovery_false_speech")
        _require(new_barge_interrupted == 0, "recovery_was_interrupted")
        _require(new_max_mouth > 0.0, "recovery_mouth_zero_while_playing")
        _require(engine.active_handle is None, "new_playback_still_active")
        _require(engine.current_mouth == 0.0, "recovery_mouth_not_reset")
        second_receipts = [
            r for r in engine.turn_receipts if r.playback_id == second_handle.playback_id
        ]
        _require(len(second_receipts) == 1, "second_receipt_count")
        _require(second_receipts[0].state == "completed", "second_turn_not_completed")
        _require(
            second_receipts[0].consumed_frames == len(new_pcm) // 2,
            "second_gen_consumed_frames_mismatch",
        )
        _require(
            sink.source_frames_by_playback_id.get(second_handle.playback_id)
            == len(new_pcm) // 2,
            "second_gen_sink_frames_mismatch",
        )
        _require(
            sink.source_frames_by_playback_id.get(first_handle.playback_id)
            == first_gen_consumed,
            "old_generation_source_changed",
        )
        _require(
            engine.lipsync_timeline[-1].kind == "reset"
            and engine.lipsync_timeline[-1].openness == 0.0,
            "recovery_lipsync_reset_missing",
        )
        native = sink.native_metrics()
        expected_total_ticks = first_phase_ticks + second_phase_ticks
        _require(
            sink.rendered_frames_total == expected_total_ticks * output_tick_frames,
            "scene_render_clock_mismatch",
        )
        _require(
            sink.rendered_frames_total
            == sink.source_frames_consumed_total
            + sink.underrun_silence_frames_total
            + sink.paused_silence_frames_total,
            "scene_render_accounting",
        )
        barge_outcome_counts: Dict[str, int] = {}
        barge_ignored_reasons: Dict[str, int] = {}
        for outcome in barge_outcomes:
            barge_outcome_counts[outcome.action] = (
                barge_outcome_counts.get(outcome.action, 0) + 1
            )
            if outcome.action != "interrupted":
                barge_ignored_reasons[outcome.reason] = (
                    barge_ignored_reasons.get(outcome.reason, 0) + 1
                )
        recovery_ignored_reasons: Dict[str, int] = {}
        for outcome in new_barge_outcomes:
            if outcome.action != "interrupted":
                recovery_ignored_reasons[outcome.reason] = (
                    recovery_ignored_reasons.get(outcome.reason, 0) + 1
                )
        metrics: Dict[str, object] = {
            "scene": "native_bidirectional_silent",
            "device_boundary": (
                "AVAudioEngine offline manual rendering only; no device I/O; "
                "no real duplex device; no AEC; scripted ASR not audio inference"
            ),
            "output_sample_rate": 24000,
            "input_sample_rate": 16000,
            "block_ms": block_ms,
            "ticks_total": expected_total_ticks,
            "vad_counts": dict(vad_counts),
            "recovery_vad_counts": dict(new_vad_counts),
            "speech_start_events": speech_start_events,
            "speech_end_events": speech_end_events,
            "barge_interrupted_actions": barge_interrupted,
            "barge_outcome_counts": barge_outcome_counts,
            "barge_ignored_reasons": barge_ignored_reasons,
            "recovery_barge_outcome_counts": {
                action: sum(1 for o in new_barge_outcomes if o.action == action)
                for action in sorted({o.action for o in new_barge_outcomes})
            },
            "recovery_ignored_reasons": recovery_ignored_reasons,
            "barge_interrupt_count": sum(
                1 for r in engine.turn_receipts if r.state == "interrupted"
            ),
            "first_playback_id": first_handle.playback_id,
            "second_playback_id": second_handle.playback_id,
            "first_turn_state": first_receipts[0].state,
            "second_turn_state": second_receipts[0].state,
            "first_receipt_consumed_frames": first_receipts[0].consumed_frames,
            "second_receipt_consumed_frames": second_receipts[0].consumed_frames,
            "old_max_mouth_openness": round(old_max_mouth, 6),
            "mouth_after_interrupt": mouth_after_interrupt,
            "recovery_max_mouth_openness": round(new_max_mouth, 6),
            "final_mouth_openness": engine.current_mouth,
            "late_old_binding_action": late_old_binding.action,
            "late_old_binding_reason": late_old_binding.reason,
            "late_old_transport_dropped": late_dropped,
            "scripted_asr_final_count": len(old_sim_finals),
            "scripted_asr_final_text": old_sim_finals[0].text,
            "native_rendered_frames_total": sink.rendered_frames_total,
            "source_frames_consumed_total": sink.source_frames_consumed_total,
            "source_frames_by_playback_id": dict(sink.source_frames_by_playback_id),
            "underrun_silence_frames_total": sink.underrun_silence_frames_total,
            "paused_silence_frames_total": sink.paused_silence_frames_total,
            "render_clock_ms": sink.now_ms,
            "source_clock_ms": native.get("source_clock_ms"),
            "discarded_bytes_total": sink.discarded_bytes_total,
            "native_non_silent_frames_total": native.get(
                "native_non_silent_frames_total"
            ),
            "native_peak": native.get("native_peak"),
            "native_rms": native.get("native_rms"),
            "native_max_abs_waveform_error_lsb": native.get(
                "native_max_abs_waveform_error_lsb"
            ),
            "native_sample_time_before_last": native.get(
                "native_sample_time_before_last"
            ),
            "native_sample_time_after_last": native.get(
                "native_sample_time_after_last"
            ),
            "native_sample_time_tick_start": native.get(
                "native_sample_time_tick_start"
            ),
            "native_sample_time_tick_end": native.get("native_sample_time_tick_end"),
            "native_sample_time_continuous": native.get(
                "native_sample_time_continuous"
            ),
            "clock_source": native.get("clock_source"),
            "hardware_clock_connected": False,
        }
    finally:
        if new_pipeline is not None:
            new_pipeline.close()
        if old_pipeline is not None:
            old_pipeline.close()
        if controller is not None:
            controller.close()
        if engine is not None:
            engine.close()
        else:
            sink.close()
    cleanup = sink.cleanup_metrics()
    _require(_native_cleanup_ok(cleanup), "native_cleanup_failed")
    metrics["cleanup"] = _safe_cleanup(cleanup)
    metrics["cleanup_ok"] = True
    return metrics


__all__ = [
    "FMT16",
    "FMT24",
    "DEFAULT_BLOCK_MS",
    "DEFAULT_CHUNK_MS",
    "DEFAULT_WAV_MAX_BYTES",
    "V06_VAD_CONFIG",
    "NativeSceneError",
    "WavInputError",
    "decode_pcm16_wav_24k_bytes",
    "load_pcm16_wav_24k_readonly",
    "default_synthetic_output_pcm",
    "run_native_pcm_verification",
    "run_wav_native_file_verification",
    "run_native_pause_resume_verification",
    "run_bidirectional_silent_scene",
]
