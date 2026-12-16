"""V08 offline lip-timeline scenes, objective metrics, SVG and CLI helpers.

Pure standard library + existing V01/V06 engine/native offline renderer.
No network, microphone, speaker, hardware device, or avatar assets are used.
The synthetic stream/stimuli are deterministic; --input-wav only reads an
explicit 24 kHz mono PCM16LE WAV read-only.
"""

from __future__ import annotations

import io
import json
import math
import os
from pathlib import Path
import random
import shutil
import struct
import subprocess
import sys
from typing import Dict, List, Optional, Sequence, Tuple
import wave

from lip_timeline import (
    AvatarLipTimelineAdapter,
    LipSyncProcessor,
    LipTimelineError,
    V08_FIXTURE_SCHEMA,
    V08_METRICS_SCHEMA,
    V08_TIMELINE_SCHEMA,
    frame_playback_ms,
    resample_fixture_frames,
    validate_avatar_lip_fixture,
)
from native_audio import MacOSNativeAudioOutput, NativeAudioUnavailableError
from native_scene import FMT24, _native_cleanup_ok, _safe_cleanup
from simulated_transport import SimulatedTransport
from voice_engine import (
    DeterministicSilentSink,
    LipSyncCue,
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
    pcm_rms_and_openness,
)

SAMPLE_RATE = 24000
BLOCK_MS = 10
TICK_FRAMES = 240
TICK_BYTES = TICK_FRAMES * 2
DEFAULT_SYNTHETIC_FRAMES = 28810  # 1.2004167 s = 120 ticks + 10 non-tick tail frames
_SENTINEL = object()


class LipSceneError(RuntimeError):
    def __init__(self, code: str, message: Optional[str] = None) -> None:
        self.code = code
        super().__init__(message or f"V08 scene failed: {code}")


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise LipSceneError(code)


# ---------------------------------------------------------------------- deterministic signals
def tone_pcm_frames(
    frames: int, *, amplitude: float, freq_hz: float, sample_rate: int = SAMPLE_RATE
) -> bytes:
    if frames < 0:
        raise ValueError("frames must be non-negative")
    values = [
        max(
            -32768,
            min(
                32767,
                int(
                    round(
                        math.sin(2.0 * math.pi * freq_hz * i / sample_rate)
                        * amplitude
                        * 32768.0
                    )
                ),
            ),
        )
        for i in range(frames)
    ]
    return struct.pack("<%dh" % frames, *values) if frames else b""


def noise_pcm_frames(
    frames: int, *, amplitude: float, seed: int, sample_rate: int = SAMPLE_RATE
) -> bytes:
    rng = random.Random(seed)
    values = []
    for _ in range(frames):
        x = (rng.random() * 2.0 - 1.0) * amplitude
        values.append(max(-32768, min(32767, int(round(x * 32768.0)))))
    return struct.pack("<%dh" % frames, *values) if frames else b""


def _joiner(parts: List[Tuple[float, bytes]]) -> bytes:
    out = bytearray()
    total = 0
    for _ms, data in parts:
        out.extend(data)
        total += len(data)
    if len(out) % 2:
        out.append(0)
    return bytes(out)


def default_synthetic_stream_pcm(
    *, total_frames: int = DEFAULT_SYNTHETIC_FRAMES
) -> bytes:
    """Rich deterministic regression stream ending in a non-whole-tick tail.

    120 ms low noise (below floor), 260 ms loud 440 Hz, 140 ms pause,
    180 ms medium 520 Hz, 100 ms pause, 180 ms soft 400 Hz, 200 ms pause,
    then 20 ms + 10 tail frames of 440 Hz (total 28810 frames at 24 kHz).
    """

    if total_frames < 28800:
        raise ValueError("total_frames must be at least 28800")
    sr = SAMPLE_RATE
    out = bytearray()

    def add_tone(ms: float, amp: float, freq: float) -> int:
        frames = int(round(ms * sr / 1000.0))
        data = tone_pcm_frames(frames, amplitude=amp, freq_hz=freq, sample_rate=sr)
        out.extend(data)
        return frames

    def add_silence(ms: float) -> int:
        frames = int(round(ms * sr / 1000.0))
        out.extend(b"\x00\x00" * frames)
        return frames

    audio = bytearray()
    audio.extend(noise_pcm_frames(2880, amplitude=0.004, seed=1, sample_rate=sr))
    audio.extend(tone_pcm_frames(6240, amplitude=0.50, freq_hz=440.0, sample_rate=sr))  # 260 ms
    audio.extend(b"\x00\x00" * 3360)  # 140 ms pause
    audio.extend(tone_pcm_frames(4320, amplitude=0.22, freq_hz=520.0, sample_rate=sr))  # 180 ms
    audio.extend(b"\x00\x00" * 2400)  # 100 ms pause
    audio.extend(tone_pcm_frames(4320, amplitude=0.07, freq_hz=400.0, sample_rate=sr))  # 180 ms
    audio.extend(b"\x00\x00" * 4800)  # 200 ms pause
    # Remaining part of the 28800-frame base is 440 Hz at 0.30 amplitude.
    base_used = len(audio)
    base_remaining = 28800 - base_used // 2
    if base_remaining > 0:
        audio.extend(
            tone_pcm_frames(
                base_remaining, amplitude=0.30, freq_hz=440.0, sample_rate=sr
            )
        )
    while len(audio) // 2 < total_frames:
        audio.extend(
            tone_pcm_frames(
                100, amplitude=0.30, freq_hz=440.0, sample_rate=sr
            )
        )
    return bytes(audio[: total_frames * 2])


