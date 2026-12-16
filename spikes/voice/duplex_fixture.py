"""Deterministic offline echo/barge fixture helpers for V10 tests and demo.

This module is evaluation-only synthetic signal plumbing. It never touches the
network, devices, credentials, or real recordings, and it is not part of the
runtime's reference path. A fixture precomputes caller-supplied microphone
frames from a known planned rendered-output timeline plus an independent
near-end stream through V07's causal synthetic channel; the V10 runtime still
captures and resamples its own actual rendered reference independently.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from asr_probe import resample_24k_to_16k
from duplex_voice import (
    V10_INPUT_TICK_BYTES,
    V10_OUTPUT_TICK_BYTES,
    V10_TICK_MS,
)
from echo_eval import (
    SyntheticEchoChannel,
    float_samples_to_pcm,
    pcm_to_float_samples,
)

SAMPLE_RATE_16K = 16000
SAMPLE_RATE_24K = 24000
TICK_BYTES_16K = V10_INPUT_TICK_BYTES  # 320
TICK_BYTES_24K = V10_OUTPUT_TICK_BYTES  # 480
_ZERO_16K = b"\x00\x00" * (TICK_BYTES_16K // 2)
_ZERO_24K = b"\x00\x00" * (TICK_BYTES_24K // 2)


def make_default_echo_channel(*, seed: int = 2) -> SyntheticEchoChannel:
    """Return the deterministic V07-style delayed attenuated echo channel."""

    return SyntheticEchoChannel(
        sample_rate=SAMPLE_RATE_16K,
        delay_ms=11.3,
        gain=0.45,
        taps=((0.0, 1.0), (6.7, 0.12)),
        noise_amp=0.003,
        seed=seed,
    )


def plan_rendered_24k_ticks(
    source_pcm_24k: bytes,
    *,
    total_ticks: int,
    pause_ticks: Sequence[int] = (),
    stop_tick: Optional[int] = None,
    start_tick: int = 0,
) -> List[bytes]:
    """Plan exact 10 ms rendered 24 kHz tick blocks for a source timeline.

    During non-paused ticks the source is consumed sequentially in whole
    frames up to 480 bytes; a short final block is zero-filled to 480 bytes.
    Paused ticks consume no source and render full silence. ``stop_tick``
    models an already-interrupted turn whose remaining queued source is no
    longer rendered (from ``stop_tick`` onward all ticks are silence).
    """

    if not isinstance(source_pcm_24k, (bytes, bytearray, memoryview)):
        raise TypeError("source_pcm_24k must be bytes-like")
    source = bytes(source_pcm_24k)
    if len(source) % 2 != 0:
        raise ValueError("source_pcm_24k must contain whole PCM16LE samples")
    if not isinstance(total_ticks, int) or isinstance(total_ticks, bool) or total_ticks < 0:
        raise ValueError("total_ticks must be a non-negative integer")
    if not isinstance(start_tick, int) or isinstance(start_tick, bool) or not (0 <= start_tick <= total_ticks):
        raise ValueError("start_tick out of range")
    if stop_tick is None:
        stop = total_ticks
    elif not isinstance(stop_tick, int) or isinstance(stop_tick, bool) or not (0 <= stop_tick <= total_ticks):
        raise ValueError("stop_tick out of range")
    else:
        stop = stop_tick
    paused: set[int] = set()
    for tick in pause_ticks:
        if not isinstance(tick, int) or isinstance(tick, bool) or not (0 <= tick < total_ticks):
            raise ValueError("pause tick out of range")
        paused.add(tick)

    ticks: List[bytes] = []
    cursor = 0
    for tick in range(total_ticks):
        if tick < start_tick or tick >= stop or tick in paused:
            ticks.append(_ZERO_24K)
            continue
        take = min(TICK_BYTES_24K, len(source) - cursor)
        if take < 0:
            take = 0
        if take % 2 != 0:
            raise ValueError("source frame alignment error")
        block = source[cursor : cursor + take]
        cursor += take
        if len(block) < TICK_BYTES_24K:
            block += b"\x00" * (TICK_BYTES_24K - len(block))
        ticks.append(block)
    return ticks


def place_16k_pcm_ticks(
    total_ticks: int,
    pcm_16k: bytes,
    *,
    start_tick: int,
    duration_ticks: Optional[int] = None,
) -> List[bytes]:
    """Place a 16 kHz near-end stream into an exact 10 ms tick timeline."""

    if not isinstance(total_ticks, int) or isinstance(total_ticks, bool) or total_ticks < 0:
        raise ValueError("total_ticks must be a non-negative integer")
    if not isinstance(start_tick, int) or isinstance(start_tick, bool) or not (0 <= start_tick <= total_ticks):
        raise ValueError("start_tick out of range")
    if not isinstance(pcm_16k, (bytes, bytearray, memoryview)):
        raise TypeError("pcm_16k must be bytes-like")
    pcm = bytes(pcm_16k)
    if len(pcm) % 2 != 0:
        raise ValueError("pcm_16k must contain whole PCM16LE samples")
    if duration_ticks is None:
        duration = (len(pcm) + TICK_BYTES_16K - 1) // TICK_BYTES_16K
    elif not isinstance(duration_ticks, int) or isinstance(duration_ticks, bool) or duration_ticks < 0:
        raise ValueError("duration_ticks must be a non-negative integer")
    else:
        duration = duration_ticks
    if len(pcm) > duration * TICK_BYTES_16K:
        raise ValueError("near-end PCM exceeds duration")
    if start_tick + duration > total_ticks:
        raise ValueError("near-end placement exceeds total ticks")
    padded = pcm + b"\x00" * (duration * TICK_BYTES_16K - len(pcm))
    if len(padded) < duration * TICK_BYTES_16K:
        raise ValueError("near-end PCM exceeds duration")
    padded = padded[: duration * TICK_BYTES_16K]
    ticks: List[bytes] = [_ZERO_16K] * total_ticks
    for offset in range(duration):
        tick = start_tick + offset
        ticks[tick] = padded[
            offset * TICK_BYTES_16K : (offset + 1) * TICK_BYTES_16K
        ]
    return ticks


class OfflineDuplexFixture:
    """Precompute deterministic microphone/mixed PCM frames for V10 steps.

    ``rendered_24k_ticks`` is the known planned actual rendered-output
    timeline (including pause/underrun/partial-tail silence fill).
    ``near_end_16k_ticks`` is an independent caller-provided near-end stream.
    When ``channel`` is given, each tick's planned rendered reference is
    resampled 24k->16k and passed through the causal synthetic echo channel,
    then mixed with the matching near-end frame. With ``channel=None`` the
    microphone frame is simply the near-end frame (no echo path).
    """

    def __init__(
        self,
        *,
        rendered_24k_ticks: Sequence[bytes],
        near_end_16k_ticks: Optional[Sequence[bytes]] = None,
        channel: Optional[SyntheticEchoChannel] = None,
    ) -> None:
        rendered = [bytes(block) for block in rendered_24k_ticks]
        total_ticks = len(rendered)
        if total_ticks == 0:
            raise ValueError("at least one rendered tick is required")
        for block in rendered:
            if len(block) != TICK_BYTES_24K:
                raise ValueError("each rendered 24 kHz tick must be 480 bytes")
        if near_end_16k_ticks is None:
            near = [_ZERO_16K] * total_ticks
        else:
            near = [bytes(frame) for frame in near_end_16k_ticks]
            if len(near) != total_ticks:
                raise ValueError("near-end tick count must match rendered ticks")
            for frame in near:
                if len(frame) != TICK_BYTES_16K:
                    raise ValueError("each near-end 16 kHz tick must be 320 bytes")

        mic_ticks: List[bytes] = []
        for index in range(total_ticks):
            echo_samples: List[float] = []
            if channel is not None:
                reference16 = resample_24k_to_16k(rendered[index])
                if len(reference16) != TICK_BYTES_16K:
                    raise ValueError("reference tick resample size mismatch")
                echo_samples = channel.process(
                    pcm_to_float_samples(reference16)
                )
            if not echo_samples:
                mic_ticks.append(near[index])
                continue
            near_samples = pcm_to_float_samples(near[index])
            if len(echo_samples) != len(near_samples):
                raise ValueError("echo/near-end sample count mismatch")
            mixed = [
                echo_value + near_value
                for echo_value, near_value in zip(echo_samples, near_samples)
            ]
            mic_ticks.append(float_samples_to_pcm(mixed))
        self._mic_ticks: Tuple[bytes, ...] = tuple(mic_ticks)
        self.total_ticks = total_ticks
        self.duration_ms = total_ticks * V10_TICK_MS

    @property
    def mic_ticks(self) -> Tuple[bytes, ...]:
        return self._mic_ticks


__all__ = [
    "TICK_BYTES_16K",
    "TICK_BYTES_24K",
    "make_default_echo_channel",
    "plan_rendered_24k_ticks",
    "place_16k_pcm_ticks",
    "OfflineDuplexFixture",
]
