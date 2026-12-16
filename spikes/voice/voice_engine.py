"""Offline-testable streaming voice playback engine (V01 fixed + V02 incremental).

The engine consumes already-decided upstream turn/segment text and explicit
controls. It does not perform dialogue, emotion, persona, policy, segmentation,
or model/voice selection. Those decisions belong to A. This module owns only:

* strict segment ordering and early first-chunk playback,
* V01 fixed ``start_turn`` plus V02 incremental ``open_turn`` /
  ``append_segment`` / ``end_input`` input,
* interrupt / cancel / supersession semantics,
* configurable deterministic wait/stall timeouts and backlog bounds,
* stale transport-event rejection using an internal playback generation id,
* deterministic silent-clock PCM block consumption,
* playback receipts and an RMS-based lip-sync timeline.

Standard library only. No network, microphone, or audio device access here.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
import math
import struct
from typing import Callable, Deque, List, Optional, Sequence, Set, Tuple, Union

TERMINAL_STATES = frozenset({"completed", "interrupted", "cancelled", "failed"})
DEFAULT_SAMPLE_RATE = 24000


class EngineError(RuntimeError):
    """Base error for engine boundary failures."""


class EngineClosedError(EngineError):
    """Raised when an operation requires an open engine."""


class EngineReentrancyError(EngineError):
    """Raised when a mutating API is invoked from inside an engine callback.

    Receipt and lip-sync callbacks are observational. Scheduling follow-up
    work (starting/stopping/advancing the engine) must happen after the
    callback returns to the caller that invoked the engine API.
    """


class IncrementalStreamError(EngineError, ValueError):
    """Invalid incremental control; the active turn is left untouched."""


class StalePlaybackError(IncrementalStreamError):
    """Incremental control referenced an old/terminal playback generation."""


@dataclass(frozen=True)
class PcmFormat:
    """PCM format supported by V01. PCM16 little-endian mono only."""

    sample_rate: int = DEFAULT_SAMPLE_RATE
    channels: int = 1
    sample_width: int = 2

    def __post_init__(self) -> None:
        for name in ("sample_rate", "channels", "sample_width"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if self.channels != 1:
            raise ValueError("V01 supports mono PCM only (channels=1)")
        if self.sample_width != 2:
            raise ValueError("V01 supports 16-bit PCM only (sample_width=2)")

    @property
    def frame_size(self) -> int:
        return self.channels * self.sample_width

    def frames_for_ms(self, ms: int) -> int:
        return (self.sample_rate * ms) // 1000

    def frames_to_ms(self, frames: int) -> float:
        return frames * 1000.0 / self.sample_rate

    def bytes_for_frames(self, frames: int) -> int:
        return frames * self.frame_size


@dataclass(frozen=True)
class SegmentSpec:
    """One upstream-provided text segment. No text is added or rewritten."""

    seq: int
    text: str
    segment_id: Optional[str] = None


@dataclass(frozen=True)
class SynthesisRequest:
    """Transport-facing turn request. Credentials are deliberately absent.

    ``incremental=False`` is the V01 fixed-turn contract: ``segments`` is the
    complete sealed input. ``incremental=True`` opens an unsealed input stream
    whose segments arrive through ``transport.append_segment``/``end_input``.
    """

    playback_id: int
    turn_id: str
    segments: Tuple[SegmentSpec, ...]
    pcm_format: PcmFormat
    incremental: bool = False


@dataclass(frozen=True)
class TransportEvent:
    """Event emitted by a transport/protocol adapter into the engine.

    type:
      * "audio": pcm bytes for one segment (may arrive out of order)
      * "end":   no more audio for one segment
      * "error": fatal transport/synthesis error
    """

    type: str
    playback_id: int
    seq: Optional[int] = None
    pcm: bytes = b""
    code: Optional[str] = None
    message: str = ""


@dataclass(frozen=True)
class PlaybackHandle:
    playback_id: int
    turn_id: str


@dataclass(frozen=True)
class SegmentReceipt:
    """Segment-level playback receipt snapshot.

    ``received_*`` counts bytes delivered by the transport. ``consumed_*``
    counts bytes actually consumed by the audio output boundary. Receiving all
    audio (``received_complete``) is intentionally separate from playback
    completion (``playback_complete`` / terminal state ``completed``).
    """

    playback_id: int
    turn_id: str
    seq: int
    segment_id: str
    state: str
    terminal: bool
    received_bytes: int
    received_frames: int
    received_complete: bool
    consumed_bytes: int
    consumed_frames: int
    position_ms: float
    received_ms: float
    playback_complete: bool
    reason: Optional[str] = None


@dataclass(frozen=True)
class TurnReceipt:
    """Unique terminal receipt for one turn."""

    playback_id: int
    turn_id: str
    state: str
    terminal: bool
    segment_states: Tuple[str, ...]
    received_bytes: int
    consumed_bytes: int
    consumed_frames: int
    position_ms: float
    reason: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None


@dataclass(frozen=True)
class LipSyncCue:
    """Mouth-open approximation derived from consumed PCM energy.

    Units and semantics:
      * start_ms/end_ms: integer milliseconds on the deterministic playback
        clock. "audio" cues cover [start_ms, end_ms); "reset" cues are a
        point at start_ms == end_ms.
      * rms: full-scale normalized RMS in [0, 1] of the consumed PCM16LE block
        (1.0 == 32768 LSB RMS).
      * openness: rms * openness_gain, clamped to [0, 1]. It is an energy
        approximation, not phoneme/viseme ground truth.
      * kind:
          - "audio": a consumed PCM block (silent PCM yields openness == 0),
          - "underrun": an active playback tick with no PCM available, or a
            zero-length point when a segment completes in an unsealed
            incremental turn that is waiting for further input,
          - "reset": mouth forced closed on terminal stop/interrupt/cancel/fail.
    """

    playback_id: int
    turn_id: str
    seq: Optional[int]
    kind: str
    start_ms: int
    end_ms: int
    openness: float
    rms: float
    reason: Optional[str] = None


@dataclass(frozen=True)
class ConsumedAudio:
    playback_id: int
    seq: int
    pcm: bytes
    frames: int
    clock_start_ms: int
    clock_end_ms: int


class AudioOutput(ABC):
    """Replaceable audio output boundary.

    V01's deterministic sink is silent and clock-driven; a future real output
    can implement the same enqueue/advance/flush boundary and consume blocks.
    """

    @property
    @abstractmethod
    def format(self) -> PcmFormat:
        raise NotImplementedError

    @property
    @abstractmethod
    def now_ms(self) -> int:
        raise NotImplementedError

    @abstractmethod
    def enqueue(self, playback_id: int, seq: int, pcm: bytes) -> None:
        raise NotImplementedError

    @abstractmethod
    def advance(self, ms: int) -> List[ConsumedAudio]:
        raise NotImplementedError

    @abstractmethod
    def flush(self) -> int:
        """Drop queued audio immediately and return discarded byte count."""
        raise NotImplementedError

    @abstractmethod
    def pending_bytes(
        self, playback_id: Optional[int] = None, seq: Optional[int] = None
    ) -> int:
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError


class PlaybackTransport(ABC):
    """Replaceable synthesis/streaming transport boundary."""

    @abstractmethod
    def start(
        self,
        request: SynthesisRequest,
        emit: Callable[[TransportEvent], None],
        *,
        credential: Optional[str] = None,
    ) -> None:
        raise NotImplementedError

    def poll(self) -> None:
        """Allow transports to deliver ready events (default no-op)."""
        return None

    @abstractmethod
    def stop(self, playback_id: int, reason: str) -> None:
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError

    @property
    def supports_incremental(self) -> bool:
        """Whether append_segment/end_input are implemented by this transport."""

        return (
            type(self).append_segment is not PlaybackTransport.append_segment
            and type(self).end_input is not PlaybackTransport.end_input
        )

    def append_segment(self, playback_id: int, segment: SegmentSpec) -> None:
        raise NotImplementedError("transport does not support incremental input")

    def end_input(self, playback_id: int) -> None:
        raise NotImplementedError("transport does not support incremental input")


@dataclass
class _QueuedAudio:
    playback_id: int
    seq: int
    data: bytearray


class DeterministicSilentSink(AudioOutput):
    """Silent, deterministic, block-consuming audio output.

    No device is opened. ``advance(ms)`` moves a virtual clock by ``ms`` and
    consumes up to that tick's complete-frame byte budget. Consecutive queued
    chunks belonging to the head segment are coalesced on consumption, so ten
    1 ms chunks advanced by 10 ms yield the same bytes, elapsed time, and
    energy block as one 10 ms chunk. Bytes are really removed from the queue;
    energy and receipt counts come from the bytes returned by ``advance``.
    """

    def __init__(self, pcm_format: Optional[PcmFormat] = None) -> None:
        self._format = pcm_format or PcmFormat()
        self._now_ms = 0
        self._queue: Deque[_QueuedAudio] = deque()
        self._closed = False
        self._discarded_bytes_total = 0

    @property
    def format(self) -> PcmFormat:
        return self._format

    @property
    def now_ms(self) -> int:
        return self._now_ms

    @property
    def discarded_bytes_total(self) -> int:
        return self._discarded_bytes_total

    def enqueue(self, playback_id: int, seq: int, pcm: bytes) -> None:
        if self._closed:
            raise EngineError("audio output is closed")
        if not isinstance(playback_id, int) or not isinstance(seq, int):
            raise ValueError("playback_id and seq must be integers")
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise TypeError("pcm must be bytes-like")
        data = bytes(pcm)
        if not data:
            return
        # Keep enqueue granularity intact; advance() coalesces consecutive
        # chunks of the head segment within its frame budget.
        self._queue.append(_QueuedAudio(playback_id, seq, bytearray(data)))

    def advance(self, ms: int) -> List[ConsumedAudio]:
        if self._closed:
            raise EngineError("audio output is closed")
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        start_ms = self._now_ms
        self._now_ms += ms
        if ms == 0 or not self._queue:
            return []
        fmt = self._format
        budget_bytes = fmt.bytes_for_frames(fmt.frames_for_ms(ms))
        if budget_bytes < fmt.frame_size:
            return []
        head = self._queue[0]
        head_key = (head.playback_id, head.seq)
        # Coalesce consecutive chunks of the same segment at the queue front so
        # multiple small/odd-split chunks share this tick's frame budget and
        # produce one deterministic consumption block.
        while len(self._queue) > 1:
            nxt = self._queue[1]
            if (nxt.playback_id, nxt.seq) != head_key:
                break
            head.data.extend(nxt.data)
            del self._queue[1]
        want = min(len(head.data), budget_bytes)
        take = want - (want % fmt.frame_size)
        if take <= 0:
            return []
        pcm = bytes(head.data[:take])
        del head.data[:take]
        if not head.data:
            self._queue.popleft()
        frames = take // fmt.frame_size
        return [
            ConsumedAudio(
                playback_id=head.playback_id,
                seq=head.seq,
                pcm=pcm,
                frames=frames,
                clock_start_ms=start_ms,
                clock_end_ms=self._now_ms,
            )
        ]

    def flush(self) -> int:
        discarded = sum(len(item.data) for item in self._queue)
        self._queue.clear()
        self._discarded_bytes_total += discarded
        return discarded

    def pending_bytes(
        self, playback_id: Optional[int] = None, seq: Optional[int] = None
    ) -> int:
        total = 0
        for item in self._queue:
            if playback_id is not None and item.playback_id != playback_id:
                continue
            if seq is not None and item.seq != seq:
                continue
            total += len(item.data)
        return total

    def close(self) -> None:
        if self._closed:
            return
        self.flush()
        self._closed = True


def pcm_rms_and_openness(
    pcm: bytes, *, openness_gain: float = 1.0
) -> Tuple[float, float]:
    """Return (normalized full-scale RMS, mouth openness) for PCM16LE mono."""

    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise TypeError("pcm must be bytes-like")
    view = memoryview(pcm)
    sample_count = len(view) // 2
    if sample_count <= 0:
        return 0.0, 0.0
    total_squares = 0
    for (sample,) in struct.iter_unpack("<h", view[: sample_count * 2]):
        total_squares += sample * sample
    rms = math.sqrt(total_squares / sample_count) / 32768.0
    rms = min(1.0, max(0.0, rms))
    openness = min(1.0, max(0.0, rms * openness_gain))
    return rms, openness


@dataclass
class _SegmentState:
    spec: SegmentSpec
    state: str = "pending"
    terminal: bool = False
    terminal_emitted: bool = False
    playback_complete: bool = False
    received_bytes: int = 0
    received_end: bool = False
    consumed_bytes: int = 0
    consumed_frames: int = 0
    buffered: Deque[bytes] = field(default_factory=deque)
    buffered_bytes: int = 0
    reason: Optional[str] = None
    first_audio_wait_ms: int = 0
    stall_wait_ms: int = 0


@dataclass
class _ActiveTurn:
    playback_id: int
    turn_id: str
    segments: List[_SegmentState]
    current_seq: int = 0
    terminal: bool = False
    sealed: bool = True
    incremental: bool = False
    input_idle_wait_ms: int = 0
    text_bytes: int = 0
    segment_ids: Set[str] = field(default_factory=set)
    unplayed_audio_bytes: int = 0
    lip_binding_generation: Optional[int] = None


@dataclass(frozen=True)
class EngineDiagnostics:
    active: bool
    closed: bool
    playback_id: Optional[int]
    turn_id: Optional[str]
    current_seq: Optional[int]
    now_ms: int
    current_mouth: float
    engine_buffered_bytes: int
    sink_pending_bytes: int
    dropped_events: int
    discarded_bytes_total: int
    last_error_code: Optional[str]
    last_error_message: Optional[str]
    callback_errors: int
    transport_stop_errors: int
    sealed: Optional[bool] = None
    incremental: Optional[bool] = None
    segment_count: Optional[int] = None
    wait_phase: Optional[str] = None
    unplayed_audio_bytes: int = 0


def _validate_turn_input(
    turn_id: str, segments: Sequence[SegmentSpec]
) -> Tuple[SegmentSpec, ...]:
    if not isinstance(turn_id, str) or not turn_id:
        raise ValueError("turn_id must be a non-empty string")
    raw = list(segments)
    if not raw:
        raise ValueError("a turn requires at least one segment")
    normalized: List[SegmentSpec] = []
    seen_ids = set()
    for index, entry in enumerate(raw):
        if not isinstance(entry, SegmentSpec):
            raise TypeError("segments must be SegmentSpec instances")
        if (
            not isinstance(entry.seq, int)
            or isinstance(entry.seq, bool)
            or entry.seq != index
        ):
            raise ValueError(
                "segments must be supplied in contiguous seq order starting at 0"
            )
        if not isinstance(entry.text, str) or entry.text == "":
            raise ValueError("segment text must be a non-empty string")
        segment_id = entry.segment_id
        if segment_id is None:
            segment_id = f"seg-{entry.seq}"
        if not isinstance(segment_id, str) or not segment_id:
            raise ValueError("segment_id must be a non-empty string when supplied")
        if segment_id in seen_ids:
            raise ValueError("segment_id must be unique within a turn")
        seen_ids.add(segment_id)
        normalized.append(SegmentSpec(seq=entry.seq, text=entry.text, segment_id=segment_id))
    return tuple(normalized)


class PlaybackEngine:
    """Deterministic streaming playback state machine.

    Threading: V01 is single-threaded and event-driven. Transports deliver
    events through the callback passed to ``start`` or from ``poll`` during
    ``advance``. Callers must not invoke engine methods concurrently from
    multiple threads.
    """

    def __init__(
        self,
        transport: PlaybackTransport,
        sink: AudioOutput,
        *,
        block_ms: int = 10,
        openness_gain: float = 1.0,
        max_buffered_bytes_per_segment: int = 4 * 1024 * 1024,
        max_buffered_bytes_total: int = 16 * 1024 * 1024,
        input_idle_timeout_ms: Optional[int] = 10_000,
        first_audio_timeout_ms: Optional[int] = 10_000,
        stall_timeout_ms: Optional[int] = 10_000,
        max_incremental_segments: int = 256,
        max_incremental_text_bytes: int = 256 * 1024,
        on_segment_receipt: Optional[Callable[[SegmentReceipt], None]] = None,
        on_turn_receipt: Optional[Callable[[TurnReceipt], None]] = None,
        on_lipsync: Optional[Callable[[LipSyncCue], None]] = None,
        lip_sync_processor: Optional[object] = None,
        max_lipsync_history: Optional[int] = None,
        max_segment_receipts: Optional[int] = None,
        max_turn_receipts: Optional[int] = None,
    ) -> None:
        if not isinstance(block_ms, int) or isinstance(block_ms, bool) or block_ms <= 0:
            raise ValueError("block_ms must be a positive integer")
        pcm_format = sink.format
        if (pcm_format.sample_rate * block_ms) % 1000 != 0:
            raise ValueError("sample_rate * block_ms must be a whole number of frames")
        if not isinstance(openness_gain, (int, float)) or isinstance(openness_gain, bool):
            raise ValueError("openness_gain must be positive")
        if openness_gain <= 0:
            raise ValueError("openness_gain must be positive")
        if (
            not isinstance(max_buffered_bytes_per_segment, int)
            or isinstance(max_buffered_bytes_per_segment, bool)
            or max_buffered_bytes_per_segment <= 0
        ):
            raise ValueError("max_buffered_bytes_per_segment must be positive")
        if (
            not isinstance(max_buffered_bytes_total, int)
            or isinstance(max_buffered_bytes_total, bool)
            or max_buffered_bytes_total <= 0
        ):
            raise ValueError("max_buffered_bytes_total must be positive")
        for name, value in (
            ("input_idle_timeout_ms", input_idle_timeout_ms),
            ("first_audio_timeout_ms", first_audio_timeout_ms),
            ("stall_timeout_ms", stall_timeout_ms),
        ):
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool) or value <= 0
            ):
                raise ValueError(f"{name} must be a positive integer or None")
        for name, value in (
            ("max_incremental_segments", max_incremental_segments),
            ("max_incremental_text_bytes", max_incremental_text_bytes),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        for name, value in (
            ("max_lipsync_history", max_lipsync_history),
            ("max_segment_receipts", max_segment_receipts),
            ("max_turn_receipts", max_turn_receipts),
        ):
            if value is not None and (
                not isinstance(value, int) or isinstance(value, bool) or value <= 0
            ):
                raise ValueError(f"{name} must be a positive integer or None")
        if lip_sync_processor is not None and not callable(
            getattr(lip_sync_processor, "observe_cue", None)
        ):
            raise TypeError("lip_sync_processor must provide callable observe_cue")
        self._transport = transport
        self._sink = sink
        self._block_ms = block_ms
        self._openness_gain = float(openness_gain)
        self._max_buffered_bytes = max_buffered_bytes_per_segment
        self._max_buffered_bytes_total = max_buffered_bytes_total
        self._input_idle_timeout = input_idle_timeout_ms
        self._first_audio_timeout = first_audio_timeout_ms
        self._stall_timeout = stall_timeout_ms
        self._max_incremental_segments = max_incremental_segments
        self._max_incremental_text_bytes = max_incremental_text_bytes
        self._max_lipsync_history = max_lipsync_history
        self._max_segment_receipts = max_segment_receipts
        self._max_turn_receipts = max_turn_receipts
        self._on_segment_receipt = on_segment_receipt
        self._on_turn_receipt = on_turn_receipt
        self._on_lipsync = on_lipsync
        self._lip_sync_processor = lip_sync_processor

        self._next_playback_id = 1
        self._active: Optional[_ActiveTurn] = None
        self._closed = False
        self._current_mouth = 0.0
        self._dropped_events = 0
        self._discarded_bytes_total = 0
        self._last_error_code: Optional[str] = None
        self._last_error_message: Optional[str] = None
        self._callback_errors = 0
        self._callback_depth = 0
        self._transport_stop_errors = 0
        self._lipsync_history_truncated = 0
        self._segment_receipts_truncated = 0
        self._turn_receipts_truncated = 0
        self.segment_receipts: List[SegmentReceipt] = []
        self.turn_receipts: List[TurnReceipt] = []
        self.lipsync_timeline: List[LipSyncCue] = []

    # ------------------------------------------------------------------ public API
    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def now_ms(self) -> int:
        return self._sink.now_ms

    @property
    def current_mouth(self) -> float:
        return self._current_mouth

    @property
    def lipsync_history_truncated(self) -> int:
        return self._lipsync_history_truncated

    @property
    def segment_receipts_truncated(self) -> int:
        return self._segment_receipts_truncated

    @property
    def turn_receipts_truncated(self) -> int:
        return self._turn_receipts_truncated

    @staticmethod
    def _trim_bounded_history(items: List[object], limit: Optional[int]) -> int:
        if limit is None or len(items) <= limit:
            return 0
        excess = len(items) - limit
        del items[:excess]
        return excess

    @property
    def active_handle(self) -> Optional[PlaybackHandle]:
        if self._active is None:
            return None
        return PlaybackHandle(self._active.playback_id, self._active.turn_id)

    def start_turn(
        self,
        turn_id: str,
        segments: Sequence[SegmentSpec],
        *,
        transport_credential: Optional[str] = None,
    ) -> PlaybackHandle:
        """Start a turn, superseding any active turn immediately.

        The credential (if any) is forwarded once to the transport's ``start``
        call and is never stored in requests, receipts, diagnostics, or the
        engine. It is omitted from error text.
        """

        if self._closed:
            raise EngineClosedError("engine is closed")
        self._reject_callback_mutation("start_turn")
        normalized = _validate_turn_input(turn_id, segments)

        if self._active is not None:
            self._finalize_active("interrupted", "superseded")

        playback_id = self._next_playback_id
        self._next_playback_id += 1
        active = _ActiveTurn(
            playback_id=playback_id,
            turn_id=turn_id,
            segments=[_SegmentState(spec=spec) for spec in normalized],
            sealed=True,
            incremental=False,
            text_bytes=sum(len(spec.text.encode("utf-8")) for spec in normalized),
            segment_ids={spec.segment_id or f"seg-{spec.seq}" for spec in normalized},
        )
        self._active = active
        self._last_error_code = None
        self._last_error_message = None
        self._notify_lip_playback_started(active)
        request = SynthesisRequest(
            playback_id=playback_id,
            turn_id=turn_id,
            segments=normalized,
            pcm_format=self._sink.format,
        )
        try:
            self._transport.start(
                request, self._on_transport_event, credential=transport_credential
            )
        except Exception as exc:  # boundary failure becomes a terminal receipt
            message = self._sanitize_exception(exc, transport_credential)
            self._fail_active("transport_start_failed", message)
        return PlaybackHandle(playback_id, turn_id)

    def open_turn(
        self,
        turn_id: str,
        *,
        transport_credential: Optional[str] = None,
    ) -> PlaybackHandle:
        """Open an unsealed incremental turn by a unique playback generation.

        The returned handle identifies the generation for ``append_segment`` and
        ``end_input``. Opening a new turn supersedes any active V01/V02 turn
        with ``interrupted`` / ``superseded``. The transport must implement the
        incremental boundary (``supports_incremental``).
        """

        if self._closed:
            raise EngineClosedError("engine is closed")
        self._reject_callback_mutation("open_turn")
        if not isinstance(turn_id, str) or not turn_id:
            raise IncrementalStreamError("turn_id must be a non-empty string")
        if not bool(getattr(self._transport, "supports_incremental", False)):
            raise IncrementalStreamError(
                "transport does not support incremental input (append_segment/end_input)"
            )
        if self._active is not None:
            self._finalize_active("interrupted", "superseded")

        playback_id = self._next_playback_id
        self._next_playback_id += 1
        active = _ActiveTurn(
            playback_id=playback_id,
            turn_id=turn_id,
            segments=[],
            sealed=False,
            incremental=True,
        )
        self._active = active
        self._last_error_code = None
        self._last_error_message = None
        self._notify_lip_playback_started(active)
        request = SynthesisRequest(
            playback_id=playback_id,
            turn_id=turn_id,
            segments=(),
            pcm_format=self._sink.format,
            incremental=True,
        )
        try:
            self._transport.start(
                request, self._on_transport_event, credential=transport_credential
            )
        except Exception as exc:
            message = self._sanitize_exception(exc, transport_credential)
            self._fail_active("transport_start_failed", message)
        return PlaybackHandle(playback_id, turn_id)

    def append_segment(
        self,
        handle: Union[PlaybackHandle, int],
        seq: int,
        text: str,
        segment_id: Optional[str] = None,
    ) -> SegmentSpec:
        """Append the next upstream-finalized text segment to an open turn.

        The operation is generation-scoped: stale handles, wrong/duplicate seq,
        duplicate segment_id, appends after ``end_input`` and backlog-limit
        violations are rejected with ``IncrementalStreamError`` (stale handles
        use ``StalePlaybackError``) without mutating or harming the active turn.
        """

        if self._closed:
            raise EngineClosedError("engine is closed")
        self._reject_callback_mutation("append_segment")
        active = self._require_active_for_incremental(handle, "append_segment")
        if active.sealed:
            raise IncrementalStreamError("input is already sealed for this turn")
        expected_seq = len(active.segments)
        if not isinstance(seq, int) or isinstance(seq, bool) or seq != expected_seq:
            raise IncrementalStreamError(
                f"segment seq must be the next contiguous seq ({expected_seq})"
            )
        if not isinstance(text, str) or not text:
            raise IncrementalStreamError("segment text must be a non-empty string")
        resolved_id = segment_id
        if resolved_id is None:
            resolved_id = f"seg-{seq}"
        if not isinstance(resolved_id, str) or not resolved_id:
            raise IncrementalStreamError(
                "segment_id must be a non-empty string when supplied"
            )
        if resolved_id in active.segment_ids:
            raise IncrementalStreamError("segment_id must be unique within a turn")
        try:
            text_bytes = len(text.encode("utf-8"))
        except UnicodeEncodeError:
            raise IncrementalStreamError("segment text is not valid Unicode") from None
        if len(active.segments) >= self._max_incremental_segments:
            raise IncrementalStreamError(
                "incremental cumulative segment limit reached for this turn; "
                "end input and start a new turn"
            )
        if active.text_bytes + text_bytes > self._max_incremental_text_bytes:
            raise IncrementalStreamError(
                "incremental cumulative text limit reached for this turn; "
                "end input and start a new turn"
            )

        spec = SegmentSpec(seq=seq, text=text, segment_id=resolved_id)
        active.segments.append(_SegmentState(spec=spec))
        active.segment_ids.add(resolved_id)
        active.text_bytes += text_bytes
        active.input_idle_wait_ms = 0
        try:
            self._transport.append_segment(active.playback_id, spec)
        except Exception as exc:
            message = self._sanitize_exception(exc, None)
            self._fail_active("transport_append_failed", message)
            raise IncrementalStreamError(
                "transport failed to accept appended segment"
            ) from None
        return spec

    def end_input(self, handle: Union[PlaybackHandle, int]) -> bool:
        """Explicitly seal incremental input.

        Returns True on the first accepted seal and False if the active turn's
        input was already sealed (idempotent duplicate seal). Stale generations
        raise ``StalePlaybackError``. Sealing an empty incremental stream
        terminates it once with ``failed`` / ``empty_stream``. Sealing a turn
        whose already-appended segments finished playback completes it.
        """

        if self._closed:
            raise EngineClosedError("engine is closed")
        self._reject_callback_mutation("end_input")
        active = self._require_active_for_incremental(handle, "end_input")
        if active.sealed:
            return False
        active.sealed = True
        active.input_idle_wait_ms = 0
        try:
            self._transport.end_input(active.playback_id)
        except Exception as exc:
            message = self._sanitize_exception(exc, None)
            self._fail_active("transport_end_input_failed", message)
            raise IncrementalStreamError("transport failed to end input") from None
        if self._active is not active or active.terminal:
            return True
        if not active.segments:
            self._fail_active(
                "empty_stream", "incremental input sealed with no segments"
            )
            return True
        self._maybe_complete_current(active)
        return True

    def advance(self, ms: int) -> None:
        """Advance the silent clock and consume queued PCM block by block."""

        if self._closed:
            raise EngineClosedError("engine is closed")
        self._reject_callback_mutation("advance")
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        if ms == 0:
            if self._active is not None:
                self._poll_transport()
            return
        remaining = ms
        while remaining > 0:
            tick = self._block_ms if remaining > self._block_ms else remaining
            self._advance_tick(tick)
            remaining -= tick

    def interrupt(
        self,
        reason: str = "user_barge_in",
        *,
        playback_id: Optional[int] = None,
        turn_id: Optional[str] = None,
    ) -> bool:
        """Immediately stop the active turn with terminal state ``interrupted``.

        Optional playback_id/turn_id filters make stale control calls no-ops.
        """

        return self._terminate_control("interrupted", reason, playback_id, turn_id)

    def cancel(
        self,
        reason: str = "user_cancel",
        *,
        playback_id: Optional[int] = None,
        turn_id: Optional[str] = None,
    ) -> bool:
        """Actively cancel the active turn with terminal state ``cancelled``."""

        return self._terminate_control("cancelled", reason, playback_id, turn_id)

    def close(self) -> None:
        """Cancel any active turn and release transport/sink resources.

        The closed state is committed *before* terminal callbacks are invoked,
        so listeners cannot start a new turn that would remain active on a
        closed engine. ``close`` is idempotent once closed.
        """

        if self._closed:
            return
        self._reject_callback_mutation("close")
        self._closed = True
        if self._active is not None:
            self._finalize_active("cancelled", "engine_closed")
        try:
            self._transport.close()
        except Exception:
            self._transport_stop_errors += 1
        try:
            self._sink.close()
        except Exception:
            pass

    def diagnostics(self) -> EngineDiagnostics:
        active = self._active
        engine_buffered = 0
        if active is not None:
            engine_buffered = sum(seg.buffered_bytes for seg in active.segments)
        try:
            sink_pending = self._sink.pending_bytes()
        except Exception:
            sink_pending = 0
        return EngineDiagnostics(
            active=active is not None,
            closed=self._closed,
            playback_id=active.playback_id if active else None,
            turn_id=active.turn_id if active else None,
            current_seq=active.current_seq if active else None,
            now_ms=self._sink.now_ms,
            current_mouth=self._current_mouth,
            engine_buffered_bytes=engine_buffered,
            sink_pending_bytes=sink_pending,
            dropped_events=self._dropped_events,
            discarded_bytes_total=self._discarded_bytes_total,
            last_error_code=self._last_error_code,
            last_error_message=self._last_error_message,
            callback_errors=self._callback_errors,
            transport_stop_errors=self._transport_stop_errors,
            sealed=active.sealed if active else None,
            incremental=active.incremental if active else None,
            segment_count=len(active.segments) if active else None,
            wait_phase=(
                self._wait_phase(active) if active is not None else None
            ),
            unplayed_audio_bytes=active.unplayed_audio_bytes if active else 0,
        )

    # ------------------------------------------------------------------ controls
    def _terminate_control(
        self,
        state: str,
        reason: str,
        playback_id: Optional[int],
        turn_id: Optional[str],
    ) -> bool:
        if self._closed:
            return False
        operation = "interrupt" if state == "interrupted" else "cancel"
        self._reject_callback_mutation(operation)
        active = self._active
        if active is None:
            return False
        if playback_id is not None and playback_id != active.playback_id:
            return False
        if turn_id is not None and turn_id != active.turn_id:
            return False
        if not isinstance(reason, str) or not reason:
            reason = state
        self._finalize_active(state, reason)
        return True

    def _require_active_for_incremental(
        self, handle: Union[PlaybackHandle, int], operation: str
    ) -> _ActiveTurn:
        if isinstance(handle, PlaybackHandle):
            playback_id = handle.playback_id
            handle_turn_id: Optional[str] = handle.turn_id
        elif isinstance(handle, int) and not isinstance(handle, bool):
            playback_id = handle
            handle_turn_id = None
        else:
            raise IncrementalStreamError(
                "handle must be a PlaybackHandle or integer playback_id"
            )
        active = self._active
        if (
            active is None
            or active.terminal
            or active.playback_id != playback_id
            or not isinstance(active.playback_id, int)
            or (handle_turn_id is not None and handle_turn_id != active.turn_id)
        ):
            raise StalePlaybackError(
                f"{operation} rejected: playback generation {playback_id!r} is no longer active"
            )
        if not active.incremental:
            raise IncrementalStreamError(
                "turn was started with fixed segments and cannot be incrementally extended"
            )
        return active

    def _wait_phase(self, active: _ActiveTurn) -> str:
        if active.current_seq >= len(active.segments):
            return "awaiting_input" if not active.sealed else "finalizing"
        seg = active.segments[active.current_seq]
        if seg.received_end:
            return "draining"
        if seg.received_bytes == 0:
            return "awaiting_first_audio"
        # Only complete frames actually playable by the sink count as buffered
        # playback; an unconsumable 1-byte PCM16 tail is starvation, not
        # "playing", and matches stall-timeout accounting below.
        unplayed_current = seg.received_bytes - seg.consumed_bytes
        if unplayed_current >= self._sink.format.frame_size:
            return "playing"
        return "awaiting_continuation"

    # ------------------------------------------------------------------ transport events
    def _on_transport_event(self, event: TransportEvent) -> None:
        active = self._active
        if self._closed or active is None or active.terminal:
            self._dropped_events += 1
            return
        if not isinstance(event, TransportEvent):
            self._dropped_events += 1
            return
        if (
            not isinstance(event.playback_id, int)
            or isinstance(event.playback_id, bool)
            or event.playback_id != active.playback_id
        ):
            # Internal generation mismatch (including reused business ids).
            self._dropped_events += 1
            return
        if event.type == "audio":
            self._handle_audio(active, event)
        elif event.type == "end":
            self._handle_end(active, event)
        elif event.type == "error":
            self._handle_transport_error(active, event)
        else:
            self._fail_active(
                "protocol_error", f"unknown transport event type: {event.type!r}"[:300]
            )

    def _handle_audio(self, active: _ActiveTurn, event: TransportEvent) -> None:
        if self._active is not active or active.terminal:
            self._dropped_events += 1
            return
        seq = event.seq
        if not isinstance(seq, int) or isinstance(seq, bool) or not (0 <= seq < len(active.segments)):
            self._fail_active("protocol_error", "audio event has invalid segment seq")
            return
        if not isinstance(event.pcm, (bytes, bytearray, memoryview)):
            self._fail_active("protocol_error", "audio event pcm is not bytes-like")
            return
        pcm = bytes(event.pcm)
        if not pcm:
            return
        seg = active.segments[seq]
        if seg.terminal or seg.received_end:
            self._fail_active("chunk_after_end", "audio chunk arrived after segment end")
            return
        if seq < active.current_seq:
            self._fail_active("chunk_after_end", "audio chunk arrived for completed segment")
            return
        incoming = len(pcm)
        if active.unplayed_audio_bytes + incoming > self._max_buffered_bytes_total:
            self._fail_active(
                "buffer_limit_exceeded",
                "unplayed audio backlog limit exceeded",
            )
            return
        if seq == active.current_seq:
            try:
                self._sink.enqueue(active.playback_id, seq, pcm)
            except Exception as exc:
                self._fail_active(
                    "audio_output_error", self._sanitize_exception(exc, None)
                )
                return
            seg.received_bytes += incoming
            active.unplayed_audio_bytes += incoming
            seg.first_audio_wait_ms = 0
            seg.stall_wait_ms = 0
            seg.state = "playing" if seg.consumed_bytes > 0 else "buffered"
            self._emit_segment_receipt(active, seg, seg.state, terminal=False)
        else:
            if seg.buffered_bytes + incoming > self._max_buffered_bytes:
                self._fail_active(
                    "buffer_limit_exceeded",
                    "early-audio buffer limit exceeded",
                )
                return
            seg.buffered.append(pcm)
            seg.buffered_bytes += incoming
            seg.received_bytes += incoming
            active.unplayed_audio_bytes += incoming
            seg.first_audio_wait_ms = 0
            seg.stall_wait_ms = 0
            seg.state = "buffered"
            self._emit_segment_receipt(active, seg, seg.state, terminal=False)

    def _handle_end(self, active: _ActiveTurn, event: TransportEvent) -> None:
        if self._active is not active or active.terminal:
            self._dropped_events += 1
            return
        seq = event.seq
        if not isinstance(seq, int) or isinstance(seq, bool) or not (0 <= seq < len(active.segments)):
            self._fail_active("protocol_error", "end event has invalid segment seq")
            return
        seg = active.segments[seq]
        if seg.terminal or seg.received_end:
            self._fail_active("duplicate_end", "duplicate or late end event for segment")
            return
        if seq < active.current_seq:
            self._fail_active("duplicate_end", "end event arrived for completed segment")
            return
        frame_size = self._sink.format.frame_size
        if seg.received_bytes == 0:
            self._fail_active("empty_segment", f"segment {seq} ended without audio")
            return
        if seg.received_bytes % frame_size != 0:
            self._fail_active(
                "odd_pcm_byte_count",
                f"segment {seq} ended with a partial PCM frame",
            )
            return
        seg.received_end = True
        seg.first_audio_wait_ms = 0
        seg.stall_wait_ms = 0
        seg.state = "received"
        self._emit_segment_receipt(active, seg, "received", terminal=False)
        if self._active is not active or active.terminal:
            return
        if seq == active.current_seq:
            self._maybe_complete_current(active)

    def _handle_transport_error(self, active: _ActiveTurn, event: TransportEvent) -> None:
        if self._active is not active or active.terminal:
            self._dropped_events += 1
            return
        code = event.code if isinstance(event.code, str) and event.code else "transport_error"
        message = event.message if isinstance(event.message, str) else ""
        self._fail_active("transport_error", message[:300], error_code=code[:120])

    # ------------------------------------------------------------------ consumption
    def _poll_transport(self) -> None:
        if self._active is None or self._closed:
            return
        try:
            self._transport.poll()
        except Exception as exc:
            self._fail_active("transport_poll_failed", self._sanitize_exception(exc, None))

    def _advance_tick(self, tick_ms: int) -> None:
        seq_before_tick = (
            self._active.current_seq if self._active is not None else None
        )
        if self._active is not None:
            self._poll_transport()
        tick_start = self._sink.now_ms
        try:
            blocks = self._sink.advance(tick_ms)
        except Exception as exc:
            if self._active is not None:
                self._fail_active("audio_output_error", self._sanitize_exception(exc, None))
            return
        active = self._active
        if active is None:
            # Any blocks returned from a flushed/closed sink are stale by token;
            # no active turn means there is nothing to credit or emit.
            return
        tick_end = self._sink.now_ms
        consumed_any = False
        for block in blocks:
            if self._active is not active or active.terminal:
                break
            if block.playback_id != active.playback_id:
                self._dropped_events += 1
                continue
            if block.seq != active.current_seq:
                self._dropped_events += 1
                continue
            if not isinstance(block.pcm, (bytes, bytearray, memoryview)) or block.frames <= 0:
                self._fail_active("audio_output_error", "audio output returned an invalid block")
                return
            seg = active.segments[block.seq]
            if seg.terminal:
                self._dropped_events += 1
                continue
            pcm = bytes(block.pcm)
            frame_size = self._sink.format.frame_size
            if len(pcm) != block.frames * frame_size:
                self._fail_active(
                    "audio_output_error", "audio output returned an invalid block length"
                )
                return
            if len(pcm) > seg.received_bytes - seg.consumed_bytes:
                self._fail_active(
                    "audio_output_error", "audio output consumed more bytes than received"
                )
                return
            seg.consumed_bytes += len(pcm)
            seg.consumed_frames += block.frames
            active.unplayed_audio_bytes -= len(pcm)
            seg.state = "received" if seg.received_end else "playing"
            rms, openness = pcm_rms_and_openness(pcm, openness_gain=self._openness_gain)
            self._emit_lipsync(
                LipSyncCue(
                    playback_id=active.playback_id,
                    turn_id=active.turn_id,
                    seq=block.seq,
                    kind="audio",
                    start_ms=block.clock_start_ms,
                    end_ms=block.clock_end_ms,
                    openness=openness,
                    rms=rms,
                ),
                pcm=pcm,
                frames=block.frames,
                sample_rate=self._sink.format.sample_rate,
                binding_generation=active.lip_binding_generation,
            )
            self._emit_segment_receipt(active, seg, seg.state, terminal=False)
            consumed_any = True
            if self._active is active:
                self._maybe_complete_current(active)
        if self._active is active and not active.terminal:
            waiting_input = (
                not active.sealed
                and active.current_seq >= len(active.segments)
                and self._sink.pending_bytes() == 0
            )
            if not consumed_any:
                seq = (
                    active.current_seq
                    if active.current_seq < len(active.segments)
                    else None
                )
                self._emit_lipsync(
                    LipSyncCue(
                        playback_id=active.playback_id,
                        turn_id=active.turn_id,
                        seq=seq,
                        kind="underrun",
                        start_ms=tick_start,
                        end_ms=tick_end,
                        openness=0.0,
                        rms=0.0,
                    ),
                    binding_generation=active.lip_binding_generation,
                )
            elif waiting_input:
                # The just-consumed segment finished an unsealed turn: close the
                # mouth immediately while waiting for the next segment or seal.
                self._emit_lipsync(
                    LipSyncCue(
                        playback_id=active.playback_id,
                        turn_id=active.turn_id,
                        seq=None,
                        kind="underrun",
                        start_ms=tick_end,
                        end_ms=tick_end,
                        openness=0.0,
                        rms=0.0,
                    ),
                    binding_generation=active.lip_binding_generation,
                )
            phase_changed = active.current_seq != seq_before_tick
            self._check_timeouts(active, tick_ms, consumed_any, phase_changed)

    def _check_timeouts(
        self,
        active: _ActiveTurn,
        tick_ms: int,
        consumed_any: bool,
        phase_changed: bool,
    ) -> None:
        if self._active is not active or active.terminal:
            return
        if phase_changed:
            # A tick in which a segment completed/advanced is a transition
            # tick; do not charge its duration to the next waiting phase.
            return
        if active.current_seq < len(active.segments):
            seg = active.segments[active.current_seq]
            if seg.received_end:
                # Draining received audio; completion is driven by advance,
                # never failed by synthesis wait timeouts.
                return
            if seg.received_bytes == 0:
                if self._first_audio_timeout is not None:
                    seg.first_audio_wait_ms += tick_ms
                    if seg.first_audio_wait_ms >= self._first_audio_timeout:
                        self._fail_active(
                            "first_audio_timeout",
                            f"no audio received for segment {seg.spec.seq} within timeout",
                        )
                return
            if consumed_any:
                seg.stall_wait_ms = 0
                return
            unplayed_current = seg.received_bytes - seg.consumed_bytes
            if unplayed_current >= self._sink.format.frame_size:
                # At least one complete frame is still buffered and playable;
                # do not count drain time as stall.
                return
            if self._stall_timeout is not None:
                seg.stall_wait_ms += tick_ms
                if seg.stall_wait_ms >= self._stall_timeout:
                    self._fail_active(
                        "stall_timeout",
                        f"segment {seg.spec.seq} stalled without audio continuation",
                    )
            return
        if not active.sealed:
            if consumed_any or self._sink.pending_bytes() > 0:
                return
            if self._input_idle_timeout is not None:
                active.input_idle_wait_ms += tick_ms
                if active.input_idle_wait_ms >= self._input_idle_timeout:
                    self._fail_active(
                        "input_idle_timeout",
                        "incremental input idle: waiting for append_segment or end_input",
                    )

    def _maybe_complete_current(self, active: _ActiveTurn) -> None:
        if self._active is not active or active.terminal:
            return
        if active.current_seq >= len(active.segments):
            if active.sealed:
                self._finalize_active("completed", "completed")
            return
        seg = active.segments[active.current_seq]
        if not seg.received_end:
            return
        if seg.consumed_bytes != seg.received_bytes:
            return
        seg.terminal = True
        seg.playback_complete = True
        seg.state = "completed"
        seg.reason = None
        self._emit_segment_receipt(active, seg, "completed", terminal=True)
        if self._active is not active or active.terminal:
            return
        active.current_seq += 1
        if active.current_seq >= len(active.segments):
            if active.sealed:
                self._finalize_active("completed", "completed")
            return
        self._activate_current(active)

    def _activate_current(self, active: _ActiveTurn) -> None:
        if self._active is not active or active.terminal:
            return
        if active.current_seq >= len(active.segments):
            if active.sealed:
                self._finalize_active("completed", "completed")
            return
        seg = active.segments[active.current_seq]
        if seg.buffered_bytes > 0:
            chunks = list(seg.buffered)
            seg.buffered.clear()
            seg.buffered_bytes = 0
            for chunk in chunks:
                if self._active is not active or active.terminal:
                    return
                try:
                    self._sink.enqueue(active.playback_id, seg.spec.seq, chunk)
                except Exception as exc:
                    self._fail_active(
                        "audio_output_error", self._sanitize_exception(exc, None)
                    )
                    return

    # ------------------------------------------------------------------ receipts / lipsync
    def _emit_segment_receipt(
        self,
        active: _ActiveTurn,
        seg: _SegmentState,
        state: str,
        *,
        terminal: bool,
    ) -> None:
        if terminal and seg.terminal_emitted:
            return
        if not terminal and seg.terminal_emitted:
            return
        if terminal:
            seg.terminal_emitted = True
        fmt = self._sink.format
        received_frames = seg.received_bytes // fmt.frame_size
        receipt = SegmentReceipt(
            playback_id=active.playback_id,
            turn_id=active.turn_id,
            seq=seg.spec.seq,
            segment_id=seg.spec.segment_id or f"seg-{seg.spec.seq}",
            state=state,
            terminal=terminal,
            received_bytes=seg.received_bytes,
            received_frames=received_frames,
            received_complete=seg.received_end,
            consumed_bytes=seg.consumed_bytes,
            consumed_frames=seg.consumed_frames,
            position_ms=fmt.frames_to_ms(seg.consumed_frames),
            received_ms=fmt.frames_to_ms(received_frames),
            playback_complete=terminal and state == "completed",
            reason=seg.reason if terminal else None,
        )
        self.segment_receipts.append(receipt)
        self._segment_receipts_truncated += self._trim_bounded_history(
            self.segment_receipts, self._max_segment_receipts
        )
        self._invoke_callback(self._on_segment_receipt, receipt)

    def _emit_turn_receipt(self, receipt: TurnReceipt) -> None:
        self.turn_receipts.append(receipt)
        self._turn_receipts_truncated += self._trim_bounded_history(
            self.turn_receipts, self._max_turn_receipts
        )
        self._invoke_callback(self._on_turn_receipt, receipt)

    def _notify_lip_playback_started(self, active: _ActiveTurn) -> None:
        processor = self._lip_sync_processor
        if processor is None:
            return
        try:
            raw_clock = self._sink.now_ms
        except Exception:
            self._callback_errors += 1
            return
        if (
            not isinstance(raw_clock, (int, float))
            or isinstance(raw_clock, bool)
            or not math.isfinite(float(raw_clock))
            or float(raw_clock) < 0.0
        ):
            self._callback_errors += 1
            return
        hook = getattr(processor, "on_playback_started", None)
        if callable(hook):
            self._invoke_processor(
                active.playback_id, active.turn_id, raw_clock, hook=hook
            )
        if getattr(processor, "requires_binding_generation", False):
            try:
                token = getattr(processor, "binding_generation", None)
            except Exception:
                self._callback_errors += 1
                token = None
            if isinstance(token, int) and not isinstance(token, bool) and token > 0:
                active.lip_binding_generation = token
            else:
                active.lip_binding_generation = None

    def _invoke_processor(
        self,
        *args: object,
        hook: Callable,
        **kwargs: object,
    ) -> None:
        """Run a lip-processor hook inside engine callback reentrancy guard."""

        self._callback_depth += 1
        try:
            hook(*args, **kwargs)
        except Exception:
            self._callback_errors += 1
        finally:
            self._callback_depth -= 1

    @staticmethod
    def _valid_lipsync_clock(cue: LipSyncCue) -> bool:
        for value in (cue.start_ms, cue.end_ms):
            if (
                not isinstance(value, (int, float))
                or isinstance(value, bool)
                or not math.isfinite(float(value))
                or float(value) < 0.0
            ):
                return False
        return float(cue.end_ms) >= float(cue.start_ms)

    def _emit_lipsync(
        self,
        cue: LipSyncCue,
        *,
        pcm: Optional[bytes] = None,
        frames: int = 0,
        sample_rate: Optional[int] = None,
        binding_generation: Optional[int] = None,
    ) -> None:
        self._current_mouth = cue.openness
        self.lipsync_timeline.append(cue)
        self._lipsync_history_truncated += self._trim_bounded_history(
            self.lipsync_timeline, self._max_lipsync_history
        )
        self._invoke_callback(self._on_lipsync, cue)
        processor = self._lip_sync_processor
        if processor is not None:
            if not self._valid_lipsync_clock(cue):
                self._callback_errors += 1
            else:
                kwargs: Dict[str, object] = {
                    "pcm": pcm,
                    "frames": frames,
                    "sample_rate": sample_rate,
                }
                if getattr(processor, "requires_binding_generation", False):
                    kwargs["binding_generation"] = binding_generation
                self._invoke_processor(
                    cue,
                    **kwargs,
                    hook=processor.observe_cue,  # type: ignore[attr-defined]
                )

    def _invoke_callback(self, callback: Optional[Callable], argument: object) -> None:
        if callback is None:
            return
        self._callback_depth += 1
        try:
            callback(argument)  # type: ignore[operator]
        except Exception:
            self._callback_errors += 1
        finally:
            self._callback_depth -= 1

    def _reject_callback_mutation(self, operation: str) -> None:
        if self._callback_depth > 0:
            raise EngineReentrancyError(
                f"{operation} cannot be called from inside an engine callback; "
                "schedule it after the current engine call returns"
            )

    # ------------------------------------------------------------------ terminal paths
    def _fail_active(
        self,
        reason: str,
        message: str = "",
        *,
        error_code: Optional[str] = None,
    ) -> None:
        active = self._active
        if active is None or active.terminal:
            return
        self._finalize_active(
            "failed",
            reason,
            error_code=error_code or reason,
            error_message=message,
        )

    def _finalize_active(
        self,
        state: str,
        reason: str,
        *,
        error_code: Optional[str] = None,
        error_message: Optional[str] = None,
    ) -> None:
        active = self._active
        if active is None or active.terminal:
            return
        if state not in TERMINAL_STATES:
            raise ValueError(f"invalid terminal state: {state}")
        active.terminal = True
        self._active = None

        try:
            discarded = self._sink.flush()
            self._discarded_bytes_total += max(0, int(discarded))
        except Exception:
            pass

        # Release transport resources before listener callbacks run, so a
        # callback that starts a new turn cannot race an unreleased transport.
        try:
            self._transport.stop(active.playback_id, reason)
        except Exception:
            self._transport_stop_errors += 1

        for seg in active.segments:
            if seg.terminal:
                continue
            seg.terminal = True
            seg.terminal_emitted = False
            seg.state = state
            seg.reason = reason
            self._emit_segment_receipt(active, seg, state, terminal=True)

        self._emit_lipsync(
            LipSyncCue(
                playback_id=active.playback_id,
                turn_id=active.turn_id,
                seq=None,
                kind="reset",
                start_ms=self._sink.now_ms,
                end_ms=self._sink.now_ms,
                openness=0.0,
                rms=0.0,
                reason=reason,
            ),
            binding_generation=active.lip_binding_generation,
        )

        total_received = sum(seg.received_bytes for seg in active.segments)
        total_consumed = sum(seg.consumed_bytes for seg in active.segments)
        total_consumed_frames = sum(seg.consumed_frames for seg in active.segments)
        turn_receipt = TurnReceipt(
            playback_id=active.playback_id,
            turn_id=active.turn_id,
            state=state,
            terminal=True,
            segment_states=tuple(seg.state for seg in active.segments),
            received_bytes=total_received,
            consumed_bytes=total_consumed,
            consumed_frames=total_consumed_frames,
            position_ms=self._sink.format.frames_to_ms(total_consumed_frames),
            reason=reason,
            error_code=error_code if state == "failed" else None,
            error_message=error_message if state == "failed" else None,
        )
        if state == "failed":
            self._last_error_code = turn_receipt.error_code
            self._last_error_message = turn_receipt.error_message
        else:
            self._last_error_code = None
            self._last_error_message = None
        self._emit_turn_receipt(turn_receipt)

    @staticmethod
    def _sanitize_exception(exc: Exception, credential: Optional[str]) -> str:
        message = str(exc)
        if isinstance(credential, str) and credential:
            message = message.replace(credential, "[redacted]")
        message = message[:300]
        if not message:
            message = type(exc).__name__
        return message
