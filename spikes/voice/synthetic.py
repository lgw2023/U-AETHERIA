"""Deterministic synthetic PCM16LE mono audio for offline V01 runs."""

from __future__ import annotations

import hashlib
import math
import struct

DEFAULT_SAMPLE_RATE = 24000


def _frames(duration_ms: int, sample_rate: int) -> int:
    if duration_ms < 0:
        raise ValueError("duration_ms must be non-negative")
    return (sample_rate * duration_ms) // 1000


def tone_pcm(
    duration_ms: int,
    *,
    freq_hz: float = 440.0,
    amplitude: float = 0.35,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    phase: float = 0.0,
) -> bytes:
    """Return a sine tone as signed 16-bit little-endian mono PCM."""

    frames = _frames(duration_ms, sample_rate)
    if freq_hz <= 0:
        raise ValueError("freq_hz must be positive")
    if not (0.0 <= amplitude <= 1.0):
        raise ValueError("amplitude must be within [0, 1]")
    out = bytearray()
    two_pi = 2.0 * math.pi
    for index in range(frames):
        value = amplitude * math.sin(two_pi * freq_hz * index / sample_rate + phase)
        sample = int(round(max(-1.0, min(1.0, value)) * 32767))
        out.extend(struct.pack("<h", sample))
    return bytes(out)


def silence_pcm(
    duration_ms: int, *, sample_rate: int = DEFAULT_SAMPLE_RATE
) -> bytes:
    """Return all-zero PCM16LE mono audio."""

    return bytes(_frames(duration_ms, sample_rate) * 2)


def synthetic_audio_for_text(
    text: str, *, sample_rate: int = DEFAULT_SAMPLE_RATE
) -> bytes:
    """Deterministic speech-like burst whose length/energy derive from text.

    This is intentionally synthetic (no TTS, no model): a hash-selected pitch
    with a slow amplitude envelope so the lip-sync timeline shows non-constant
    energy. Duration is 80..320 ms depending on text length.
    """

    if not isinstance(text, str) or not text:
        raise ValueError("text must be a non-empty string")
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    freq_hz = 180.0 + (int.from_bytes(digest[:2], "big") % 420)
    duration_ms = min(320, max(80, 40 + 20 * len(text)))
    frames = _frames(duration_ms, sample_rate)
    out = bytearray()
    two_pi = 2.0 * math.pi
    for index in range(frames):
        t = index / sample_rate
        envelope = 0.55 + 0.45 * math.sin(two_pi * 4.0 * t)
        value = 0.34 * envelope * math.sin(two_pi * freq_hz * t)
        sample = int(round(max(-1.0, min(1.0, value)) * 32767))
        out.extend(struct.pack("<h", sample))
    return bytes(out)


def split_pcm(pcm: bytes, chunk_bytes: int) -> list[bytes]:
    """Split bytes into fixed-size chunks (last chunk may be shorter)."""

    if chunk_bytes <= 0:
        raise ValueError("chunk_bytes must be positive")
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise TypeError("pcm must be bytes-like")
    data = bytes(pcm)
    return [data[i : i + chunk_bytes] for i in range(0, len(data), chunk_bytes)]
