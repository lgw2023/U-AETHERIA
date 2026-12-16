"""V07 offline synthetic audio evaluation helpers and echo-suppression matrix.

All data here is synthetic and offline. Channel parameters, near-end clean
signals and onset times are evaluation-only ground truth; none are passed into
DuplexEchoSuppressor, which receives only microphone PCM and rendered-reference
PCM frames.
"""

from __future__ import annotations

import math
import random
import struct
from typing import Dict, List, Optional, Sequence, Tuple

from audio_input import VadConfig, VadEvent
from echo_canceller import (
    FRAME_BYTES,
    FRAME_FRAMES,
    SAMPLE_RATE,
    DuplexEchoSuppressor,
    EchoProcessorError,
)
from native_scene import (
    V06_VAD_CONFIG,
    WavInputError,
    load_pcm16_wav_24k_readonly,
)
from asr_probe import InputWavError, resample_24k_to_16k
from audio_input import StreamingVoiceInput
from voice_engine import PcmFormat

FMT16 = PcmFormat(sample_rate=SAMPLE_RATE)
V07_VAD_CONFIG = V06_VAD_CONFIG


def silence_pcm16(frames: int) -> bytes:
    if not isinstance(frames, int) or isinstance(frames, bool) or frames < 0:
        raise ValueError("frames must be a non-negative integer")
    return b"\x00\x00" * frames


def synthetic_voice_pcm(
    frames: int,
    *,
    sample_rate: int,
    seed: int = 1,
    amp: float = 0.32,
    env_hz: Tuple[float, float] = (2.3, 4.7),
) -> bytes:
    """Deterministic independent broadband voice-like synthetic PCM16LE.

    This is not a single pure tone or a copy of another stream: it is seeded
    band-limited noise with an amplitude envelope. Different seeds/parameters
    produce independent near-end and far-end streams with overlapping spectra.
    """

    if not isinstance(frames, int) or isinstance(frames, bool) or frames <= 0:
        raise ValueError("frames must be a positive integer")
    if sample_rate not in (16000, 24000):
        raise ValueError("sample_rate must be 16000 or 24000")
    if not math.isfinite(float(amp)) or float(amp) <= 0.0:
        raise ValueError("amp must be positive finite")
    rng = random.Random(seed)
    raw = [rng.uniform(-1.0, 1.0) for _ in range(frames)]
    # Seed-dependent smoothing gives different spectral tilts/realisations.
    a1 = 0.65 + 0.12 * (seed % 5) / 4.0
    a2 = 0.90 + 0.06 * ((seed * 3) % 4) / 3.0
    y1 = 0.0
    y2 = 0.0
    smooth: List[float] = []
    for value in raw:
        y1 = a1 * y1 + (1.0 - a1) * value
        y2 = a2 * y2 + (1.0 - a2) * value
        smooth.append(y1 - 0.6 * y2)
    rms = math.sqrt(sum(v * v for v in smooth) / frames) or 1.0
    pcm = bytearray()
    f1, f2 = env_hz
    for index, value in enumerate(smooth):
        t = index / sample_rate
        env = 0.45 + 0.35 * math.sin(2.0 * math.pi * f1 * t + 0.2) + 0.2 * math.sin(
            2.0 * math.pi * f2 * t + 1.0
        )
        env = max(0.02, env)
        sample = value / rms * amp * env
        scaled = int(round(sample * 32768.0))
        if scaled > 32767:
            scaled = 32767
        elif scaled < -32768:
            scaled = -32768
        pcm.extend(struct.pack("<h", scaled))
    return bytes(pcm)