def wav_bytes_24k_mono(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(pcm)
    return buf.getvalue()


# ---------------------------------------------------------------------- pure/native engine runners
class PausableDeterministicSilentSink(DeterministicSilentSink):
    """Pure-Python deterministic sink with a pause clock like V06 native sink."""

    def __init__(self, pcm_format: Optional[PcmFormat] = None) -> None:
        super().__init__(pcm_format)
        self._paused = False
        self.paused_silence_frames_total = 0
        self.rendered_frames_total = 0
        self.source_frames_consumed_total = 0
        self.underrun_silence_frames_total = 0
        self.source_frames_by_playback_id: Dict[int, int] = {}

    @property
    def paused(self) -> bool:
        return self._paused

    def pause(self) -> None:
        self._paused = True

    def resume(self) -> None:
        self._paused = False

    def advance(self, ms: int):
        if self._closed:
            raise RuntimeError("audio output is closed")
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        tick_frames = self._format.frames_for_ms(ms)
        self.rendered_frames_total += tick_frames
        if self._paused:
            self._now_ms += ms
            self.paused_silence_frames_total += tick_frames
            return []
        blocks = super().advance(ms)
        consumed = 0
        for block in blocks:
            consumed += block.frames
            self.source_frames_consumed_total += block.frames
            self.source_frames_by_playback_id[block.playback_id] = (
                self.source_frames_by_playback_id.get(block.playback_id, 0)
                + block.frames
            )
        self.underrun_silence_frames_total += max(0, tick_frames - consumed)
        return blocks


def _processor_for_engine(
    *,
    enabled: bool = True,
    voice_enabled: bool = True,
    lip_capable: bool = True,
    scope_id: str,
    character_id: Optional[str],
    sample_rate: int = SAMPLE_RATE,
) -> LipSyncProcessor:
    return LipSyncProcessor(
        enabled=enabled,
        voice_enabled=voice_enabled,
        lip_capable=lip_capable,
        scope_id=scope_id,
        character_id=character_id,
        sample_rate=sample_rate,
    )


def _stream_result(
    *,
    mode: str,
    pcm: bytes,
    engine: PlaybackEngine,
    sink,
    transport: SimulatedTransport,
    processor: LipSyncProcessor,
    handle,
    ticks_run: int,
    receipt,
    native_metrics: Optional[Dict[str, object]] = None,
    cleanup: Optional[Dict[str, object]] = None,
) -> Dict[str, object]:
    audio_cues = [c for c in engine.lipsync_timeline if c.kind == "audio"]
    underrun_cues = [c for c in engine.lipsync_timeline if c.kind == "underrun"]
    reset_cues = [c for c in engine.lipsync_timeline if c.kind == "reset"]
    timeline = processor.export_timeline()
    fixture30 = processor.export_fixture(fps=30)
    fixture60 = processor.export_fixture(fps=60)
    result: Dict[str, object] = {
        "mode": mode,
        "sample_rate": processor.sample_rate,
        "input_frames": len(pcm) // 2,
        "input_bytes": len(pcm),
        "input_duration_ms": round((len(pcm) // 2) * 1000.0 / processor.sample_rate, 6),
        "ticks_run": ticks_run,
        "engine_now_ms": engine.now_ms,
        "sink_now_ms": sink.now_ms,
        "turn_state": receipt.state,
        "turn_receipt": {
            "playback_id": receipt.playback_id,
            "turn_id": receipt.turn_id,
            "state": receipt.state,
            "terminal": receipt.terminal,
            "received_bytes": receipt.received_bytes,
            "consumed_bytes": receipt.consumed_bytes,
            "consumed_frames": receipt.consumed_frames,
            "position_ms": round(receipt.position_ms, 6),
            "reason": receipt.reason,
        },
        "audio_cue_count": len(audio_cues),
        "underrun_cue_count": len(underrun_cues),
        "reset_cue_count": len(reset_cues),
        "raw_max_openness": round(max((c.openness for c in audio_cues), default=0.0), 6),
        "raw_final_openness": engine.current_mouth,
        "timeline": timeline,
        "fixture_30fps": fixture30,
        "fixture_60fps": fixture60,
        "processor_diagnostics": processor.diagnostics(),
        "sink": {
            "source_frames_consumed_total": sink.source_frames_consumed_total,
            "rendered_frames_total": sink.rendered_frames_total,
            "underrun_silence_frames_total": sink.underrun_silence_frames_total,
            "paused_silence_frames_total": sink.paused_silence_frames_total,
            "discarded_bytes_total": sink.discarded_bytes_total,
            "pending_bytes": sink.pending_bytes(),
        },
        "cleanup_ok": True if cleanup is None else _native_cleanup_ok(cleanup),
        "cleanup": None if cleanup is None else _safe_cleanup(cleanup),
        "native": native_metrics,
    }
    return result


def run_python_lipsync_stream(
    pcm: bytes,
    *,
    turn_id: str = "v08-turn",
    scope_id: str = "v08-scope",
    character_id: str = "synthetic-character",
    block_ms: int = BLOCK_MS,
    chunk_ms: int = 20,
    pause_at_tick: Optional[int] = None,
    pause_duration_ticks: int = 0,
    processor: Optional[LipSyncProcessor] = None,
    enabled: bool = True,
    voice_enabled: bool = True,
    lip_capable: bool = True,
    transport: Optional[SimulatedTransport] = None,
    max_ticks: Optional[int] = None,
) -> Dict[str, object]:
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise TypeError("pcm must be bytes-like")
    data = bytes(pcm)
    if len(data) == 0 or len(data) % 2 != 0:
        raise ValueError("pcm must be non-empty PCM16LE")
    fmt = PcmFormat(sample_rate=SAMPLE_RATE)
    sink = PausableDeterministicSilentSink(fmt)
    proc = processor or _processor_for_engine(
        enabled=enabled,
        voice_enabled=voice_enabled,
        lip_capable=lip_capable,
        scope_id=scope_id,
        character_id=character_id,
        sample_rate=SAMPLE_RATE,
    )
    tr = transport or SimulatedTransport(
        chunk_ms=chunk_ms,
        audio_factory=lambda segment, out_fmt: data,
        plan_on_start=True,
    )
    engine = PlaybackEngine(
        tr,
        sink,
        block_ms=block_ms,
        lip_sync_processor=proc,
        input_idle_timeout_ms=None,
        first_audio_timeout_ms=None,
        stall_timeout_ms=None,
    )
    try:
        handle = engine.start_turn(
            turn_id,
            [SegmentSpec(0, "V08_SYNTHETIC_TEXT_DOES_NOT_DRIVE_LIP", "v08-seg")],
        )
        tr.deliver_all()
        tick_frames = fmt.frames_for_ms(block_ms)
        limit = max_ticks or ((len(data) // 2 + tick_frames - 1) // tick_frames + 20)
        if max_ticks is None and pause_at_tick is not None:
            limit += max(0, pause_duration_ticks)
        ticks = 0
        while engine.active_handle is not None and ticks < limit:
            if (
                pause_at_tick is not None
                and pause_duration_ticks > 0
                and pause_at_tick <= ticks < pause_at_tick + pause_duration_ticks
            ):
                if not sink.paused:
                    sink.pause()
            elif sink.paused:
                sink.resume()
            engine.advance(block_ms)
            ticks += 1
        _require(engine.active_handle is None, "turn_not_complete")
        receipts = [r for r in engine.turn_receipts if r.playback_id == handle.playback_id]
        _require(len(receipts) == 1, "turn_receipt_not_unique")
        receipt = receipts[0]
        result = _stream_result(
            mode="pure_python_deterministic_sink",
            pcm=data,
            engine=engine,
            sink=sink,
            transport=tr,
            processor=proc,
            handle=handle,
            ticks_run=ticks,
            receipt=receipt,
        )
    finally:
        engine.close()
        proc.close()
    result["processor_diagnostics"]["closed"] = proc.closed
    result["processor_diagnostics"]["current_openness_after_close"] = proc.current_openness
    result["processor_diagnostics"]["active_after_close"] = proc.active
    return result


def run_native_lipsync_stream(
    pcm: bytes,
    *,
    helper_path: Optional[str | os.PathLike[str]] = None,
    turn_id: str = "v08-native-turn",
    scope_id: str = "v08-native-scope",
    character_id: str = "synthetic-character",
    block_ms: int = BLOCK_MS,
    chunk_ms: int = 20,
    pause_at_tick: Optional[int] = None,
    pause_duration_ticks: int = 0,
    max_ticks: Optional[int] = None,
) -> Dict[str, object]:
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise TypeError("pcm must be bytes-like")
    data = bytes(pcm)
    if len(data) == 0 or len(data) % 2 != 0:
        raise ValueError("pcm must be non-empty PCM16LE")
    fmt = PcmFormat(sample_rate=SAMPLE_RATE)
    sink = MacOSNativeAudioOutput(fmt, helper_path=helper_path)
    proc = _processor_for_engine(
        scope_id=scope_id,
        character_id=character_id,
        sample_rate=SAMPLE_RATE,
    )
    engine: Optional[PlaybackEngine] = None
    ticks = 0
    receipt = None
    try:
        tr = SimulatedTransport(
            chunk_ms=chunk_ms,
            audio_factory=lambda segment, out_fmt: data,
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            tr,
            sink,
            block_ms=block_ms,
            lip_sync_processor=proc,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        handle = engine.start_turn(
            turn_id,
            [SegmentSpec(0, "V08_NATIVE_SYNTHETIC_TEXT", "v08-native-seg")],
        )
        tr.deliver_all()
        tick_frames = fmt.frames_for_ms(block_ms)
        limit = max_ticks or ((len(data) // 2 + tick_frames - 1) // tick_frames + 40)
        if max_ticks is None and pause_at_tick is not None:
            limit += max(0, pause_duration_ticks)
        while engine.active_handle is not None and ticks < limit:
            if (
                pause_at_tick is not None
                and pause_duration_ticks > 0
                and pause_at_tick <= ticks < pause_at_tick + pause_duration_ticks
            ):
                if not sink.paused:
                    sink.pause()
            elif sink.paused:
                sink.resume()
            engine.advance(block_ms)
            ticks += 1
        _require(engine.active_handle is None, "native_turn_not_complete")
        receipts = [
            r for r in engine.turn_receipts if r.playback_id == handle.playback_id
        ]
        _require(len(receipts) == 1, "native_turn_receipt_not_unique")
        receipt = receipts[0]
        _require(receipt.state == "completed", "native_turn_not_completed")
        _require(receipt.consumed_frames == len(data) // 2, "native_receipt_frames_mismatch")
        _require(receipt.consumed_bytes == len(data), "native_receipt_bytes_mismatch")
        _require(receipt.received_bytes == len(data), "native_receipt_received_mismatch")
        _require(sink.source_frames_consumed_total == len(data) // 2, "native_sink_frames_mismatch")
        _require(sink.pending_bytes() == 0, "native_sink_not_drained")
        _require(engine.now_ms == sink.now_ms, "native_clock_mismatch")
        _require(proc.current_openness == 0.0, "native_mouth_not_reset")
        _require(bool(engine.lipsync_timeline), "native_lipsync_empty")
        _require(engine.lipsync_timeline[-1].kind == "reset", "native_last_cue_not_reset")
        _require(engine.lipsync_timeline[-1].openness == 0.0, "native_reset_nonzero")
        native = sink.native_metrics()
        _require(
            native.get("engine") == "AVAudioEngine"
            and native.get("manual_rendering_mode") == "offline",
            "native_metadata_mismatch",
        )
        _require(native.get("hardware_clock_connected") is False, "native_clock_not_offline")
        _require(native.get("native_sample_time_continuous") is True, "native_sample_time_discontinuous")
        _require(
            sink.rendered_frames_total
            == sink.source_frames_consumed_total
            + sink.underrun_silence_frames_total
            + sink.paused_silence_frames_total,
            "native_render_accounting_mismatch",
        )
        result = _stream_result(
            mode="native_v06_offline_manual_rendering",
            pcm=data,
            engine=engine,
            sink=sink,
            transport=tr,
            processor=proc,
            handle=handle,
            ticks_run=ticks,
            receipt=receipt,
            native_metrics={
                "engine": native.get("engine"),
                "manual_rendering_mode": native.get("manual_rendering_mode"),
                "device_io": native.get("device_io"),
                "hardware_clock_connected": native.get("hardware_clock_connected"),
                "clock_source": native.get("clock_source"),
                "native_render_calls": native.get("native_render_calls"),
                "native_rendered_frames_total": sink.rendered_frames_total,
                "native_source_frames_consumed_total": sink.source_frames_consumed_total,
                "native_underrun_silence_frames_total": sink.underrun_silence_frames_total,
                "native_paused_silence_frames_total": sink.paused_silence_frames_total,
                "native_sample_time_before_last": native.get("native_sample_time_before_last"),
                "native_sample_time_after_last": native.get("native_sample_time_after_last"),
                "native_sample_time_continuous": native.get("native_sample_time_continuous"),
                "native_max_abs_waveform_error_lsb": native.get("native_max_abs_waveform_error_lsb"),
                "native_non_silent_frames_total": native.get("native_non_silent_frames_total"),
                "native_peak": native.get("native_peak"),
                "native_rms": native.get("native_rms"),
                "render_clock_ms": sink.now_ms,
            },
        )
    finally:
        if engine is not None:
            engine.close()
        else:
            sink.close()
        proc.close()
    cleanup = sink.cleanup_metrics()
    _require(_native_cleanup_ok(cleanup), "native_cleanup_failed")
    result["processor_diagnostics"]["closed"] = proc.closed
    result["processor_diagnostics"]["current_openness_after_close"] = proc.current_openness
    result["processor_diagnostics"]["active_after_close"] = proc.active
    result["cleanup"] = _safe_cleanup(cleanup)
    result["cleanup_ok"] = True
    result["native"]["cleanup_ok"] = True
    return result


# ---------------------------------------------------------------------- metrics/timeline helpers
def sample_timeline_dict(timeline: Dict[str, object], playback_ms: float) -> float:
    pts = timeline.get("points") or []
    if not isinstance(pts, list) or not pts:
        return 0.0
    if not isinstance(playback_ms, (int, float)) or isinstance(playback_ms, bool):
        raise LipTimelineError("invalid_query_ms")
    ms = float(playback_ms)
    if not math.isfinite(ms):
        raise LipTimelineError("invalid_query_ms")
    if ms < 0.0:
        return 0.0
    origin = timeline.get("playback_origin_ms")
    if isinstance(origin, (int, float)) and not isinstance(origin, bool):
        if ms < float(origin) - 1e-9:
            return 0.0
    window = timeline.get("window")
    if isinstance(window, dict) and window.get("complete") is False:
        retained = window.get("retained_from_ms")
        if isinstance(retained, (int, float)) and ms < float(retained) - 1e-9:
            return 0.0
    for bp in timeline.get("breakpoints") or []:
        if isinstance(bp, dict) and ms >= float(bp["ms"]) - 1e-9:
            return 0.0
    if ms <= float(pts[0]["ms"]):
        return float(pts[0]["value"])
    if ms >= float(pts[-1]["ms"]):
        return float(pts[-1]["value"])
    lo, hi = 0, len(pts) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if float(pts[mid]["ms"]) <= ms:
            lo = mid
        else:
            hi = mid
    t0 = float(pts[lo]["ms"])
    t1 = float(pts[hi]["ms"])
    v0 = float(pts[lo]["value"])
    v1 = float(pts[hi]["value"])
    if t1 <= t0:
        return min(1.0, max(0.0, v1))
    frac = (ms - t0) / (t1 - t0)
    return min(1.0, max(0.0, v0 + (v1 - v0) * frac))


def sample_raw_timeline_dict(timeline: Dict[str, object], playback_ms: float) -> float:
    pts = timeline.get("raw_rms_points") or []
    if not isinstance(pts, list) or not pts:
        return 0.0
    if not isinstance(playback_ms, (int, float)) or isinstance(playback_ms, bool):
        raise LipTimelineError("invalid_query_ms")
    ms = float(playback_ms)
    if not math.isfinite(ms):
        raise LipTimelineError("invalid_query_ms")
    if ms < 0.0:
        return 0.0
    origin = timeline.get("playback_origin_ms")
    if isinstance(origin, (int, float)) and not isinstance(origin, bool):
        if ms < float(origin) - 1e-9:
            return 0.0
    window = timeline.get("window")
    if isinstance(window, dict) and window.get("complete") is False:
        retained = window.get("raw_retained_from_ms", window.get("retained_from_ms"))
        if isinstance(retained, (int, float)) and ms < float(retained) - 1e-9:
            return 0.0
    if ms <= float(pts[0]["ms"]):
        return float(pts[0]["raw_rms"])
    if ms >= float(pts[-1]["ms"]):
        return float(pts[-1]["raw_rms"])
    lo, hi = 0, len(pts) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if float(pts[mid]["ms"]) <= ms:
            lo = mid
        else:
            hi = mid
    t0 = float(pts[lo]["ms"])
    t1 = float(pts[hi]["ms"])
    v0 = float(pts[lo]["raw_rms"])
    v1 = float(pts[hi]["raw_rms"])
    if t1 <= t0:
        return min(1.0, max(0.0, v1))
    return min(1.0, max(0.0, v0 + (v1 - v0) * (ms - t0) / (t1 - t0)))


def _first_rising(
    sampler, start_ms: float, end_ms: float, threshold: float, *, step: float = 0.25
) -> Optional[float]:
    t = start_ms
    while t <= end_ms + 1e-9:
        if sampler(t) >= threshold - 1e-12:
            return t - start_ms
        t += step
    return None


def _first_falling(
    sampler, start_ms: float, end_ms: float, threshold: float, *, step: float = 0.25
) -> Optional[float]:
    t = start_ms
    while t <= end_ms + 1e-9:
        if sampler(t) <= threshold + 1e-12:
            return t - start_ms
        t += step
    return None


def _fixture_metrics(fixture: Dict[str, object]) -> Dict[str, object]:
    validate_avatar_lip_fixture(fixture)
    fps = int(fixture["fps"])
    timeline = fixture["timeline"]
    assert isinstance(timeline, list)
    duration = float(fixture.get("duration_ms", 0.0))
    grid_count = int(math.floor(duration * fps / 1000.0 + 1e-9)) + 1
    sampled_frames = resample_fixture_frames(fixture, fps=fps)
    max_clock_error = 0.0
    for rec in sampled_frames:
        expected = frame_playback_ms(int(rec["frame_index"]), fps)
        max_clock_error = max(max_clock_error, abs(float(rec["ms"]) - expected))
    last = timeline[-1]
    breaks = fixture.get("breakpoints") or []
    return {
        "fps": fps,
        "point_count": len(timeline),
        "grid_sample_count": grid_count,
        "duration_ms": round(duration, 6),
        "first_ms": round(float(timeline[0]["ms"]), 6),
        "last_ms": round(float(last["ms"]), 6),
        "last_minus_duration_ms": round(float(last["ms"]) - duration, 6),
        "last_grid_ms": round(sampled_frames[-1]["ms"], 6)
        if sampled_frames
        else 0.0,
        "last_grid_minus_duration_ms": round(
            (float(sampled_frames[-1]["ms"]) - duration) if sampled_frames else -duration,
            6,
        ),
        "frame_clock_max_rounding_error_ms": round(max_clock_error, 9),
        "endpoint_equals_duration_ms": abs(float(last["ms"]) - duration) <= 1e-6,
        "first_value": float(timeline[0]["value"]),
        "last_value": float(last["value"]),
        "max_value": round(max(float(p["value"]) for p in timeline), 6),
        "breakpoint_count": len(breaks) if isinstance(breaks, list) else 0,
        "breakpoints_at_zero": bool(
            isinstance(breaks, list)
            and all(
                any(
                    abs(float(p["ms"]) - float(bp["ms"])) <= 1e-6
                    and float(p["value"]) == 0.0
                    for p in timeline
                )
                for bp in breaks
            )
        ),
        "dense_100hz_points": len(timeline) > grid_count + max(1, len(breaks)) + 2,
        "timeline_grid_error_bound_ms": (
            fixture.get("error_bounds", {}) or {}
        ).get("timeline_grid_error_bound_ms"),
        "render_sampling_interval_ms": (
            fixture.get("error_bounds", {}) or {}
        ).get("render_sampling_interval_ms", fixture.get("render_sampling_interval_ms")),
        "render_time_error_bound_ms": (
            fixture.get("error_bounds", {}) or {}
        ).get("render_time_error_bound_ms"),
    }


def compute_stream_metrics(result: Dict[str, object]) -> Dict[str, object]:
    timeline = result["timeline"]
    assert isinstance(timeline, dict)
    points = timeline["points"]
    assert isinstance(points, list)
    raw_points = timeline["raw_rms_points"]
    assert isinstance(raw_points, list)
    duration = float(timeline["duration_ms"])
    values = [float(p["value"]) for p in points]
    fixture30 = result["fixture_30fps"]
    fixture60 = result["fixture_60fps"]
    assert isinstance(fixture30, dict) and isinstance(fixture60, dict)
    return {
        "timeline_points": len(points),
        "duration_ms": round(duration, 6),
        "max_openness": round(max(values, default=0.0), 6),
        "mean_openness": round(sum(values) / len(values), 6) if values else 0.0,
        "nonzero_point_count": sum(1 for v in values if v > 0.001),
        "final_openness": round(sample_timeline_dict(timeline, duration), 6),
        "raw_max_rms": round(
            max((float(p["raw_rms"]) for p in raw_points), default=0.0), 6
        ),
        "raw_mean_rms": round(
            sum(float(p["raw_rms"]) for p in raw_points) / len(raw_points), 6
        )
        if raw_points
        else 0.0,
        "breakpoint_count": len(timeline.get("breakpoints") or []),
        "timeline_truncated_count": timeline.get("timeline_truncated_count"),
        "fixture_30fps": _fixture_metrics(fixture30),
        "fixture_60fps": _fixture_metrics(fixture60),
        "processor": {
            "active_after_close": result.get("processor_diagnostics", {}).get("active_after_close"),
            "current_openness_after_close": result.get("processor_diagnostics", {}).get(
                "current_openness_after_close"
            ),
            "window_frames_live": result.get("processor_diagnostics", {}).get(
                "window_frames_live"
            ),
            "timeline_points": result.get("processor_diagnostics", {}).get("timeline_points"),
            "rejected_cue_count": result.get("processor_diagnostics", {}).get(
                "rejected_cue_count"
            ),
            "closed": result.get("processor_diagnostics", {}).get("closed"),
        },
    }


# ---------------------------------------------------------------------- regression suite
def _run_processor_pcm(
    proc: LipSyncProcessor,
    pcm: bytes,
    *,
    tick_frames: int = TICK_FRAMES,
    tick_ms: float = 10.0,
    start_ms: int = 0,
    playback_id: int = 1,
    turn_id: str = "v08-regression",
    reset_reason: str = "completed",
) -> int:
    proc.begin_playback(playback_id, turn_id, origin_ms=start_ms)
    clock = float(start_ms)
    seq = 0
    for offset in range(0, len(pcm), tick_frames * 2):
        chunk = pcm[offset : offset + tick_frames * 2]
        frames = len(chunk) // 2
        rms, op = pcm_rms_and_openness(chunk)
        cue = LipSyncCue(
            playback_id,
            turn_id,
            seq,
            "audio",
            int(round(clock)),
            int(round(clock + tick_ms)),
            op,
            rms,
            None,
        )
        proc.observe_cue(cue, pcm=chunk, frames=frames, sample_rate=SAMPLE_RATE)
        clock += tick_ms
        seq += 1
    proc.observe_cue(
        LipSyncCue(
            playback_id,
            turn_id,
            None,
            "reset",
            int(round(clock)),
            int(round(clock)),
            0.0,
            0.0,
            reset_reason,
        )
    )
    return int(round(clock))


def _case_onset_release() -> Dict[str, object]:
    proc = _processor_for_engine(scope_id="reg-onset", character_id="synthetic")
    silence_pre = tone_pcm_frames(2400, amplitude=0.0, freq_hz=440.0)
    tone = tone_pcm_frames(7200, amplitude=0.50, freq_hz=440.0)
    tail = tone_pcm_frames(9600, amplitude=0.0, freq_hz=440.0)
    pcm = silence_pre + tone + tail
    _run_processor_pcm(proc, pcm)
    pts = proc.timeline_points
    steady_samples = [
        proc.sample_at(t) for t in range(200, 391, 10)
    ]
    steady = sum(steady_samples) / len(steady_samples)
    onset_10 = _first_rising(proc.sample_at, 100.0, 160.0, steady * 0.10)
    onset_90 = _first_rising(proc.sample_at, 100.0, 200.0, steady * 0.90)
    release_50 = _first_falling(proc.sample_at, 400.0, 520.0, steady * 0.50)
    release_10 = _first_falling(proc.sample_at, 400.0, 620.0, steady * 0.10)
    closure = _first_falling(proc.sample_at, 400.0, 750.0, 1e-6)
    jitter_deltas = [
        abs(proc.sample_at(t + 10.0) - proc.sample_at(t))
        for t in range(200, 381, 10)
    ]
    jitter_vals = [proc.sample_at(t) for t in range(200, 391, 10)]
    jitter_mean = sum(jitter_vals) / len(jitter_vals)
    jitter_std = math.sqrt(
        sum((v - jitter_mean) ** 2 for v in jitter_vals) / len(jitter_vals)
    )
    sustained_max = max(proc.sample_at(t) for t in range(650, 801, 5))
    retained_20ms = proc.sample_at(420.0)
    return {
        "steady_openness": round(steady, 6),
        "raw_tone_rms": round(0.50 / math.sqrt(2.0), 6),
        "attack_10_ms": round(onset_10, 3) if onset_10 is not None else None,
        "attack_90_ms": round(onset_90, 3) if onset_90 is not None else None,
        "release_to_50_ms": round(release_50, 3) if release_50 is not None else None,
        "release_to_10_ms": round(release_10, 3) if release_10 is not None else None,
        "closure_ms": round(closure, 3) if closure is not None else None,
        "retained_at_release_plus_20ms": round(retained_20ms, 6),
        "steady_jitter_10ms_max_delta": round(max(jitter_deltas), 6),
        "steady_jitter_std": round(jitter_std, 6),
        "sustained_silence_max": round(sustained_max, 6),
        "sustained_silence_false_open": int(
            sum(1 for t in range(650, 801, 5) if proc.sample_at(t) > 0.001)
        ),
        "final_openness": round(proc.current_openness, 6),
        "timeline_points": len(pts),
    }


def _case_noise_and_underrun() -> Dict[str, object]:
    proc = _processor_for_engine(scope_id="reg-noise", character_id="synthetic")
    pcm = noise_pcm_frames(12000, amplitude=0.004, seed=1) + (
        b"\x00\x00" * 7200
    )
    _run_processor_pcm(proc, pcm)
    noise_max = max(proc.sample_at(t) for t in range(0, 801, 2))
    noise_false = int(sum(1 for t in range(0, 801, 2) if proc.sample_at(t) > 0.001))
    # Direct underrun silence interval, bounded closure.
    p2 = _processor_for_engine(scope_id="reg-underrun", character_id="synthetic")
    p2.begin_playback(1, "underrun", origin_ms=0)
    for k in range(40):
        p2.observe_cue(
            LipSyncCue(1, "underrun", None, "underrun", k * 10, k * 10 + 10, 0.0, 0.0, None)
        )
    underrun_max = max(p2.sample_at(t) for t in range(0, 401, 5))
    underrun_final = p2.current_openness
    p2.observe_cue(LipSyncCue(1, "underrun", None, "reset", 400, 400, 0.0, 0.0, "completed"))
    return {
        "noise_max_openness": round(noise_max, 6),
        "noise_false_open_samples": noise_false,
        "underrun_max_openness": round(underrun_max, 6),
        "underrun_final_openness": round(underrun_final, 6),
        "underrun_reset_zero": round(p2.current_openness, 6),
    }


def _case_dynamics() -> Dict[str, object]:
    proc = _processor_for_engine(scope_id="reg-dynamics", character_id="synthetic")

    def sil(ms: int) -> bytes:
        return b"\x00\x00" * int(round(ms * SAMPLE_RATE / 1000.0))

    def tone(ms: int, amp: float, freq: float) -> bytes:
        return tone_pcm_frames(
            int(round(ms * SAMPLE_RATE / 1000.0)),
            amplitude=amp,
            freq_hz=freq,
        )

    pcm = (
        tone(250, 0.50, 440.0)
        + sil(150)
        + tone(250, 0.22, 520.0)
        + sil(150)
        + tone(250, 0.07, 400.0)
        + sil(350)
    )
    _run_processor_pcm(proc, pcm)

    def mean_window(a: float, b: float) -> float:
        vals = [proc.sample_at(t) for t in range(int(a), int(b) + 1, 5)]
        return sum(vals) / len(vals)

    loud = mean_window(150, 240)
    medium = mean_window(550, 640)
    soft = mean_window(950, 1040)
    final_silence_max = max(proc.sample_at(t) for t in range(1300, 1401, 5))
    return {
        "loud_mean": round(loud, 6),
        "medium_mean": round(medium, 6),
        "soft_mean": round(soft, 6),
        "loud_over_medium": round(loud / medium, 6) if medium > 0 else None,
        "medium_over_soft": round(medium / soft, 6) if soft > 0 else None,
        "final_silence_max": round(final_silence_max, 6),
        "all_zero": bool(loud <= 0 and medium <= 0 and soft <= 0),
    }


def _timeline_points_equal(
    a: Dict[str, object], b: Dict[str, object], *, tolerance: float = 1e-6
) -> Tuple[bool, float]:
    d = max(
        abs(float(a["duration_ms"]) - float(b["duration_ms"])),
        max(
            (
                abs(sample_timeline_dict(a, t) - sample_timeline_dict(b, t))
                for t in (0, 2, 5, 8, 10, 10.5, 12, 15, 18, 20)
            ),
            default=0.0,
        ),
    )
    return d <= tolerance, d


def _case_engine_chunking() -> Dict[str, object]:
    pcm = tone_pcm_frames(250, amplitude=0.50, freq_hz=440.0)
    r10a = run_python_lipsync_stream(pcm, block_ms=10, chunk_ms=20, turn_id="chunk-10")
    r10b = run_python_lipsync_stream(pcm, block_ms=10, chunk_ms=1, turn_id="chunk-1")
    r20 = run_python_lipsync_stream(pcm, block_ms=20, chunk_ms=20, turn_id="chunk-20")
    eq_chunk, diff_chunk = _timeline_points_equal(
        r10a["timeline"], r10b["timeline"], tolerance=1e-6
    )
    eq_block, diff_block = _timeline_points_equal(
        r10a["timeline"], r20["timeline"], tolerance=1e-6
    )
    return {
        "frames": 250,
        "source_duration_ms": round(250 * 1000.0 / SAMPLE_RATE, 6),
        "block10_engine_ms": r10a["engine_now_ms"],
        "block20_engine_ms": r20["engine_now_ms"],
        "block10_consumed_frames": r10a["turn_receipt"]["consumed_frames"],
        "block20_consumed_frames": r20["turn_receipt"]["consumed_frames"],
        "chunk_size_diff_max": round(diff_chunk, 9),
        "block_size_diff_max": round(diff_block, 9),
        "chunk_invariant": eq_chunk,
        "block_invariant": eq_block,
        "block10_final_openness": r10a["timeline"]["duration_ms"] is not None
        and round(sample_timeline_dict(r10a["timeline"], r10a["timeline"]["duration_ms"]), 6),
        "block20_final_openness": round(
            sample_timeline_dict(r20["timeline"], r20["timeline"]["duration_ms"]), 6
        ),
        "block10_nonzero": round(
            max(float(p["value"]) for p in r10a["timeline"]["points"]), 6
        )
        > 0.1,
    }


def _case_pause_and_underrun_engine() -> Dict[str, object]:
    tone = tone_pcm_frames(7200, amplitude=0.50, freq_hz=440.0)  # 300 ms
    paused = run_python_lipsync_stream(
        tone,
        turn_id="pause-regression",
        pause_at_tick=5,
        pause_duration_ticks=25,
    )
    tl = paused["timeline"]
    # Pause starts at 50 ms and lasts 250 ms; mouth must be zero by its end.
    pause_max_last_40 = max(sample_timeline_dict(tl, t) for t in range(260, 301, 2))
    pause_end = sample_timeline_dict(tl, 300.0)
    # Resume at 300 ms; source still has 250 ms, mouth reopens.
    after_resume = max(sample_timeline_dict(tl, t) for t in range(320, 360, 2))
    pause_final = round(
        sample_timeline_dict(tl, float(tl["duration_ms"])), 6
    )
    # Delayed transport: initial underrun, then two audio chunks separated by gap.
    fmt = PcmFormat(sample_rate=SAMPLE_RATE)
    sink = PausableDeterministicSilentSink(fmt)
    proc = _processor_for_engine(scope_id="reg-underrun-engine", character_id="synthetic")
    tr = SimulatedTransport(
        chunk_ms=20,
        audio_factory=lambda segment, out_fmt: b"",
        plan_on_start=False,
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
        "underrun-engine", [SegmentSpec(0, "V08_UNDERRUN_TEXT", "u-seg")]
    )
    for _ in range(3):
        engine.advance(10)
    initial_zero = proc.current_openness
    first = tone_pcm_frames(2400, amplitude=0.45, freq_hz=420.0)  # 100 ms
    tr.emit_chunk(handle.playback_id, 0, first)
    for _ in range(12):
        engine.advance(10)
    first_max = max((v for _, v in proc.timeline_points), default=0.0)
    for _ in range(25):
        engine.advance(10)
    gap_end_zero = proc.current_openness
    second = tone_pcm_frames(2400, amplitude=0.45, freq_hz=420.0)  # 100 ms
    tr.emit_chunk(handle.playback_id, 0, second)
    tr.emit_end(handle.playback_id, 0)
    for _ in range(15):
        if engine.active_handle is None:
            break
        engine.advance(10)
    gap_receipts = [
        r for r in engine.turn_receipts if r.playback_id == handle.playback_id
    ]
    gap_receipt = gap_receipts[0] if gap_receipts else None
    gap_ok = bool(
        gap_receipt is not None
        and gap_receipt.state == "completed"
        and gap_receipt.consumed_frames == 4800
    )
    result = {
        "pause_consumed_frames": paused["turn_receipt"]["consumed_frames"],
        "pause_engine_now_ms": paused["engine_now_ms"],
        "pause_underrun_cues": paused["underrun_cue_count"],
        "pause_max_last_40ms": round(pause_max_last_40, 6),
        "pause_end_openness": round(pause_end, 6),
        "resume_max_openness": round(after_resume, 6),
        "pause_final_openness": pause_final,
        "underrun_initial_zero": round(initial_zero, 6),
        "underrun_first_max": round(first_max, 6),
        "underrun_gap_end_zero": round(gap_end_zero, 6),
        "underrun_completed": gap_ok,
        "underrun_consumed_frames": gap_receipt.consumed_frames if gap_receipt else None,
    }
    engine.close()
    return result


def _case_lifecycle_and_text_only() -> Dict[str, object]:
    # Default-disabled and capability/voice gating.
    def base_cue(
        pid: int = 1, turn: str = "turn-reuse"
    ) -> Tuple[LipSyncCue, bytes]:
        pcm = tone_pcm_frames(2400, amplitude=0.5, freq_hz=440.0)
        rms, op = pcm_rms_and_openness(pcm)
        return LipSyncCue(pid, turn, 0, "audio", 0, 100, op, rms, None), pcm

    disabled = LipSyncProcessor()
    cue, pcm = base_cue()
    r_disabled = disabled.observe_cue(cue, pcm=pcm, frames=2400, sample_rate=SAMPLE_RATE)
    disabled_zero = disabled.current_openness == 0.0 and not r_disabled.accepted
    p_no_voice = _processor_for_engine(voice_enabled=False, scope_id="gate", character_id="c")
    r_voice = p_no_voice.observe_cue(cue, pcm=pcm, frames=2400, sample_rate=SAMPLE_RATE)
    voice_zero = p_no_voice.current_openness == 0.0 and not r_voice.accepted
    p_no_lip = _processor_for_engine(lip_capable=False, scope_id="gate", character_id="c")
    r_lip = p_no_lip.observe_cue(cue, pcm=pcm, frames=2400, sample_rate=SAMPLE_RATE)
    lip_zero = p_no_lip.current_openness == 0.0 and not r_lip.accepted

    # Character switch/unsupported mid-playback releases immediately.
    proc = _processor_for_engine(scope_id="life", character_id="char-a")
    proc.begin_playback(1, "turn-reuse", origin_ms=0)
    proc.observe_cue(cue, pcm=pcm, frames=2400, sample_rate=SAMPLE_RATE)
    before_switch = proc.current_openness
    proc.set_character("char-b", lip_capable=False)
    after_switch = proc.current_openness
    switch_active = proc.active
    old_retired = proc.observe_cue(cue, pcm=pcm, frames=2400, sample_rate=SAMPLE_RATE)
    proc.set_character("char-a", lip_capable=True)
    old_after_capable = proc.observe_cue(cue, pcm=pcm, frames=2400, sample_rate=SAMPLE_RATE)
    # New playback with reused business id works fresh after explicit bind.
    proc.begin_playback(2, "turn-reuse", origin_ms=1000)
    new_max = 0.0
    for k in range(10):
        chunk = pcm[k * 480 : (k + 1) * 480]
        rms, op = pcm_rms_and_openness(chunk)
        proc.observe_cue(
            LipSyncCue(2, "turn-reuse", k, "audio", 1000 + k * 10, 1010 + k * 10, op, rms, None),
            pcm=chunk,
            frames=len(chunk) // 2,
            sample_rate=SAMPLE_RATE,
        )
        new_max = max(new_max, proc.sample_at(1000 + k * 10 + 5))
    # Revoke / restart / close / stale-not-revive.
    proc.observe_cue(LipSyncCue(2, "turn-reuse", None, "reset", 1100, 1100, 0.0, 0.0, "completed"))
    scope_before_revoke = proc.scope_generation
    proc.revoke("policy")
    revoke_zero = proc.current_openness == 0.0 and not proc.active
    old_cue = LipSyncCue(2, "turn-reuse", 99, "audio", 1100, 1110, 0.5, 0.5, None)
    revoked_old = proc.observe_cue(old_cue, pcm=pcm[:480], frames=240, sample_rate=SAMPLE_RATE)
    proc.restart(scope_id="fresh-scope", character_id="char-a", lip_capable=True, voice_enabled=True)
    after_restart_scope = proc.scope_generation
    old_after_restart = proc.observe_cue(
        old_cue, pcm=pcm[:480], frames=240, sample_rate=SAMPLE_RATE
    )
    proc.begin_playback(2, "turn-reuse", origin_ms=2000)
    reopened = proc.observe_cue(
        LipSyncCue(2, "turn-reuse", 0, "audio", 2000, 2010, 0.5, 0.5, None),
        pcm=pcm[:480],
        frames=240,
        sample_rate=SAMPLE_RATE,
    )
    # Duplicate/out-of-order and old reset not zeroing new generation.
    duplicate = proc.observe_cue(
        LipSyncCue(2, "turn-reuse", 0, "audio", 2000, 2010, 0.5, 0.5, None),
        pcm=pcm[:480],
        frames=240,
        sample_rate=SAMPLE_RATE,
    )
    stale_old_reset = proc.observe_cue(
        LipSyncCue(1, "turn-old", None, "reset", 2000, 2000, 0.0, 0.0, "interrupted")
    )
    stale_did_not_zero_new = (
        stale_old_reset.accepted is False and proc.current_openness > 0.01
    )
    proc.revoke("final")
    proc.close()
    close_zero = proc.current_openness == 0.0 and proc.closed and not proc.active
    after_close = proc.observe_cue(old_cue, pcm=pcm[:480], frames=240, sample_rate=SAMPLE_RATE)
    # Pure-text/no-audio engine turn: underrun only, never opens.
    fmt = PcmFormat(sample_rate=SAMPLE_RATE)
    sink = PausableDeterministicSilentSink(fmt)
    ptext = _processor_for_engine(scope_id="text-only", character_id="synthetic")
    tr = SimulatedTransport(
        chunk_ms=20,
        audio_factory=lambda segment, out_fmt: b"",
        plan_on_start=False,
    )
    eng = PlaybackEngine(
        tr,
        sink,
        block_ms=10,
        lip_sync_processor=ptext,
        input_idle_timeout_ms=None,
        first_audio_timeout_ms=None,
        stall_timeout_ms=None,
    )
    h = eng.start_turn(
        "text-only-turn",
        [SegmentSpec(0, "纯文字不能驱动口型", "text-seg")],
    )
    for _ in range(10):
        eng.advance(10)
    text_max = max((v for _, v in ptext.timeline_points), default=0.0)
    text_open = ptext.current_openness
    eng.cancel("text_done", playback_id=h.playback_id)
    text_final = ptext.current_openness
    eng.close()
    return {
        "disabled_zero": disabled_zero,
        "voice_disabled_zero": voice_zero,
        "lip_unsupported_zero": lip_zero,
        "before_switch_openness": round(before_switch, 6),
        "switch_zero": after_switch == 0.0,
        "switch_active_false": not switch_active,
        "old_cue_rejected_after_switch": not old_retired.accepted,
        "old_cue_rejected_after_capable": not old_after_capable.accepted,
        "new_playback_max": round(new_max, 6),
        "scope_before_revoke": scope_before_revoke,
        "revoke_zero": revoke_zero,
        "revoked_old_rejected": not revoked_old.accepted,
        "scope_generation_after_restart": after_restart_scope,
        "stale_after_restart_rejected": not old_after_restart.accepted,
        "restart_new_playback_accepted": reopened.accepted,
        "duplicate_rejected": not duplicate.accepted,
        "stale_old_reset_does_not_zero_new": stale_did_not_zero_new,
        "close_zero_released": close_zero,
        "after_close_rejected": not after_close.accepted,
        "text_only_max_openness": round(text_max, 6),
        "text_only_current": round(text_open, 6),
        "text_only_final": round(text_final, 6),
    }


def _case_cross_turn_engine() -> Dict[str, object]:
    proc = _processor_for_engine(scope_id="cross-turn", character_id="synthetic")
    fmt = PcmFormat(sample_rate=SAMPLE_RATE)
    sink = PausableDeterministicSilentSink(fmt)
    loud = tone_pcm_frames(7200, amplitude=0.50, freq_hz=440.0)  # 300 ms
    soft = tone_pcm_frames(7200, amplitude=0.20, freq_hz=520.0)  # 300 ms
    played = {"current": loud}
    tr = SimulatedTransport(
        chunk_ms=20,
        audio_factory=lambda segment, out_fmt: played["current"],
        plan_on_start=True,
    )
    eng = PlaybackEngine(
        tr,
        sink,
        block_ms=10,
        lip_sync_processor=proc,
        input_idle_timeout_ms=None,
        first_audio_timeout_ms=None,
        stall_timeout_ms=None,
    )
    h1 = eng.start_turn(
        "reused-business-turn",
        [SegmentSpec(0, "第一轮", "seg-1")],
    )
    tr.deliver_all()
    for _ in range(8):
        eng.advance(10)
    old_open = proc.current_openness
    eng.interrupt("barge", playback_id=h1.playback_id)
    after_interrupt = proc.current_openness
    played["current"] = soft
    h2 = eng.start_turn(
        "reused-business-turn",
        [SegmentSpec(0, "第二轮", "seg-2")],
    )
    tr.deliver_all()
    for _ in range(35):
        if eng.active_handle is None:
            break
        eng.advance(10)
    tl = proc.export_timeline()
    dur = float(tl["duration_ms"])
    # Timeline was cleared for playback 2; fixture must remain soft-level.
    max_new = max(float(p["value"]) for p in tl["points"])
    final_zero = proc.current_openness == 0.0
    result = {
        "first_playback_id": h1.playback_id,
        "second_playback_id": h2.playback_id,
        "playback_ids_differ": h1.playback_id != h2.playback_id,
        "reused_turn_id": h1.turn_id == h2.turn_id,
        "old_openness": round(old_open, 6),
        "after_interrupt_openness": round(after_interrupt, 6),
        "after_interrupt_active": proc.active,
        "new_timeline_playback_id": tl["playback_id"],
        "new_timeline_max": round(max_new, 6),
        "new_timeline_duration_ms": round(dur, 6),
        "new_final_openness": round(proc.current_openness, 6),
        "old_still_absent": bool(tl["playback_id"] == h2.playback_id),
    }
    eng.close()
    return result


def _case_generation_stale_and_fixture() -> Dict[str, object]:
    proc = _processor_for_engine(scope_id="fixture-scope", character_id="synthetic")
    pcm = default_synthetic_stream_pcm()
    _run_processor_pcm(proc, pcm)
    f30 = proc.export_fixture(fps=30)
    f60 = proc.export_fixture(fps=60)
    adapter = AvatarLipTimelineAdapter(f60)
    frame30 = adapter.apply_frame(10, fps=30)
    stale = adapter.apply_frame(5, fps=30)
    adapter.force_zero(reason="interrupt")
    after_zero = adapter.current_value
    mismatch = adapter.apply_frame(12, fps=30, playback_id="other-playback")
    # Breakpoint immediate zero from static fixture.
    bp = next(
        (i for i, p in enumerate(f60["timeline"]) if float(p["ms"]) > 100.0 and float(p["value"]) > 0.0),
        None,
    )
    fixture_ok = True
    try:
        validate_avatar_lip_fixture(f30)
        validate_avatar_lip_fixture(f60)
        bad = dict(f30)
        bad["playback_id"] = ""
        validate_avatar_lip_fixture(bad)
        fixture_ok = False
    except LipTimelineError:
        pass
    return {
        "fixture30": _fixture_metrics(f30),
        "fixture60": _fixture_metrics(f60),
        "fixture_validation_rejects_empty_id": fixture_ok,
        "applied_value_valid": bool(frame30["applied"] and 0.0 <= frame30["value"] <= 1.0),
        "stale_frame_skipped": bool(not stale["applied"] and stale["reason"] == "stale_frame"),
        "force_zero_immediate": after_zero == 0.0,
        "stale_mismatch_skipped": bool(not mismatch["applied"]),
        "nonzero_level_present": any(float(p["value"]) > 0.1 for p in f30["timeline"]),
        "breakpoint_example_index": bp,
    }


def run_synthetic_lip_regression() -> Dict[str, object]:
    onset = _case_onset_release()
    noise = _case_noise_and_underrun()
    dynamics = _case_dynamics()
    chunk = _case_engine_chunking()
    pause = _case_pause_and_underrun_engine()
    lifecycle = _case_lifecycle_and_text_only()
    cross = _case_cross_turn_engine()
    fixture = _case_generation_stale_and_fixture()
    gates: Dict[str, bool] = {
        "onset_not_all_zero": onset["steady_openness"] > 0.5,
        "attack_10_fast": onset["attack_10_ms"] is not None
        and onset["attack_10_ms"] <= 10.0,
        "attack_90_fast": onset["attack_90_ms"] is not None
        and onset["attack_90_ms"] <= 30.0,
        "release_smooth": onset["release_to_50_ms"] is not None
        and onset["release_to_50_ms"] >= 10.0
        and onset["retained_at_release_plus_20ms"] >= 0.2,
        "release_10_bounded": onset["release_to_10_ms"] is not None
        and onset["release_to_10_ms"] <= 120.0,
        "closure_bounded": onset["closure_ms"] is not None
        and onset["closure_ms"] <= 210.0,
        "steady_jitter_low": onset["steady_jitter_10ms_max_delta"] <= 0.01
        and onset["steady_jitter_std"] <= 0.005,
        "sustained_silence_zero": onset["sustained_silence_max"] == 0.0
        and onset["sustained_silence_false_open"] == 0,
        "noise_silence_zero": noise["noise_max_openness"] == 0.0
        and noise["noise_false_open_samples"] == 0,
        "underrun_zero": noise["underrun_max_openness"] == 0.0
        and noise["underrun_final_openness"] == 0.0,
        "dynamics_distinct": not dynamics["all_zero"]
        and dynamics["loud_over_medium"] is not None
        and dynamics["medium_over_soft"] is not None
        and dynamics["loud_over_medium"] >= 1.5
        and dynamics["medium_over_soft"] >= 1.5,
        "dynamics_silence_zero": dynamics["final_silence_max"] == 0.0,
        "chunk_invariant": bool(chunk["chunk_invariant"]),
        "nonwhole_tick_block_invariant": bool(chunk["block_invariant"])
        and chunk["block10_consumed_frames"] == 250
        and chunk["block20_consumed_frames"] == 250
        and chunk["block10_engine_ms"] == 20
        and chunk["block20_engine_ms"] == 20,
        "chunk_not_all_zero": bool(chunk["block10_nonzero"]),
        "pause_closes_and_resumes": pause["pause_max_last_40ms"] == 0.0
        and pause["pause_end_openness"] == 0.0
        and pause["resume_max_openness"] > 0.5
        and pause["pause_final_openness"] == 0.0,
        "underrun_gap_closes": pause["underrun_initial_zero"] == 0.0
        and pause["underrun_first_max"] > 0.5
        and pause["underrun_gap_end_zero"] == 0.0
        and bool(pause["underrun_completed"]),
        "gating_disabled_zero": lifecycle["disabled_zero"]
        and lifecycle["voice_disabled_zero"]
        and lifecycle["lip_unsupported_zero"],
        "character_switch_releases": lifecycle["before_switch_openness"] > 0.3
        and lifecycle["switch_zero"]
        and lifecycle["switch_active_false"]
        and lifecycle["old_cue_rejected_after_switch"]
        and lifecycle["old_cue_rejected_after_capable"],
        "revoke_restart_close": lifecycle["revoke_zero"]
        and lifecycle["revoked_old_rejected"]
        and lifecycle["stale_after_restart_rejected"]
        and lifecycle["restart_new_playback_accepted"]
        and lifecycle["close_zero_released"]
        and lifecycle["after_close_rejected"],
        "stale_duplicate_rejected": lifecycle["duplicate_rejected"]
        and lifecycle["stale_old_reset_does_not_zero_new"],
        "text_only_zero": lifecycle["text_only_max_openness"] == 0.0
        and lifecycle["text_only_current"] == 0.0
        and lifecycle["text_only_final"] == 0.0,
        "cross_turn_no_mix": cross["playback_ids_differ"]
        and cross["reused_turn_id"]
        and cross["after_interrupt_openness"] == 0.0
        and cross["new_timeline_playback_id"] == cross["second_playback_id"]
        and 0.2 < cross["new_timeline_max"] < 0.7
        and cross["new_final_openness"] == 0.0,
        "fixture_fields_and_30_60fps": fixture["fixture_validation_rejects_empty_id"]
        and fixture["fixture30"]["point_count"] > 3
        and fixture["fixture60"]["point_count"] > fixture["fixture30"]["point_count"]
        and abs(fixture["fixture30"]["last_minus_duration_ms"]) <= 1e-6
        and abs(fixture["fixture60"]["last_minus_duration_ms"]) <= 1e-6
        and not fixture["fixture30"]["dense_100hz_points"]
        and not fixture["fixture60"]["dense_100hz_points"]
        and fixture["fixture30"]["last_value"] == 0.0
        and fixture["fixture60"]["breakpoints_at_zero"],
        "display_stale_and_break": fixture["applied_value_valid"]
        and fixture["stale_frame_skipped"]
        and fixture["force_zero_immediate"]
        and fixture["stale_mismatch_skipped"]
        and fixture["nonzero_level_present"],
    }
    passed = all(gates.values())
    return {
        "schema": V08_METRICS_SCHEMA,
        "version": 1,
        "kind": "synthetic_lip_regression",
        "passed": passed,
        "gates": gates,
        "onset_release": onset,
        "noise_underrun": noise,
        "dynamics": dynamics,
        "engine_chunking": chunk,
        "pause_underrun_engine": pause,
        "lifecycle": lifecycle,
        "cross_turn": cross,
        "fixture_display": fixture,
        "limits": [
            "energy/openness envelope only; not phoneme or viseme recognition",
            "synthetic tones/noise validate timing and stability, not human speech quality",
            "no real renderer/character integration or hardware audio was used",
        ],
    }


# ---------------------------------------------------------------------- SVG/coordinator/output payloads
def _xml_escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def render_lip_comparison_svg(
    timeline: Dict[str, object],
    *,
    title: str = "V08 raw energy vs refined mouth openness",
    width: int = 960,
    height: int = 360,
) -> str:
    pts = timeline.get("points") or []
    raws = timeline.get("raw_rms_points") or []
    origin_raw = timeline.get("playback_origin_ms", 0.0)
    if not _is_finite_svg_number(origin_raw):
        origin = 0.0
    else:
        origin = float(origin_raw)
    duration_raw = timeline.get("duration_ms", 0.0)
    duration = (
        float(duration_raw) if _is_finite_svg_number(duration_raw) else 0.0
    )
    if duration <= 0.0:
        candidates = [
            float(p["ms"]) - origin
            for p in pts
            if isinstance(p, dict) and _is_finite_svg_number(p.get("ms"))
        ] + [
            float(bp["ms"]) - origin
            for bp in (timeline.get("breakpoints") or [])
            if isinstance(bp, dict) and _is_finite_svg_number(bp.get("ms"))
        ]
        duration = max(candidates, default=0.0)
    if duration <= 0.0:
        duration = 1.0
    left, right, top, bottom = 76.0, 36.0, 48.0, 72.0
    pw = width - left - right
    ph = height - top - bottom

    def x(ms: float) -> float:
        rel = float(ms) - origin
        return left + (min(duration, max(0.0, rel)) / duration) * pw

    def y(val: float) -> float:
        return top + (1.0 - min(1.0, max(0.0, val))) * ph

    refined_path = " ".join(
        f"{x(float(p['ms'])):.2f},{y(float(p['value'])):.2f}" for p in pts
    )
    raw_path = " ".join(
        f"{x(float(p['ms'])):.2f},{y(float(p['raw_rms'])):.2f}" for p in raws
    )
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{_xml_escape(title)}">',
        f'<rect x="0" y="0" width="{width}" height="{height}" fill="#ffffff"/>',
        f'<text x="{left:.0f}" y="26" font-family="sans-serif" font-size="15" fill="#111111">'
        f"{_xml_escape(title)}</text>",
        f'<rect x="{left:.0f}" y="{top:.0f}" width="{pw:.0f}" height="{ph:.0f}" '
        'fill="#fafafa" stroke="#cccccc" stroke-width="1"/>',
    ]
    for i in range(0, 5):
        val = i / 4.0
        yy = y(val)
        lines.append(
            f'<line x1="{left:.1f}" y1="{yy:.2f}" x2="{left+pw:.1f}" y2="{yy:.2f}" '
            'stroke="#e6e6e6" stroke-width="1"/>'
        )
        lines.append(
            f'<text x="8" y="{yy+4:.2f}" font-family="sans-serif" font-size="10" '
            f'fill="#555555">{val:.2f}</text>'
        )
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        rel_ms = duration * frac
        xx = left + frac * pw
        lines.append(
            f'<line x1="{xx:.2f}" y1="{top:.0f}" x2="{xx:.2f}" y2="{top+ph:.0f}" '
            'stroke="#efefef" stroke-width="1"/>'
        )
        if frac <= 0.0:
            anchor, tx = "start", left
        elif frac >= 1.0:
            anchor, tx = "end", left + pw
        else:
            anchor, tx = "middle", xx
        lines.append(
            f'<text x="{tx:.2f}" y="{top+ph+18:.0f}" text-anchor="{anchor}" '
            f'font-family="sans-serif" font-size="10" fill="#555555">{rel_ms:.0f} ms</text>'
        )
    if raw_path:
        lines.append(
            f'<polyline points="{raw_path}" fill="none" stroke="#9aa9b5" stroke-width="1.4" '
            'stroke-linejoin="round"/>'
        )
    if refined_path:
        lines.append(
            f'<polyline points="{refined_path}" fill="none" stroke="#0b6e99" stroke-width="2.2" '
            'stroke-linejoin="round"/>'
        )
    for bp in timeline.get("breakpoints") or []:
        if not isinstance(bp, dict):
            continue
        bp_ms = float(bp["ms"])
        bx = x(bp_ms)
        rel_bp = max(0.0, bp_ms - origin)
        reason = _xml_escape(str(bp.get("reason", "reset")))
        lines.append(
            f'<line x1="{bx:.2f}" y1="{top:.0f}" x2="{bx:.2f}" y2="{top+ph:.0f}" '
            'stroke="#c23b22" stroke-width="1.5" stroke-dasharray="4,3"/>'
        )
        if bx <= left + 100.0:
            anchor, tx = "start", max(left, bx)
        elif bx >= left + pw - 140.0:
            anchor, tx = "end", min(left + pw, bx)
        else:
            anchor, tx = "middle", bx
        lines.append(
            f'<text x="{tx:.2f}" y="{top+ph+39:.0f}" text-anchor="{anchor}" '
            f'font-family="sans-serif" font-size="9" fill="#c23b22">0 @ {rel_bp:.0f}ms '
            f"({reason})</text>"
        )
    lines.append(
        f'<line x1="{left+12:.0f}" y1="{height-12:.0f}" x2="{left+34:.0f}" y2="{height-12:.0f}" '
        'stroke="#9aa9b5" stroke-width="2"/>'
    )
    lines.append(
        f'<text x="{left+40:.0f}" y="{height-8:.0f}" font-family="sans-serif" font-size="10" '
        'fill="#333333">raw RMS (full-scale)</text>'
    )
    lines.append(
        f'<line x1="{left+180:.0f}" y1="{height-12:.0f}" x2="{left+202:.0f}" y2="{height-12:.0f}" '
        'stroke="#0b6e99" stroke-width="2.5"/>'
    )
    lines.append(
        f'<text x="{left+208:.0f}" y="{height-8:.0f}" font-family="sans-serif" font-size="10" '
        'fill="#333333">refined openness [0,1] / red dashed = zero breakpoint</text>'
    )
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def _is_finite_svg_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _coordinator_path() -> Path:
    return Path(__file__).resolve().parent.parent / "avatar" / "web" / "coordinator.js"


def validate_fixture_with_coordinator_js(
    fixture: Dict[str, object], *, timeout_seconds: float = 5.0
) -> Dict[str, object]:
    """Read-only optional validation with existing avatar coordinator.js.

    Spawns local Node only if installed; no installs, network, browser, or
    modification of R/H files. A synthetic adapter consumes our fixture fields.
    """

    node = shutil.which("node")
    coord = _coordinator_path()
    if not node:
        return {"status": "unavailable", "reason": "node_unavailable", "verified": False}
    if not coord.is_file():
        return {
            "status": "unavailable",
            "reason": "coordinator_reference_unavailable",
            "verified": False,
        }
    validate_avatar_lip_fixture(fixture)
    script = r"""
const fs = require('fs');
const {Coordinator} = require(process.argv[1]);
const fixture = JSON.parse(fs.readFileSync(0, 'utf8'));
let zeroed = false;
let played = null;
let resolvePending = null;
const adapter = {
  capabilities() { return ['lip']; },
  preferences() {},
  async begin() { return true; },
  async prepare() { return {model: 'synthetic-probe'}; },
  show() {},
  dispose() {},
  async play(model, intent, started) {
    played = intent;
    const gates = fixture.timeline;
    if (!gates.length || !intent.playback_id) return false;
    if (intent.command_id === 'v08-lip-pending') {
      if (started) started();
      return new Promise(resolve => { resolvePending = resolve; });
    }
    return true;
  },
  stop(channel) { if (channel === 'lip') zeroed = true; },
};
const receipts = [];
const c = new Coordinator(adapter, r => receipts.push(r.status + ':' + (r.reason || 'none')), () => 1);
(async () => {
  await c.bind('synthetic-char', 'synthetic-outfit');
  const baseIntent = {
    command_id: 'v08-lip-1', character_id: 'synthetic-char',
    presentation_generation: c.generation, semantic_state: 'speaking',
    outfit_id: 'synthetic-outfit', expires_at: 100000, channel: 'lip',
    priority: 'playback', interrupt_policy: 'replace',
    required_capabilities: ['lip'], playback_id: fixture.playback_id,
    timeline: fixture.timeline,
  };
  const completed = await c.present(baseIntent);
  const pendingPromise = c.present({
    ...baseIntent, command_id: 'v08-lip-pending'
  });
  c.cancelPlayback(fixture.playback_id);
  if (resolvePending) resolvePending(true);
  const pending = await pendingPromise;
  const missing = await c.present({...baseIntent, command_id: 'v08-lip-missing', playback_id: ''});
  console.log(JSON.stringify({
    bind: receipts.slice(0, 6), completed: completed, pending: pending,
    missing: missing, zeroed: zeroed,
    played_playback_id: played && played.playback_id,
    played_points: played && played.timeline && played.timeline.length,
    fixture_points: fixture.timeline.length,
  }));
})();
"""
    try:
        proc = subprocess.run(
            [node, "-e", script, str(coord)],
            input=json.dumps(fixture, ensure_ascii=False).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return {"status": "failed", "reason": "node_execution_failed", "verified": False}
    if proc.returncode != 0:
        return {"status": "failed", "reason": "coordinator_validation_failed", "verified": False}
    try:
        report = json.loads(proc.stdout.decode("utf-8"))
    except Exception:
        return {"status": "failed", "reason": "coordinator_report_invalid", "verified": False}
    parsed_ok = bool(
        report.get("played_playback_id") == fixture["playback_id"]
        and report.get("played_points") == len(fixture["timeline"])
        and report.get("zeroed") is True
    and isinstance(report.get("completed"), dict)
    and report["completed"].get("status") == "completed"
    and isinstance(report.get("pending"), dict)
    and report["pending"].get("status") == "interrupted"
    and isinstance(report.get("missing"), dict)
    and report["missing"].get("status") == "unsupported"
    )
    return {
        "status": "checked" if parsed_ok else "failed",
        "verified": parsed_ok,
        "reason": None if parsed_ok else "coordinator_contract_mismatch",
        "read_only_reference": True,
        "receipt_statuses": report.get("bind"),
        "present_status": (report.get("completed") or {}).get("status"),
        "pending_cancel_status": (report.get("pending") or {}).get("status"),
        "missing_playback_status": (report.get("missing") or {}).get("status"),
        "zero_on_cancel_interrupt": report.get("zeroed") is True,
        "played_playback_id_matches": report.get("played_playback_id") == fixture["playback_id"],
        "played_points_match": report.get("played_points") == len(fixture["timeline"]),
    }


def build_report_payload(
    *,
    source_kind: str,
    selected: Dict[str, object],
    pure_metrics: Dict[str, object],
    fps: int = 30,
    synthetic_regression: Optional[Dict[str, object]] = None,
    native_result: Optional[Dict[str, object]] = None,
    native_status: str = "not_run",
    native_error: Optional[str] = None,
    coordinator_validation: Optional[Dict[str, object]] = None,
) -> Dict[str, object]:
    timeline = selected["timeline"]
    if fps not in (30, 60):
        raise LipTimelineError("invalid_fps")
    fixture = selected[f"fixture_{fps}fps"]
    raw_timeline = {
        "schema": V08_TIMELINE_SCHEMA,
        "version": 1,
        "kind": "refined_openness_timeline",
        "playback_id": timeline["playback_id"],
        "time_origin": timeline["time_origin"],
        "playback_origin_ms": timeline["playback_origin_ms"],
        "time_unit": timeline["time_unit"],
        "value_unit": timeline["value_unit"],
        "value_range": timeline["value_range"],
        "error_bounds": timeline.get("error_bounds"),
        "signal_basis": timeline["signal_basis"],
        "points": timeline["points"],
        "raw_rms_points": timeline["raw_rms_points"],
        "breakpoints": timeline["breakpoints"],
        "window": timeline.get("window"),
        "duration_ms": timeline["duration_ms"],
        "algorithm": timeline["algorithm"],
        "timeline_truncated_count": timeline["timeline_truncated_count"],
        "raw_timeline_truncated_count": timeline.get("raw_timeline_truncated_count"),
        "breakpoints_truncated_count": timeline["breakpoints_truncated_count"],
        "scope_id": timeline.get("scope_id"),
        "scope_generation": timeline.get("scope_generation"),
        "character_id": timeline.get("character_id"),
        "sample_rate": timeline.get("sample_rate"),
    }
    metrics: Dict[str, object] = {
        "schema": V08_METRICS_SCHEMA,
        "version": 1,
        "source_kind": source_kind,
        "selected_stream": {
            "mode": selected["mode"],
            "input_frames": selected["input_frames"],
            "input_bytes": selected["input_bytes"],
            "input_duration_ms": selected["input_duration_ms"],
            "ticks_run": selected["ticks_run"],
            "engine_now_ms": selected["engine_now_ms"],
            "turn_state": selected["turn_state"],
            "turn_receipt": selected["turn_receipt"],
            "sink": selected["sink"],
            "raw_max_openness": selected["raw_max_openness"],
            "raw_final_openness": selected["raw_final_openness"],
            "timeline": pure_metrics,
        },
        "unit": "normalized openness [0,1]",
        "time_origin": "absolute playback clock ms; fixture is relative to playback start",
        "error_bounds": {
            "timeline_resolution_ms": timeline["algorithm"]["timeline_resolution_ms"],
            "timeline_grid_error_bound_ms": (
                timeline.get("error_bounds") or {}
            ).get("timeline_grid_error_bound_ms"),
            "playback_clock_quantization_ms": (
                timeline.get("error_bounds") or {}
            ).get("playback_clock_quantization_ms"),
            "source_sample_period_ms": (
                timeline.get("error_bounds") or {}
            ).get("source_sample_period_ms"),
            "fixture_fps": fps,
            "render_sampling_interval_ms": fixture.get(
                "render_sampling_interval_ms"
            ),
            "render_time_error_bound_ms": (
                fixture.get("error_bounds") or {}
            ).get("render_time_error_bound_ms"),
            "playback_clock_ms": "integer tick ms from sink/manualRenderingSampleTime; <=1 block_ms",
            "audio_energy": "sample-accurate within consumed blocks; non-tick tail silence fill is excluded from source energy",
            "fixture_resampling": "absolute frame index * 1000/fps; ms rounded to 6 decimals; endpoint at exact duration; 30/60 fps sampling interval is separate from the 2 ms timeline grid",
        },
        "selected_fixture_summary": {
            "playback_id": fixture["playback_id"],
            "fps": fixture["fps"],
            "duration_ms": fixture["duration_ms"],
            "point_count": len(fixture["timeline"]),
            "last_ms": fixture["timeline"][-1]["ms"],
            "last_value": fixture["timeline"][-1]["value"],
            "breakpoints": fixture["breakpoints"],
            "render_sampling_interval_ms": fixture.get(
                "render_sampling_interval_ms"
            ),
            "error_bounds": fixture.get("error_bounds"),
        },
        "coordinator_compat": coordinator_validation,
        "limits": [
            "not phoneme/viseme recognition; energy envelope only",
            "synthetic regression does not prove real human speech or real character quality",
            "real R/H renderer files were not modified or integrated live",
        ],
    }
    native_info: Dict[str, object] = {
        "status": native_status,
        "verified": bool(native_status == "verified"),
        "error": native_error,
    }
    native_pure_diff = None
    if native_result is not None:
        nt = native_result["timeline"]
        native_info.update(
            {
                "mode": native_result["mode"],
                "engine": native_result["native"]["engine"],
                "manual_rendering_mode": native_result["native"]["manual_rendering_mode"],
                "hardware_clock_connected": native_result["native"]["hardware_clock_connected"],
                "sample_time_continuous": native_result["native"]["native_sample_time_continuous"],
                "input_frames": native_result["input_frames"],
                "receipt_consumed_frames": native_result["turn_receipt"]["consumed_frames"],
                "receipt_consumed_bytes": native_result["turn_receipt"]["consumed_bytes"],
                "receipt_state": native_result["turn_state"],
                "native_rendered_frames_total": native_result["native"]["native_rendered_frames_total"],
                "native_source_frames_consumed_total": native_result["native"]["native_source_frames_consumed_total"],
                "native_underrun_silence_frames_total": native_result["native"]["native_underrun_silence_frames_total"],
                "native_paused_silence_frames_total": native_result["native"]["native_paused_silence_frames_total"],
                "native_clock_ms": native_result["native"]["render_clock_ms"],
                "native_cleanup_ok": native_result["cleanup_ok"],
                "max_openness": round(
                    max((float(p["value"]) for p in nt["points"]), default=0.0), 6
                ),
                "final_openness": round(
                    sample_timeline_dict(nt, float(nt["duration_ms"])), 6
                ),
            }
        )
        # Compare native/pure at common query grid.
        t_end = min(float(timeline["duration_ms"]), float(nt["duration_ms"]))
        if not math.isfinite(t_end) or t_end < 0.0:
            raise LipTimelineError("invalid_timeline_duration")
        step = 2.0
        diffs = []
        t = 0.0
        max_diff_samples = 100_000
        while t <= t_end + 1e-9 and len(diffs) < max_diff_samples:
            diffs.append(
                abs(sample_timeline_dict(timeline, t) - sample_timeline_dict(nt, t))
            )
            t += step
        native_pure_diff = round(max(diffs, default=0.0), 9)
        native_info["timeline_max_abs_diff_vs_pure"] = native_pure_diff
        native_info["timeline_matches_pure"] = native_pure_diff <= 1e-6
        metrics["native"] = native_info
    else:
        metrics["native"] = native_info
    if synthetic_regression is not None:
        metrics["synthetic_regression"] = synthetic_regression
    report = {
        "schema": "v08.lip-report.v1",
        "version": 1,
        "source_kind": source_kind,
        "timeline_schema": V08_TIMELINE_SCHEMA,
        "fixture_schema": V08_FIXTURE_SCHEMA,
        "metrics_schema": V08_METRICS_SCHEMA,
        "selected": {
            "playback_id": timeline["playback_id"],
            "duration_ms": timeline["duration_ms"],
            "timeline_points": len(timeline["points"]),
            "fps_fixture_points": len(fixture["timeline"]),
            "fixture_fps": fixture["fps"],
        },
        "metrics": metrics,
        "notes": [
            "static fixture is resampled at 30/60 fps absolute playback positions, not a 100 Hz point stream",
            "live path must sample absolute playback clock and clear immediately on breakpoints",
            "no character assets, browser, network, microphone, speaker, or hardware device used",
        ],
    }
    return {
        "report": report,
        "timeline": raw_timeline,
        "fixture_30fps": selected["fixture_30fps"],
        "fixture_60fps": selected["fixture_60fps"],
        "fixture_selected": fixture,
        "metrics": metrics,
        "svg": render_lip_comparison_svg(
            timeline,
            title="V08 raw energy vs refined mouth openness",
        ),
    }


__all__ = [
    "LipSceneError",
    "PausableDeterministicSilentSink",
    "default_synthetic_stream_pcm",
    "tone_pcm_frames",
    "noise_pcm_frames",
    "wav_bytes_24k_mono",
    "run_python_lipsync_stream",
    "run_native_lipsync_stream",
    "run_synthetic_lip_regression",
    "compute_stream_metrics",
    "sample_timeline_dict",
    "sample_raw_timeline_dict",
    "render_lip_comparison_svg",
    "validate_fixture_with_coordinator_js",
    "build_report_payload",
]
