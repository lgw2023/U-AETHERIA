"""Offline PCM16LE input framing and configurable energy VAD (V03).

This module is deliberately simple and honest: it does not perform noise
suppression, echo cancellation, neural VAD, or speech recognition. It consumes
externally supplied synthetic or captured PCM16LE mono bytes, frames samples
exactly, and detects speech-like energy regions with deterministic rules.

Supported input formats: mono PCM16LE at 8000/16000/24000/48000 Hz (16 kHz is
covered explicitly). Arbitrary byte chunking is accepted; odd bytes are stitched
across chunks. At finish(), complete trailing samples that do not fill a whole
frame are emitted as one final short (non-padded) frame, and a single leftover
incomplete sample byte is discarded and counted. Feeding after finish() raises
AudioInputClosedError.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math
from typing import Deque, List, Optional, Tuple, Union

from voice_engine import PcmFormat, pcm_rms_and_openness

SUPPORTED_INPUT_SAMPLE_RATES = frozenset({8000, 16000, 24000, 48000})


class AudioInputError(ValueError):
    """Base error for invalid input format/configuration/data."""


class AudioFormatError(AudioInputError):
    """Unsupported PCM format or frame configuration."""


class AudioInputClosedError(RuntimeError):
    """Raised when audio is fed to a finished/closed input stream."""


def _validate_audio_config(pcm_format: PcmFormat, frame_ms: int) -> int:
    if not isinstance(pcm_format, PcmFormat):
        raise AudioFormatError("pcm_format must be a PcmFormat")
    if pcm_format.sample_rate not in SUPPORTED_INPUT_SAMPLE_RATES:
        raise AudioFormatError(
            "unsupported input sample rate; expected 8000/16000/24000/48000 Hz mono PCM16LE"
        )
    if pcm_format.channels != 1 or pcm_format.sample_width != 2:
        raise AudioFormatError("input must be mono PCM16LE (channels=1, sample_width=2)")
    if not isinstance(frame_ms, int) or isinstance(frame_ms, bool) or frame_ms <= 0:
        raise AudioFormatError("frame_ms must be a positive integer")
    if (pcm_format.sample_rate * frame_ms) % 1000 != 0:
        raise AudioFormatError("sample_rate * frame_ms must be a whole number of samples")
    frame_samples = (pcm_format.sample_rate * frame_ms) // 1000
    if frame_samples <= 0:
        raise AudioFormatError("frame_ms is too small for the sample rate")
    return frame_samples


@dataclass(frozen=True)
class AudioFrame:
    """One deterministic PCM frame with sample-accurate stream position."""

    index: int
    pcm: bytes
    start_sample: int
    end_sample: int
    start_ms: float
    end_ms: float
    partial: bool
    rms: float
    sample_rate: int

    @property
    def sample_count(self) -> int:
        return self.end_sample - self.start_sample


@dataclass(frozen=True)
class FramerFinishReport:
    frames: Tuple[AudioFrame, ...]
    partial_frame_emitted: bool
    dropped_incomplete_bytes: int
    total_samples: int
    total_frames: int


class Pcm16Framer:
    """Arbitrary-chunk PCM16LE mono byte stream -> sample-accurate frames."""

    def __init__(self, pcm_format: PcmFormat, frame_ms: int = 20) -> None:
        self._format = pcm_format
        self._frame_ms = frame_ms
        self._frame_samples = _validate_audio_config(pcm_format, frame_ms)
        self._frame_bytes = self._frame_samples * pcm_format.frame_size
        self._carry_byte = b""
        self._buffer = bytearray()
        self._next_index = 0
        self._next_sample = 0
        self._total_samples = 0
        self._total_frames = 0
        self._closed = False
        self._last_report: Optional[FramerFinishReport] = None

    @property
    def format(self) -> PcmFormat:
        return self._format

    @property
    def frame_ms(self) -> int:
        return self._frame_ms

    @property
    def frame_samples(self) -> int:
        return self._frame_samples

    @property
    def frame_bytes(self) -> int:
        return self._frame_bytes

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def total_samples(self) -> int:
        return self._total_samples

    @property
    def total_frames(self) -> int:
        return self._total_frames

    @property
    def pending_bytes(self) -> int:
        return len(self._carry_byte) + len(self._buffer)

    @property
    def finish_report(self) -> Optional[FramerFinishReport]:
        return self._last_report

    @property
    def dropped_incomplete_bytes(self) -> int:
        if self._last_report is None:
            return 0
        return self._last_report.dropped_incomplete_bytes

    def _emit(self, pcm: bytes, partial: bool) -> AudioFrame:
        sample_count = len(pcm) // self._format.frame_size
        start_sample = self._next_sample
        end_sample = start_sample + sample_count
        start_ms = start_sample * 1000.0 / self._format.sample_rate
        end_ms = end_sample * 1000.0 / self._format.sample_rate
        rms, _ = pcm_rms_and_openness(pcm)
        frame = AudioFrame(
            index=self._next_index,
            pcm=pcm,
            start_sample=start_sample,
            end_sample=end_sample,
            start_ms=start_ms,
            end_ms=end_ms,
            partial=partial,
            rms=rms,
            sample_rate=self._format.sample_rate,
        )
        self._next_index += 1
        self._next_sample = end_sample
        self._total_samples = end_sample
        self._total_frames += 1
        return frame

    def feed(self, data: bytes) -> List[AudioFrame]:
        if self._closed:
            raise AudioInputClosedError("audio input is already finished")
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise TypeError("PCM chunk must be bytes-like")
        raw = bytes(data)
        if not raw:
            return []
        combined = self._carry_byte + raw
        if len(combined) % 2:
            self._carry_byte = combined[-1:]
            combined = combined[:-1]
        else:
            self._carry_byte = b""
        self._buffer.extend(combined)
        frames: List[AudioFrame] = []
        while len(self._buffer) >= self._frame_bytes:
            pcm = bytes(self._buffer[: self._frame_bytes])
            del self._buffer[: self._frame_bytes]
            frames.append(self._emit(pcm, partial=False))
        return frames

    def finish(self) -> FramerFinishReport:
        if self._closed:
            return FramerFinishReport(
                frames=(),
                partial_frame_emitted=False,
                dropped_incomplete_bytes=0,
                total_samples=self._total_samples,
                total_frames=self._total_frames,
            )
        self._closed = True
        dropped = len(self._carry_byte)
        self._carry_byte = b""
        frames: List[AudioFrame] = []
        if len(self._buffer) >= self._format.frame_size:
            pcm = bytes(self._buffer)
            self._buffer.clear()
            frames.append(self._emit(pcm, partial=True))
        else:
            self._buffer.clear()
        report = FramerFinishReport(
            frames=tuple(frames),
            partial_frame_emitted=bool(frames),
            dropped_incomplete_bytes=dropped,
            total_samples=self._total_samples,
            total_frames=self._total_frames,
        )
        self._last_report = report
        return report

    def discard(self) -> None:
        """Drop buffered bytes and close without emitting residual frames."""

        self._carry_byte = b""
        self._buffer.clear()
        self._closed = True

    def discard_pending(self) -> int:
        """Drop not-yet-framed bytes at a turn boundary without closing.

        Whole frames already emitted keep their sample positions; the next
        frame starts at the next sample index after those frames.
        """

        dropped = len(self._carry_byte) + len(self._buffer)
        self._carry_byte = b""
        self._buffer.clear()
        return dropped


@dataclass(frozen=True)
class VadConfig:
    """Configurable energy VAD parameters (all durations in milliseconds)."""

    energy_threshold: float = 0.02
    onset_frames: int = 2
    min_silence_ms: int = 200
    pre_roll_ms: int = 120
    max_utterance_ms: int = 15_000

    def __post_init__(self) -> None:
        if (
            not isinstance(self.energy_threshold, (int, float))
            or isinstance(self.energy_threshold, bool)
            or not math.isfinite(float(self.energy_threshold))
            or not (0.0 <= float(self.energy_threshold) <= 1.0)
        ):
            raise AudioInputError("energy_threshold must be a finite number in [0, 1]")
        if (
            not isinstance(self.onset_frames, int)
            or isinstance(self.onset_frames, bool)
            or self.onset_frames < 1
        ):
            raise AudioInputError("onset_frames must be a positive integer")
        if (
            not isinstance(self.min_silence_ms, int)
            or isinstance(self.min_silence_ms, bool)
            or self.min_silence_ms <= 0
        ):
            raise AudioInputError("min_silence_ms must be a positive integer")
        if (
            not isinstance(self.pre_roll_ms, int)
            or isinstance(self.pre_roll_ms, bool)
            or self.pre_roll_ms < 0
        ):
            raise AudioInputError("pre_roll_ms must be a non-negative integer")
        if (
            not isinstance(self.max_utterance_ms, int)
            or isinstance(self.max_utterance_ms, bool)
            or self.max_utterance_ms <= 0
        ):
            raise AudioInputError("max_utterance_ms must be a positive integer")


@dataclass(frozen=True)
class VadUtterance:
    """Finalized speech region ready for ASR input."""

    utterance_id: int
    format: PcmFormat
    pcm: bytes
    start_sample: int
    end_sample: int
    start_ms: float
    end_ms: float
    reason: str
    pre_roll_ms: float
    input_generation: int = 1

    @property
    def sample_count(self) -> int:
        return self.end_sample - self.start_sample


@dataclass(frozen=True)
class VadEvent:
    """Explicit VAD event (speech_start / speech_end / noise_rejected)."""

    type: str
    utterance_id: Optional[int]
    input_generation: int
    sample_rate: int
    start_sample: int
    end_sample: int
    start_ms: float
    end_ms: float
    reason: Optional[str] = None
    utterance: Optional[VadUtterance] = None
    pre_roll_ms: Optional[float] = None


@dataclass(frozen=True)
class SpeechAudioChunk:
    """PCM committed to an active utterance, emitted in exact stream order.

    ``initial`` marks the pre-roll + onset-confirmation commit at speech_start;
    later commits are newly confirmed speech (including any pending short-pause
    silence immediately before it). Trailing silence is not committed until it
    becomes an internal pause, and is dropped if the utterance ends.
    """

    utterance_id: int
    input_generation: int
    sample_rate: int
    pcm: bytes
    start_sample: int
    end_sample: int
    start_ms: float
    end_ms: float
    initial: bool = False


VadUpdate = Union[VadEvent, SpeechAudioChunk]


@dataclass
class _ActiveUtterance:
    utterance_id: int
    frames: List[AudioFrame]
    start_sample: int
    trigger_start_sample: int
    pre_roll_ms: float
    last_speech_end_sample: int
    trailing_silence_frames: List[AudioFrame] = field(default_factory=list)
    trailing_silence_samples: int = 0


class EnergyVad:
    """Deterministic energy VAD over AudioFrame sequences."""

    def __init__(
        self,
        pcm_format: PcmFormat,
        frame_ms: int = 20,
        config: Optional[VadConfig] = None,
        *,
        input_generation: int = 1,
    ) -> None:
        self._format = pcm_format
        self._frame_ms = frame_ms
        self._frame_samples = _validate_audio_config(pcm_format, frame_ms)
        if not isinstance(input_generation, int) or isinstance(input_generation, bool):
            raise AudioInputError("input_generation must be an integer")
        self._input_generation = input_generation
        self._config = config if config is not None else VadConfig()
        if not isinstance(self._config, VadConfig):
            raise TypeError("config must be a VadConfig")
        self._threshold = float(self._config.energy_threshold)
        self._onset_frames = self._config.onset_frames
        self._min_silence_samples = max(
            1, (pcm_format.sample_rate * self._config.min_silence_ms) // 1000
        )
        self._pre_roll_frames = (
            (pcm_format.sample_rate * self._config.pre_roll_ms)
            // (1000 * self._frame_samples)
        )
        self._max_samples = max(
            1, (pcm_format.sample_rate * self._config.max_utterance_ms) // 1000
        )
        self._history: Deque[AudioFrame] = deque(maxlen=self._pre_roll_frames)
        self._candidate: List[AudioFrame] = []
        self._active: Optional[_ActiveUtterance] = None
        self._next_utterance_id = 1
        self._utterance_count = 0
        self._rejected_noise_count = 0
        self._finished = False

    @property
    def config(self) -> VadConfig:
        return self._config

    @property
    def input_generation(self) -> int:
        return self._input_generation

    @property
    def utterance_count(self) -> int:
        return self._utterance_count

    @property
    def rejected_noise_count(self) -> int:
        return self._rejected_noise_count

    @property
    def buffered_frames(self) -> int:
        active = len(self._active.frames) if self._active is not None else 0
        return active + len(self._candidate) + len(self._history)

    def _ms(self, sample: int) -> float:
        return sample * 1000.0 / self._format.sample_rate

    def _event(
        self,
        event_type: str,
        start_sample: int,
        end_sample: int,
        *,
        utterance_id: Optional[int] = None,
        reason: Optional[str] = None,
        utterance: Optional[VadUtterance] = None,
        pre_roll_ms: Optional[float] = None,
    ) -> VadEvent:
        return VadEvent(
            type=event_type,
            utterance_id=utterance_id,
            input_generation=self._input_generation,
            sample_rate=self._format.sample_rate,
            start_sample=start_sample,
            end_sample=end_sample,
            start_ms=self._ms(start_sample),
            end_ms=self._ms(end_sample),
            reason=reason,
            utterance=utterance,
            pre_roll_ms=pre_roll_ms,
        )

    def _noise_event(self, frames: List[AudioFrame], reason: str) -> VadEvent:
        self._rejected_noise_count += 1
        return self._event(
            "noise_rejected",
            frames[0].start_sample,
            frames[-1].end_sample,
            reason=reason,
        )

    def _audio_chunk(
        self,
        utterance_id: int,
        frames: List[AudioFrame],
        *,
        initial: bool,
    ) -> SpeechAudioChunk:
        start_sample = frames[0].start_sample
        end_sample = frames[-1].end_sample
        return SpeechAudioChunk(
            utterance_id=utterance_id,
            input_generation=self._input_generation,
            sample_rate=self._format.sample_rate,
            pcm=b"".join(f.pcm for f in frames),
            start_sample=start_sample,
            end_sample=end_sample,
            start_ms=self._ms(start_sample),
            end_ms=self._ms(end_sample),
            initial=initial,
        )

    def _new_active(
        self,
        frames: List[AudioFrame],
        trigger_start_sample: int,
        pre_roll_ms: float,
    ) -> Tuple[_ActiveUtterance, VadEvent, SpeechAudioChunk]:
        utterance_id = self._next_utterance_id
        self._next_utterance_id += 1
        start_sample = frames[0].start_sample
        end_sample = frames[-1].end_sample
        active = _ActiveUtterance(
            utterance_id=utterance_id,
            frames=list(frames),
            start_sample=start_sample,
            trigger_start_sample=trigger_start_sample,
            pre_roll_ms=pre_roll_ms,
            last_speech_end_sample=end_sample,
        )
        event = self._event(
            "speech_start",
            start_sample,
            end_sample,
            utterance_id=utterance_id,
            pre_roll_ms=pre_roll_ms,
        )
        chunk = self._audio_chunk(utterance_id, frames, initial=True)
        return active, event, chunk

    def _finalize_active(self, reason: str) -> List[VadEvent]:
        active = self._active
        if active is None:
            return []
        end_sample = active.last_speech_end_sample
        frames = [f for f in active.frames if f.start_sample < end_sample]
        pcm = b"".join(f.pcm for f in frames)
        start_sample = active.start_sample
        utterance = VadUtterance(
            utterance_id=active.utterance_id,
            format=self._format,
            pcm=pcm,
            start_sample=start_sample,
            end_sample=end_sample,
            start_ms=self._ms(start_sample),
            end_ms=self._ms(end_sample),
            reason=reason,
            pre_roll_ms=active.pre_roll_ms,
            input_generation=self._input_generation,
        )
        event = self._event(
            "speech_end",
            start_sample,
            end_sample,
            utterance_id=active.utterance_id,
            reason=reason,
            utterance=utterance,
            pre_roll_ms=active.pre_roll_ms,
        )
        trailing = list(active.trailing_silence_frames)
        self._active = None
        self._candidate = []
        self._utterance_count += 1
        if reason == "silence" and self._pre_roll_frames > 0:
            keep = trailing[-self._pre_roll_frames :]
            self._history = deque(keep, maxlen=self._pre_roll_frames)
        else:
            self._history = deque(maxlen=self._pre_roll_frames)
        return [event]

    def _process_active(self, frame: AudioFrame, speech: bool) -> List[VadUpdate]:
        active = self._active
        assert active is not None
        updates: List[VadUpdate] = []
        if frame.end_sample - active.trigger_start_sample > self._max_samples:
            updates.extend(self._finalize_active("max_duration"))
            if speech:
                active, start_event, chunk = self._new_active(
                    [frame], frame.start_sample, 0.0
                )
                self._active = active
                updates.append(start_event)
                updates.append(chunk)
            else:
                self._history.append(frame)
            return updates
        active.frames.append(frame)
        if speech:
            pending = active.trailing_silence_frames
            commit_frames = list(pending) + [frame] if pending else [frame]
            active.trailing_silence_frames.clear()
            active.trailing_silence_samples = 0
            active.last_speech_end_sample = frame.end_sample
            updates.append(
                self._audio_chunk(active.utterance_id, commit_frames, initial=False)
            )
        else:
            active.trailing_silence_frames.append(frame)
            active.trailing_silence_samples += frame.sample_count
            if active.trailing_silence_samples >= self._min_silence_samples:
                updates.extend(self._finalize_active("silence"))
        return updates

    def process_frame_updates(self, frame: AudioFrame) -> List[VadUpdate]:
        if self._finished:
            raise AudioInputClosedError("VAD is already finished")
        if not isinstance(frame, AudioFrame):
            raise TypeError("frame must be an AudioFrame")
        if frame.sample_rate != self._format.sample_rate:
            raise AudioFormatError("frame sample rate does not match VAD format")
        if frame.sample_count <= 0:
            return []
        if len(frame.pcm) != frame.sample_count * self._format.frame_size:
            raise AudioFormatError("frame PCM length does not match its sample range")
        speech = frame.rms >= self._threshold
        if self._active is not None:
            return self._process_active(frame, speech)
        updates: List[VadUpdate] = []
        if not speech:
            if self._candidate:
                candidate = self._candidate
                self._candidate = []
                for item in candidate:
                    self._history.append(item)
                self._history.append(frame)
                updates.append(self._noise_event(candidate, "onset_not_confirmed"))
            else:
                self._history.append(frame)
            return updates
        self._candidate.append(frame)
        if len(self._candidate) >= self._onset_frames:
            candidate = list(self._candidate)
            frames = list(self._history) + candidate
            pre_roll_ms = (
                (candidate[0].start_sample - frames[0].start_sample)
                * 1000.0
                / self._format.sample_rate
            )
            active, start_event, chunk = self._new_active(
                frames, candidate[0].start_sample, pre_roll_ms
            )
            active.last_speech_end_sample = frame.end_sample
            self._active = active
            self._candidate = []
            self._history.clear()
            updates.append(start_event)
            updates.append(chunk)
        return updates

    def process_frame(self, frame: AudioFrame) -> List[VadEvent]:
        return [
            update
            for update in self.process_frame_updates(frame)
            if isinstance(update, VadEvent)
        ]

    def begin_new_turn(self) -> List[VadEvent]:
        """Clear unconfirmed old-turn state and finish any active utterance.

        An active confirmed utterance ends at its last speech frame with reason
        ``turn_change``; pending trailing silence is dropped. Unconfirmed
        candidates become a ``noise_rejected`` event with reason
        ``turn_change``; pre-roll history is cleared. No committed speech audio
        is duplicated or moved into the next turn.
        """

        if self._finished:
            return []
        events: List[VadEvent] = []
        if self._active is not None:
            events.extend(self._finalize_active("turn_change"))
        if self._candidate:
            candidate = self._candidate
            self._candidate = []
            events.append(self._noise_event(candidate, "turn_change"))
        self._candidate = []
        self._history.clear()
        return events

    def finish(self) -> List[VadEvent]:
        if self._finished:
            return []
        self._finished = True
        events: List[VadEvent] = []
        if self._active is not None:
            events.extend(self._finalize_active("input_end"))
        if self._candidate:
            candidate = self._candidate
            self._candidate = []
            events.append(self._noise_event(candidate, "input_end"))
        self._history.clear()
        return events

    def abort(self) -> None:
        """Discard buffered state and finish without emitting events."""

        self._active = None
        self._candidate = []
        self._history.clear()
        self._finished = True


class StreamingVoiceInput:
    """Arbitrary-chunk PCM16LE input -> sample-accurate frames -> VAD events."""

    def __init__(
        self,
        pcm_format: PcmFormat,
        *,
        frame_ms: int = 20,
        vad_config: Optional[VadConfig] = None,
        input_generation: int = 1,
    ) -> None:
        _validate_audio_config(pcm_format, frame_ms)
        self._format = pcm_format
        self._frame_ms = frame_ms
        self._framer = Pcm16Framer(pcm_format, frame_ms)
        self._vad = EnergyVad(
            pcm_format,
            frame_ms,
            vad_config,
            input_generation=input_generation,
        )
        self._closed = False
        self._finish_report: Optional[FramerFinishReport] = None

    @property
    def format(self) -> PcmFormat:
        return self._format

    @property
    def frame_ms(self) -> int:
        return self._frame_ms

    @property
    def input_generation(self) -> int:
        return self._vad.input_generation

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def total_samples(self) -> int:
        return self._framer.total_samples

    @property
    def total_frames(self) -> int:
        return self._framer.total_frames

    @property
    def dropped_incomplete_bytes(self) -> int:
        if self._finish_report is None:
            return 0
        return self._finish_report.dropped_incomplete_bytes

    @property
    def finish_report(self) -> Optional[FramerFinishReport]:
        return self._finish_report

    @property
    def buffered_frames(self) -> int:
        return self._vad.buffered_frames

    def feed_updates(self, pcm: bytes) -> List[VadUpdate]:
        if self._closed:
            raise AudioInputClosedError("voice input is already finished")
        frames = self._framer.feed(pcm)
        updates: List[VadUpdate] = []
        for frame in frames:
            updates.extend(self._vad.process_frame_updates(frame))
        return updates

    def feed(self, pcm: bytes) -> List[VadEvent]:
        return [
            update
            for update in self.feed_updates(pcm)
            if isinstance(update, VadEvent)
        ]

    def finish_updates(self) -> List[VadUpdate]:
        if self._closed:
            return []
        self._closed = True
        report = self._framer.finish()
        self._finish_report = report
        updates: List[VadUpdate] = []
        for frame in report.frames:
            updates.extend(self._vad.process_frame_updates(frame))
        updates.extend(self._vad.finish())
        return updates

    def finish(self) -> List[VadEvent]:
        return [
            update
            for update in self.finish_updates()
            if isinstance(update, VadEvent)
        ]

    def begin_new_turn(self) -> List[VadEvent]:
        if self._closed:
            return []
        self._framer.discard_pending()
        return self._vad.begin_new_turn()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._framer.discard()
        self._vad.abort()