def synthetic_colored_speech_pcm(
    frames: int = 14400,
    *,
    seed: int = 11,
    lead_ms: float = 180.0,
) -> bytes:
    """Deterministic colored voice-like 16 kHz regression stream with leading silence.

    Regression-only synthetic stimulus (not a model/training sample): it has a
    true silent prefix, abrupt onset after the prefix, colored low/mid-band
    energy (cascaded low-pass noise + voiced low harmonics rather than flat
    white noise or a single pure tone), syllable-like amplitude modulation,
    volume changes and a quieter gap. It is used only by the offline regression
    to reproduce leading-silence + colored-speech failure modes.
    """

    if not isinstance(frames, int) or isinstance(frames, bool) or frames <= 0:
        raise ValueError("frames must be a positive integer")
    if frames % FRAME_FRAMES != 0:
        raise ValueError("frames must be a multiple of 160")
    if not math.isfinite(float(lead_ms)) or lead_ms < 0.0:
        raise ValueError("lead_ms must be non-negative finite")
    sample_rate = SAMPLE_RATE
    lead_frames = int(round(lead_ms * sample_rate / 1000.0))
    if lead_frames >= frames:
        raise ValueError("leading silence must be shorter than frames")
    rng = random.Random(seed)
    raw = [rng.uniform(-1.0, 1.0) for _ in range(frames)]
    y1 = y2 = y3 = 0.0
    carrier: List[float] = []
    for i, x in enumerate(raw):
        t = i / sample_rate
        y1 = 0.94 * y1 + 0.06 * x
        y2 = 0.82 * y2 + 0.18 * y1
        y3 = 0.55 * y3 + 0.45 * y2
        noise = 0.7 * y1 + 0.5 * y2 + 0.3 * y3
        f0 = 135.0 + 18.0 * math.sin(2.0 * math.pi * 0.7 * t + 0.3)
        phase = 2.0 * math.pi * f0 * t + 0.6 * math.sin(2.0 * math.pi * 2.1 * t)
        voiced = (
            math.sin(phase)
            + 0.5 * math.sin(2.0 * phase + 0.4)
            + 0.25 * math.sin(3.0 * phase + 1.1)
            + 0.15 * math.sin(5.0 * phase)
        )
        carrier.append(0.55 * noise + 0.22 * voiced)
    active: List[float] = []
    for i in range(frames):
        if i < lead_frames:
            active.append(0.0)
            continue
        t = (i - lead_frames) / sample_rate
        if t < 0.24:
            env = 0.75 + 0.25 * math.sin(2.0 * math.pi * 4.2 * t + 0.5)
            if t < 0.025:
                env *= t / 0.025
        elif t < 0.30:
            env = 0.35
        elif t < 0.52:
            env = 0.15
        elif t < 0.84:
            env = 0.90 + 0.25 * math.sin(2.0 * math.pi * 3.4 * t + 1.2) + 0.1 * math.sin(
                2.0 * math.pi * 7.1 * t
            )
        else:
            env = 0.0
        active.append(carrier[i] * max(0.0, env))
    active_rms = math.sqrt(sum(v * v for v in active) / max(1, len(active))) or 1.0
    scaled = [v / active_rms * 0.20 for v in active]
    return float_samples_to_pcm(scaled)


def pcm_to_float_samples(pcm: bytes) -> List[float]:
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise TypeError("pcm must be bytes-like")
    data = bytes(pcm)
    if len(data) % 2 != 0:
        raise ValueError("PCM16LE byte length must be even")
    return [v / 32768.0 for v in struct.unpack("<%dh" % (len(data) // 2), data)]


def float_samples_to_pcm(samples: Sequence[float]) -> bytes:
    out = bytearray()
    for value in samples:
        scaled = int(round(value * 32768.0))
        if scaled > 32767:
            scaled = 32767
        elif scaled < -32768:
            scaled = -32768
        out.extend(struct.pack("<h", scaled))
    return bytes(out)


class SyntheticEchoChannel:
    """Causal fractional-delay/gain/noise/multipath synthetic echo channel.

    Evaluation-only: it applies a chosen unknown channel to the reference
    signal to build the microphone echo component. The processor never sees
    these parameters. Delay is positive and fractional; multipath taps are
    non-negative offsets, and noise is deterministic finite-band uniform noise.
    """

    def __init__(
        self,
        *,
        sample_rate: int = SAMPLE_RATE,
        delay_ms: float,
        gain: float,
        taps: Sequence[Tuple[float, float]] = ((0.0, 1.0),),
        noise_amp: float = 0.0,
        seed: int = 1,
    ) -> None:
        if sample_rate not in (16000, 24000):
            raise ValueError("sample_rate must be 16000 or 24000")
        if not math.isfinite(float(delay_ms)) or float(delay_ms) <= 0.0:
            raise ValueError("delay_ms must be positive finite")
        if not math.isfinite(float(gain)):
            raise ValueError("gain must be finite")
        if not math.isfinite(float(noise_amp)) or float(noise_amp) < 0.0:
            raise ValueError("noise_amp must be non-negative finite")
        if not taps:
            raise ValueError("taps must not be empty")
        delays: List[Tuple[float, float]] = []
        min_delay_samples = float("inf")
        max_delay_samples = 0.0
        for offset_ms, weight in taps:
            if not math.isfinite(float(offset_ms)) or float(offset_ms) < 0.0:
                raise ValueError("tap offsets must be non-negative finite")
            if not math.isfinite(float(weight)):
                raise ValueError("tap weights must be finite")
            d = (float(delay_ms) + float(offset_ms)) * sample_rate / 1000.0
            if d < 1.0:
                raise ValueError("each tap delay must be at least one sample")
            delays.append((d, float(gain) * float(weight)))
            min_delay_samples = min(min_delay_samples, d)
            max_delay_samples = max(max_delay_samples, d)
        self._sample_rate = sample_rate
        self._delays = delays
        self._noise_amp = float(noise_amp)
        self._rng = random.Random(seed)
        self._max_keep = int(math.ceil(max_delay_samples)) + 3
        self._max_delay_samples = max_delay_samples
        self._buffer: List[float] = []
        self._buffer_start = 0
        self._total_in = 0

    @property
    def max_delay_ms(self) -> float:
        return self._max_delay_samples * 1000.0 / self._sample_rate

    def _get(self, index: int) -> float:
        rel = index - self._buffer_start
        if 0 <= rel < len(self._buffer):
            return self._buffer[rel]
        return 0.0

    def process(self, reference_samples: Sequence[float]) -> List[float]:
        ref = list(reference_samples)
        n_block = len(ref)
        if n_block == 0:
            return []
        # Buffer holds prior samples; append current block before rendering.
        self._buffer.extend(ref)
        out: List[float] = []
        base_index = self._total_in
        for j in range(n_block):
            n = base_index + j
            echo = 0.0
            for delay_samples, weight in self._delays:
                target = n - delay_samples
                if target < 0.0:
                    continue
                i0 = int(math.floor(target))
                frac = target - i0
                v0 = self._get(i0)
                if frac > 0.0:
                    if i0 + 1 <= n:
                        v1 = self._get(i0 + 1)
                    else:
                        v1 = v0
                    value = v0 * (1.0 - frac) + v1 * frac
                else:
                    value = v0
                echo += weight * value
            noise = (self._rng.random() * 2.0 - 1.0) * self._noise_amp
            out.append(echo + noise)
        self._total_in += n_block
        keep_from = max(0, self._total_in - self._max_keep)
        if keep_from > self._buffer_start:
            drop = keep_from - self._buffer_start
            del self._buffer[:drop]
            self._buffer_start += drop
        return out


def apply_echo_channel(
    reference_pcm: bytes,
    *,
    delay_ms: float,
    gain: float,
    taps: Sequence[Tuple[float, float]] = ((0.0, 1.0),),
    noise_amp: float = 0.0,
    seed: int = 1,
    sample_rate: int = SAMPLE_RATE,
) -> List[float]:
    channel = SyntheticEchoChannel(
        sample_rate=sample_rate,
        delay_ms=delay_ms,
        gain=gain,
        taps=taps,
        noise_amp=noise_amp,
        seed=seed,
    )
    return channel.process(pcm_to_float_samples(reference_pcm))


def _process_frames(
    mic_pcm: bytes,
    reference_pcm: bytes,
    *,
    enabled: bool = True,
    generation: Optional[int] = None,
) -> Tuple[bytes, Dict[str, object]]:
    if len(mic_pcm) != len(reference_pcm):
        raise ValueError("mic and reference PCM lengths must match")
    if len(mic_pcm) % 2 != 0:
        raise ValueError("mic PCM byte length must be even")
    total_bytes = len(mic_pcm)
    pad_bytes = (-total_bytes) % FRAME_BYTES
    mic_data = bytes(mic_pcm) + b"\x00" * pad_bytes
    ref_data = bytes(reference_pcm) + b"\x00" * pad_bytes
    processor = DuplexEchoSuppressor(enabled=enabled)
    try:
        out = bytearray()
        for offset in range(0, len(mic_data), FRAME_BYTES):
            result = processor.process_frame(
                mic_data[offset : offset + FRAME_BYTES],
                ref_data[offset : offset + FRAME_BYTES],
                generation=generation,
            )
            if not result.accepted:
                raise EchoProcessorError(
                    result.reason or "processor_rejected_frame"
                )
            out.extend(result.pcm)
    finally:
        processor.close()
    return bytes(out[:total_bytes]), processor.diagnostics()


def vad_events_for_pcm(
    pcm: bytes,
    *,
    sample_rate: int = SAMPLE_RATE,
    frame_ms: int = 20,
    vad_config: Optional[VadConfig] = None,
) -> List[VadEvent]:
    if sample_rate != SAMPLE_RATE:
        raise ValueError("V07 VAD input must be 16 kHz")
    fmt = PcmFormat(sample_rate=sample_rate)
    detector = StreamingVoiceInput(
        fmt,
        frame_ms=frame_ms,
        vad_config=vad_config or V07_VAD_CONFIG,
    )
    events = detector.feed(bytes(pcm))
    events.extend(detector.finish())
    return list(events)


def vad_summary(events: Sequence[VadEvent]) -> Dict[str, object]:
    starts = [e for e in events if e.type == "speech_start"]
    ends = [e for e in events if e.type == "speech_end"]
    rejected = [e for e in events if e.type == "noise_rejected"]
    return {
        "speech_start_count": len(starts),
        "speech_end_count": len(ends),
        "noise_rejected_count": len(rejected),
        "first_speech_start_ms": round(starts[0].end_ms, 3) if starts else None,
        "speech_start_times_ms": [round(e.end_ms, 3) for e in starts],
        "noise_rejected_reasons": [e.reason for e in rejected],
    }


def _energy(samples: Sequence[float]) -> float:
    return sum(v * v for v in samples)


def _rms(samples: Sequence[float]) -> float:
    if not samples:
        return 0.0
    return math.sqrt(_energy(samples) / len(samples))


def _correlation(a: Sequence[float], b: Sequence[float]) -> float:
    n = min(len(a), len(b))
    if n <= 1:
        return 0.0
    ax = a[:n]
    by = b[:n]
    mean_a = sum(ax) / n
    mean_b = sum(by) / n
    cov = sum((ax[i] - mean_a) * (by[i] - mean_b) for i in range(n))
    va = sum((v - mean_a) ** 2 for v in ax)
    vb = sum((v - mean_b) ** 2 for v in by)
    if va <= 1e-20 or vb <= 1e-20:
        return 0.0
    return cov / math.sqrt(va * vb)


def _db_ratio(numerator: float, denominator: float) -> float:
    return 10.0 * math.log10((numerator + 1e-12) / (denominator + 1e-12))


def _processor_summary(diag: Dict[str, object]) -> Dict[str, object]:
    keys = (
        "frame_clock_frames",
        "generation",
        "adapted_blocks",
        "frozen_blocks",
        "missing_reference_frames",
        "reset_count",
        "undo_count",
        "converged",
        "filter_taps",
        "max_supported_echo_path_ms",
    )
    return {key: diag.get(key) for key in keys}


# --------------------------------------------------------------------- scenarios
ECHO_ONLY_ROWS: Tuple[Dict[str, object], ...] = (
    {
        "name": "typical_fractional_multipath",
        "typical": True,
        "delay_ms": 11.3,
        "gain": 0.45,
        "taps": ((0.0, 1.0), (6.7, 0.12)),
        "noise_amp": 0.003,
        "seed": 2,
    },
    {
        "name": "typical_short_delay_high_gain",
        "typical": True,
        "delay_ms": 3.7,
        "gain": 0.60,
        "taps": ((0.0, 1.0),),
        "noise_amp": 0.006,
        "seed": 3,
    },
    {
        "name": "typical_long_fractional_multipath",
        "typical": True,
        "delay_ms": 27.4,
        "gain": 0.30,
        "taps": ((0.0, 1.0), (8.3, 0.18)),
        "noise_amp": 0.002,
        "seed": 4,
    },
    {
        "name": "typical_noisy_multipath",
        "typical": True,
        "delay_ms": 19.6,
        "gain": 0.50,
        "taps": ((0.0, 1.0), (4.1, 0.20), (9.7, 0.08)),
        "noise_amp": 0.008,
        "seed": 5,
    },
    {
        "name": "noisy_low_gain_stress",
        "typical": False,
        "delay_ms": 0.6,
        "gain": 0.25,
        "taps": ((0.0, 1.0),),
        "noise_amp": 0.012,
        "seed": 6,
    },
)


def _channel_report(row: Dict[str, object]) -> Dict[str, object]:
    return {
        "delay_ms": row["delay_ms"],
        "gain": row["gain"],
        "taps": [[offset, weight] for offset, weight in row["taps"]],
        "noise_amp": row["noise_amp"],
        "seed": row["seed"],
    }


def evaluate_echo_only(
    remote_pcm: bytes,
    row: Dict[str, object],
) -> Dict[str, object]:
    ref_samples = pcm_to_float_samples(remote_pcm)
    echo = apply_echo_channel(
        remote_pcm,
        delay_ms=float(row["delay_ms"]),
        gain=float(row["gain"]),
        taps=row["taps"],
        noise_amp=float(row["noise_amp"]),
        seed=int(row["seed"]),
    )
    mic_pcm = float_samples_to_pcm(echo)
    processed_pcm, diag = _process_frames(mic_pcm, remote_pcm, enabled=True)
    mic_samples = pcm_to_float_samples(mic_pcm)
    out_samples = pcm_to_float_samples(processed_pcm)
    raw_events = vad_events_for_pcm(mic_pcm)
    proc_events = vad_events_for_pcm(processed_pcm)
    raw_summary = vad_summary(raw_events)
    proc_summary = vad_summary(proc_events)
    mic_energy = _energy(mic_samples)
    proc_energy = _energy(out_samples)
    return {
        "name": row["name"],
        "typical": bool(row["typical"]),
        "channel": _channel_report(row),
        "sample_rate": SAMPLE_RATE,
        "total_samples": len(mic_samples),
        "analysis_window": {
            "start_sample": 0,
            "end_sample": len(mic_samples),
            "samples": len(mic_samples),
            "basis": "full echo-only mixture",
        },
        "unprocessed_energy": round(mic_energy, 8),
        "processed_energy": round(proc_energy, 8),
        "unprocessed_rms": round(_rms(mic_samples), 8),
        "processed_rms": round(_rms(out_samples), 8),
        "erle_db": round(_db_ratio(mic_energy, proc_energy), 3),
        "vad": {"unprocessed": raw_summary, "processed": proc_summary},
        "unprocessed_false_barge_trigger": raw_summary["speech_start_count"] > 0,
        "processed_false_barge_trigger": proc_summary["speech_start_count"] > 0,
        "processor": _processor_summary(diag),
    }


def _make_near_end(near_pcm: bytes, *, onset_ms: float, duration_ms: float) -> bytes:
    samples = pcm_to_float_samples(near_pcm)
    onset = int(round(onset_ms * SAMPLE_RATE / 1000.0))
    end = min(len(samples), onset + int(round(duration_ms * SAMPLE_RATE / 1000.0)))
    out = bytearray(len(near_pcm))
    chunk = struct.pack("<%dh" % (end - onset), *[
        int(round(max(-1.0, min(1.0, samples[i])) * 32768.0))
        for i in range(onset, end)
    ])
    out[onset * 2 : end * 2] = chunk
    return bytes(out)


def evaluate_double_talk(
    remote_pcm: bytes,
    near_pcm: bytes,
    row: Dict[str, object],
    *,
    near_onset_ms: float = 300.0,
    near_duration_ms: float = 300.0,
) -> Dict[str, object]:
    ref_samples = pcm_to_float_samples(remote_pcm)
    echo = apply_echo_channel(
        remote_pcm,
        delay_ms=float(row["delay_ms"]),
        gain=float(row["gain"]),
        taps=row["taps"],
        noise_amp=float(row["noise_amp"]),
        seed=int(row["seed"]),
    )
    near_window_pcm = _make_near_end(
        near_pcm, onset_ms=near_onset_ms, duration_ms=near_duration_ms
    )
    near_window = pcm_to_float_samples(near_window_pcm)
    mic = [echo[i] + near_window[i] for i in range(len(echo))]
    mic_pcm = float_samples_to_pcm(mic)
    processed_pcm, diag = _process_frames(mic_pcm, remote_pcm, enabled=True)
    processed_samples = pcm_to_float_samples(processed_pcm)
    mic_samples = pcm_to_float_samples(mic_pcm)
    raw_events = vad_events_for_pcm(mic_pcm)
    proc_events = vad_events_for_pcm(processed_pcm)
    raw_summary = vad_summary(raw_events)
    proc_summary = vad_summary(proc_events)
    onset_sample = int(round(near_onset_ms * SAMPLE_RATE / 1000.0))
    end_sample = min(
        len(mic_samples),
        onset_sample + int(round(near_duration_ms * SAMPLE_RATE / 1000.0)),
    )
    near_clean = near_window[onset_sample:end_sample]
    out_win = processed_samples[onset_sample:end_sample]
    near_energy = _energy(near_clean)
    out_energy = _energy(out_win)
    projection = (
        sum(x * y for x, y in zip(out_win, near_clean)) / near_energy
        if near_energy > 1e-12
        else 0.0
    )
    raw_first = raw_summary["first_speech_start_ms"]
    proc_first = proc_summary["first_speech_start_ms"]
    latency = (
        round(float(proc_first) - near_onset_ms, 3)
        if proc_first is not None
        else None
    )
    return {
        "name": row["name"],
        "typical": bool(row["typical"]),
        "channel": _channel_report(row),
        "sample_rate": SAMPLE_RATE,
        "total_samples": len(mic_samples),
        "near_end": {
            "onset_ms": near_onset_ms,
            "duration_ms": near_duration_ms,
            "samples": end_sample - onset_sample,
            "independent_broadband_seed": 9,
        },
        "doubletalk_window": {
            "start_sample": onset_sample,
            "end_sample": end_sample,
            "samples": end_sample - onset_sample,
            "start_ms": near_onset_ms,
            "end_ms": round(end_sample * 1000.0 / SAMPLE_RATE, 3),
            "basis": "synthetic near-end active window (evaluation-only truth)",
        },
        "unprocessed_energy": round(_energy(mic_samples), 8),
        "processed_energy": round(_energy(processed_samples), 8),
        "near_end_clean_energy": round(near_energy, 8),
        "processed_window_energy": round(out_energy, 8),
        "processed_to_near_energy_ratio": round(
            out_energy / (near_energy + 1e-12), 4
        ),
        "near_end_projection_gain_db": round(
            20.0 * math.log10(abs(projection) + 1e-12), 3
        ),
        "near_end_correlation": round(_correlation(out_win, near_clean), 4),
        "vad": {"unprocessed": raw_summary, "processed": proc_summary},
        "unprocessed_first_speech_start_ms": raw_first,
        "unprocessed_false_trigger_before_near_end": bool(
            raw_first is not None and float(raw_first) < near_onset_ms - 1e-6
        ),
        "processed_first_speech_start_ms": proc_first,
        "processed_confirmation_latency_ms": latency,
        "processed_detected_near_end": bool(
            proc_first is not None and float(proc_first) >= near_onset_ms - 1e-6
        ),
        "processed_false_trigger_before_near_end": bool(
            proc_first is not None and float(proc_first) < near_onset_ms - 1e-6
        ),
        "processor": _processor_summary(diag),
    }


def evaluate_near_end_only(near_pcm: bytes) -> Dict[str, object]:
    ref_pcm = silence_pcm16(len(near_pcm) // 2)
    processed_pcm, diag = _process_frames(near_pcm, ref_pcm, enabled=True)
    mic_samples = pcm_to_float_samples(near_pcm)
    out_samples = pcm_to_float_samples(processed_pcm)
    raw_summary = vad_summary(vad_events_for_pcm(near_pcm))
    proc_summary = vad_summary(vad_events_for_pcm(processed_pcm))
    mic_energy = _energy(mic_samples)
    out_energy = _energy(out_samples)
    retention = out_energy / (mic_energy + 1e-12)
    raw_first = raw_summary["first_speech_start_ms"]
    proc_first = proc_summary["first_speech_start_ms"]
    return {
        "name": "near_end_only_zero_reference",
        "sample_rate": SAMPLE_RATE,
        "total_samples": len(mic_samples),
        "analysis_window": {
            "start_sample": 0,
            "end_sample": len(mic_samples),
            "samples": len(mic_samples),
            "basis": "full near-end-only stream with finite all-zero reference",
        },
        "unprocessed_energy": round(mic_energy, 8),
        "processed_energy": round(out_energy, 8),
        "near_end_energy_retention_ratio": round(retention, 4),
        "near_end_retention_db": round(10.0 * math.log10(retention + 1e-12), 3),
        "near_end_correlation": round(_correlation(out_samples, mic_samples), 4),
        "vad": {"unprocessed": raw_summary, "processed": proc_summary},
        "unprocessed_first_speech_start_ms": raw_first,
        "processed_first_speech_start_ms": proc_first,
        "first_speech_start_latency_delta_ms": (
            round(float(proc_first) - float(raw_first), 3)
            if raw_first is not None and proc_first is not None
            else None
        ),
        "processed_detected_near_end": proc_summary["speech_start_count"] > 0,
        "processor": _processor_summary(diag),
    }


def evaluate_short_noise_burst(
    *,
    total_ms: int = 400,
    burst_ms: int = 20,
    burst_at_ms: int = 100,
) -> Dict[str, object]:
    total_frames = total_ms * SAMPLE_RATE // 1000
    ref_pcm = silence_pcm16(total_frames)
    burst_frames = burst_ms * SAMPLE_RATE // 1000
    burst = synthetic_voice_pcm(
        burst_frames, sample_rate=SAMPLE_RATE, seed=21, amp=0.8
    )
    mic = bytearray(total_frames * 2)
    start = burst_at_ms * SAMPLE_RATE // 1000
    mic[start * 2 : (start + burst_frames) * 2] = burst
    mic_pcm = bytes(mic)
    processed_pcm, diag = _process_frames(mic_pcm, ref_pcm, enabled=True)
    raw_summary = vad_summary(vad_events_for_pcm(mic_pcm))
    proc_summary = vad_summary(vad_events_for_pcm(processed_pcm))
    return {
        "name": "short_noise_burst_20ms",
        "sample_rate": SAMPLE_RATE,
        "total_samples": total_frames,
        "burst": {
            "start_ms": burst_at_ms,
            "duration_ms": burst_ms,
            "frames": burst_frames,
            "amp": 0.8,
        },
        "reference": "finite all-zero rendered frames",
        "vad": {"unprocessed": raw_summary, "processed": proc_summary},
        "unprocessed_speech_start_count": raw_summary["speech_start_count"],
        "processed_speech_start_count": proc_summary["speech_start_count"],
        "processed_noise_rejected_count": proc_summary["noise_rejected_count"],
        "processor": _processor_summary(diag),
    }


def evaluate_colored_leading_silence(
    *,
    frames: int = 14400,
) -> Dict[str, object]:
    """Deterministic leading-silence + colored-speech echo/double-talk regression."""

    remote = synthetic_colored_speech_pcm(frames)
    near = synthetic_voice_pcm(
        frames, sample_rate=SAMPLE_RATE, seed=9, amp=0.32, env_hz=(3.7, 5.9)
    )
    row = ECHO_ONLY_ROWS[0]
    echo_only = evaluate_echo_only(remote, row)
    double_talk = evaluate_double_talk(
        remote,
        near,
        row,
        near_onset_ms=300.0,
        near_duration_ms=300.0,
    )
    samples = pcm_to_float_samples(remote)
    lead_frames = 180 * SAMPLE_RATE // 1000
    lead_rms = _rms(samples[:lead_frames])
    zero_crossings = sum(
        1
        for i in range(1, len(samples))
        if (samples[i - 1] >= 0.0) != (samples[i] >= 0.0)
    )
    return {
        "name": "colored_leading_silence_0p9s",
        "sample_rate": SAMPLE_RATE,
        "samples": frames,
        "leading_silence_ms": 180.0,
        "leading_silence_rms": round(lead_rms, 8),
        "active_rms_after_onset": round(
            _rms(samples[lead_frames : lead_frames + 3600]), 6
        ),
        "zero_crossings": zero_crossings,
        "echo_only": echo_only,
        "double_talk": double_talk,
    }


def _matrix_gates(result: Dict[str, object]) -> List[str]:
    failed: List[str] = []
    echo_rows = result.get("echo_only", [])
    if not isinstance(echo_rows, list) or not echo_rows:
        failed.append("echo_only_missing")
        echo_rows = []
    for row in echo_rows:
        name = row["name"]
        typical = bool(row.get("typical"))
        if not row["unprocessed_false_barge_trigger"]:
            failed.append(f"echo_only.{name}.baseline_no_false_trigger")
        if row["processed_false_barge_trigger"]:
            failed.append(f"echo_only.{name}.processed_false_trigger")
        min_erle = 15.0 if typical else 12.0
        if float(row["erle_db"]) < min_erle:
            failed.append(f"echo_only.{name}.erle_below_{min_erle:g}dB")
    if not any(bool(r.get("typical")) for r in echo_rows):
        failed.append("echo_only_no_typical_row")

    dt_rows = result.get("double_talk", [])
    if not isinstance(dt_rows, list) or not dt_rows:
        failed.append("double_talk_missing")
        dt_rows = []
    for row in dt_rows:
        name = row["name"]
        if not row["unprocessed_false_trigger_before_near_end"]:
            failed.append(f"double_talk.{name}.baseline_false_trigger_missing")
        if row["processed_false_trigger_before_near_end"]:
            failed.append(f"double_talk.{name}.processed_false_before_near_end")
        if not row["processed_detected_near_end"]:
            failed.append(f"double_talk.{name}.near_end_not_detected")
        latency = row.get("processed_confirmation_latency_ms")
        if latency is None or not (0.0 <= float(latency) <= 120.0):
            failed.append(f"double_talk.{name}.confirmation_latency_out_of_range")
        if float(row["near_end_correlation"]) < 0.85:
            failed.append(f"double_talk.{name}.near_end_correlation_low")
        if not (0.75 <= float(row["processed_to_near_energy_ratio"]) <= 1.30):
            failed.append(f"double_talk.{name}.near_end_energy_ratio_out_of_range")
        if not (-1.5 <= float(row["near_end_projection_gain_db"]) <= 1.5):
            failed.append(f"double_talk.{name}.near_end_gain_out_of_range")

    near = result.get("near_end_only")
    if not isinstance(near, dict):
        failed.append("near_end_only_missing")
    else:
        if not near.get("processed_detected_near_end"):
            failed.append("near_end_only.not_detected")
        if not near["vad"]["unprocessed"]["speech_start_count"]:
            failed.append("near_end_only.baseline_not_detected")
        if float(near["near_end_energy_retention_ratio"]) < 0.90:
            failed.append("near_end_only.energy_retention_low")
        if float(near["near_end_correlation"]) < 0.90:
            failed.append("near_end_only.correlation_low")
        delta = near.get("first_speech_start_latency_delta_ms")
        if delta is None or abs(float(delta)) > 20.0:
            failed.append("near_end_only.latency_delta_out_of_range")

    colored = result.get("colored_leading_silence")
    if not isinstance(colored, dict):
        failed.append("colored_leading_silence_missing")
    else:
        ce = colored.get("echo_only", {})
        cd = colored.get("double_talk", {})
        if not ce.get("unprocessed_false_barge_trigger"):
            failed.append("colored_speech.echo_baseline_no_false_trigger")
        if ce.get("processed_false_barge_trigger"):
            failed.append("colored_speech.echo_processed_false_trigger")
        if float(ce.get("erle_db", 0.0)) < 15.0:
            failed.append("colored_speech.echo_erle_below_15dB")
        if not cd.get("unprocessed_false_trigger_before_near_end"):
            failed.append("colored_speech.dt_baseline_no_false_trigger")
        if cd.get("processed_false_trigger_before_near_end"):
            failed.append("colored_speech.dt_processed_false_before_near")
        if not cd.get("processed_detected_near_end"):
            failed.append("colored_speech.dt_near_not_detected")
        clat = cd.get("processed_confirmation_latency_ms")
        if clat is None or not (0.0 <= float(clat) <= 120.0):
            failed.append("colored_speech.dt_latency_out_of_range")
        if float(cd.get("near_end_correlation", 0.0)) < 0.85:
            failed.append("colored_speech.dt_correlation_low")
        if not (0.75 <= float(cd.get("processed_to_near_energy_ratio", 0.0)) <= 1.30):
            failed.append("colored_speech.dt_energy_ratio_out_of_range")
        if not (-1.5 <= float(cd.get("near_end_projection_gain_db", 99.0)) <= 1.5):
            failed.append("colored_speech.dt_gain_out_of_range")

    short = result.get("short_noise")
    if not isinstance(short, dict):
        failed.append("short_noise_missing")
    else:
        if short.get("unprocessed_speech_start_count", 1) != 0:
            failed.append("short_noise.baseline_triggered")
        if short.get("processed_speech_start_count", 1) != 0:
            failed.append("short_noise.processed_triggered")
        if int(short.get("processed_noise_rejected_count", 0)) < 1:
            failed.append("short_noise.not_noise_rejected")
    return failed


def run_audio_matrix(
    remote_pcm: bytes,
    *,
    mode: str = "full_synthetic_matrix",
    source: str = "synthetic",
    compact: bool = False,
    remote_info: Optional[Dict[str, object]] = None,
) -> Dict[str, object]:
    """Compare unprocessed and processed microphone streams reproducibly."""

    if not isinstance(remote_pcm, (bytes, bytearray, memoryview)):
        raise TypeError("remote_pcm must be bytes-like")
    remote = bytes(remote_pcm)
    if len(remote) < FRAME_BYTES * 4 or len(remote) % 2 != 0:
        raise ValueError("remote_pcm too short or odd byte length")
    remote_samples = len(remote) // 2
    duration_ms = remote_samples * 1000.0 / SAMPLE_RATE
    near_full = synthetic_voice_pcm(
        remote_samples, sample_rate=SAMPLE_RATE, seed=9, amp=0.32, env_hz=(3.7, 5.9)
    )
    rows = list(ECHO_ONLY_ROWS)
    if compact:
        rows = [rows[0]]
    onset_ms = min(300.0, max(80.0, duration_ms * 0.375))
    duration_ms_near = min(300.0, max(80.0, duration_ms * 0.375))
    if onset_ms + duration_ms_near > duration_ms:
        onset_ms = max(80.0, duration_ms * 0.25)
        duration_ms_near = max(80.0, min(duration_ms * 0.375, duration_ms - onset_ms - 80.0))
    echo_results = [
        evaluate_echo_only(remote, row)
        for row in rows
    ]
    dt_results = [
        evaluate_double_talk(
            remote,
            near_full,
            row,
            near_onset_ms=onset_ms,
            near_duration_ms=duration_ms_near,
        )
        for row in rows
    ]
    near_results = evaluate_near_end_only(near_full)
    short_result = evaluate_short_noise_burst()
    result: Dict[str, object] = {
        "schema": "v07-audio-matrix-1",
        "mode": mode,
        "source": source,
        "sample_rate": SAMPLE_RATE,
        "frame_ms": 10,
        "vad": {
            "frame_ms": 20,
            "energy_threshold": V07_VAD_CONFIG.energy_threshold,
            "onset_frames": V07_VAD_CONFIG.onset_frames,
            "min_silence_ms": V07_VAD_CONFIG.min_silence_ms,
            "pre_roll_ms": V07_VAD_CONFIG.pre_roll_ms,
            "max_utterance_ms": V07_VAD_CONFIG.max_utterance_ms,
        },
        "remote": {
            "source": source,
            "sample_rate": SAMPLE_RATE,
            "frames": remote_samples,
            "duration_ms": round(duration_ms, 3),
            **({"wav": remote_info} if remote_info else {}),
        },
        "units": {
            "energy": "sum of squared normalized samples in [-1,1] over stated sample window",
            "rms": "sqrt(mean(sample^2)) normalized amplitude",
            "erle_db": "10*log10(unprocessed_mic_energy / processed_energy) over full echo-only window",
            "latency_ms": "processed first VAD speech_start end_ms minus synthetic near-end onset_ms",
            "correlation": "Pearson correlation between processed output and clean synthetic near-end over double-talk window",
            "projection_gain_db": "20*log10(abs(<processed,near_clean>/<near_clean,near_clean>)) over double-talk window",
        },
        "algorithm_inputs": (
            "only microphone PCM16LE frames and time-aligned rendered reference PCM16LE frames; "
            "channel parameters, clean near-end, onset labels, transcript text and truth are "
            "evaluation-only and never passed to the processor"
        ),
        "echo_only": echo_results,
        "double_talk": dt_results,
        "near_end_only": near_results,
        "short_noise": short_result,
        "colored_leading_silence": evaluate_colored_leading_silence(),
    }
    failed = _matrix_gates(result)
    result["gates"] = {
        "passed": not failed,
        "failed": failed,
        "typical_rows": [r["name"] for r in rows if r["typical"]],
    }
    return result


def load_remote_wav_16k_readonly(
    input_wav: str,
    *,
    max_bytes: int = 8 * 1024 * 1024,
) -> Tuple[bytes, Dict[str, object]]:
    pcm24, wav_info = load_pcm16_wav_24k_readonly(input_wav, max_bytes=max_bytes)
    if (len(pcm24) // 2) % 3 != 0:
        raise InputWavError("input_length_invalid")
    pcm16 = resample_24k_to_16k(pcm24)
    info = dict(wav_info)
    info["resampled_sample_rate"] = SAMPLE_RATE
    info["resampled_frames"] = len(pcm16) // 2
    info["resampler"] = "existing_asr_probe_resample_24k_to_16k_lowpass_polyphase"
    return pcm16, info


__all__ = [
    "FMT16",
    "V07_VAD_CONFIG",
    "ECHO_ONLY_ROWS",
    "silence_pcm16",
    "synthetic_voice_pcm",
    "synthetic_colored_speech_pcm",
    "pcm_to_float_samples",
    "float_samples_to_pcm",
    "SyntheticEchoChannel",
    "apply_echo_channel",
    "vad_events_for_pcm",
    "vad_summary",
    "evaluate_echo_only",
    "evaluate_double_talk",
    "evaluate_near_end_only",
    "evaluate_short_noise_burst",
    "evaluate_colored_leading_silence",
    "run_audio_matrix",
    "load_remote_wav_16k_readonly",
]
