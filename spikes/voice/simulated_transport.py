"""Offline simulated streaming transport for V01 fixed + V02 incremental turns.

Events are queued from synthetic PCM and delivered only when the test/demo
calls ``deliver_next``/``deliver_all`` or the explicit ``emit_*`` helpers.
No sockets, threads, timers, or audio devices are used. Incremental input is
supported through ``append_segment`` (synthetic audio is queued for each
appended segment when ``plan_on_start=True``) and ``end_input``.

The transport retains the emit callback after ``stop`` on purpose so tests can
inject late chunks/end/error callbacks (simulating a buggy or slow transport).
The engine must reject those stale events using its internal playback_id.
"""

from __future__ import annotations

from collections import deque
from typing import Callable, Deque, Dict, FrozenSet, List, Optional, Sequence, Tuple

from synthetic import split_pcm, synthetic_audio_for_text
from voice_engine import (
    PcmFormat,
    PlaybackTransport,
    SegmentSpec,
    SynthesisRequest,
    TransportEvent,
)

AudioFactory = Callable[[SegmentSpec, PcmFormat], bytes]


class SimulatedTransport(PlaybackTransport):
    """Deterministic in-memory streaming transport."""

    def __init__(
        self,
        *,
        chunk_ms: int = 20,
        audio_factory: Optional[AudioFactory] = None,
        plan_on_start: bool = True,
    ) -> None:
        if not isinstance(chunk_ms, int) or isinstance(chunk_ms, bool) or chunk_ms <= 0:
            raise ValueError("chunk_ms must be a positive integer")
        self._chunk_ms = chunk_ms
        self._audio_factory = audio_factory or (
            lambda segment, fmt: synthetic_audio_for_text(
                segment.text, sample_rate=fmt.sample_rate
            )
        )
        self._plan_on_start = bool(plan_on_start)
        self._emitters: Dict[int, Callable[[TransportEvent], None]] = {}
        self._requests: Dict[int, SynthesisRequest] = {}
        self._active: set[int] = set()
        self._sealed: set[int] = set()
        self._appended: Dict[int, List[SegmentSpec]] = {}
        self._input_end_calls: List[int] = []
        self._started: List[int] = []
        self._stops: List[Tuple[int, str]] = []
        self._credential_flags: List[bool] = []
        self._scheduled: Deque[TransportEvent] = deque()
        self._closed = False

    # ------------------------------------------------------------------ transport API
    def start(
        self,
        request: SynthesisRequest,
        emit: Callable[[TransportEvent], None],
        *,
        credential: Optional[str] = None,
    ) -> None:
        if self._closed:
            raise RuntimeError("simulated transport is closed")
        if request.playback_id in self._requests:
            raise ValueError("playback_id already registered in simulated transport")
        planned: Deque[TransportEvent] = deque()
        if self._plan_on_start:
            planned = self._plan(request)
        self._requests[request.playback_id] = request
        self._emitters[request.playback_id] = emit
        self._active.add(request.playback_id)
        self._appended[request.playback_id] = list(request.segments)
        if not request.incremental:
            self._sealed.add(request.playback_id)
        self._started.append(request.playback_id)
        self._credential_flags.append(credential is not None)
        self._scheduled.extend(planned)

    @property
    def supports_incremental(self) -> bool:
        return True

    def append_segment(self, playback_id: int, segment: SegmentSpec) -> None:
        if self._closed:
            raise RuntimeError("simulated transport is closed")
        if playback_id not in self._active:
            raise RuntimeError("no active turn for appended segment")
        request = self._requests[playback_id]
        if not request.incremental:
            raise RuntimeError("fixed turn does not accept appended segments")
        if playback_id in self._sealed:
            raise RuntimeError("input already ended")
        if not isinstance(segment, SegmentSpec):
            raise TypeError("segment must be a SegmentSpec")
        appended = self._appended[playback_id]
        if segment.seq != len(appended):
            raise ValueError("appended segments must arrive in contiguous seq order")
        if any(existing.segment_id == segment.segment_id for existing in appended):
            raise ValueError("duplicate segment_id in appended input")
        planned: Deque[TransportEvent] = deque()
        if self._plan_on_start:
            planned = self._plan_segment(request, segment)
        appended.append(segment)
        self._scheduled.extend(planned)

    def end_input(self, playback_id: int) -> None:
        if self._closed:
            raise RuntimeError("simulated transport is closed")
        if playback_id not in self._active:
            raise RuntimeError("no active turn to end input")
        request = self._requests[playback_id]
        if not request.incremental:
            raise RuntimeError("fixed turn input is already sealed")
        if playback_id in self._sealed:
            raise RuntimeError("input already ended")
        self._sealed.add(playback_id)
        self._input_end_calls.append(playback_id)

    def poll(self) -> None:
        # Offline transport: explicit deliver_next/emit_* calls drive events.
        return None

    def stop(self, playback_id: int, reason: str) -> None:
        self._stops.append((playback_id, reason))
        self._active.discard(playback_id)
        self._sealed.discard(playback_id)
        # Simulate cancellation freeing queued work, while keeping the emitter
        # available for explicit late-callback race tests.
        if self._scheduled:
            self._scheduled = deque(
                event for event in self._scheduled if event.playback_id != playback_id
            )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._active.clear()
        self._sealed.clear()
        self._scheduled.clear()

    # ------------------------------------------------------------------ test/demo controls
    @property
    def active_playbacks(self) -> FrozenSet[int]:
        return frozenset(self._active)

    @property
    def started_playbacks(self) -> Tuple[int, ...]:
        return tuple(self._started)

    @property
    def stops(self) -> Tuple[Tuple[int, str], ...]:
        return tuple(self._stops)

    @property
    def credential_flags(self) -> Tuple[bool, ...]:
        return tuple(self._credential_flags)

    @property
    def pending_event_count(self) -> int:
        return len(self._scheduled)

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def sealed_playbacks(self) -> FrozenSet[int]:
        return frozenset(self._sealed)

    @property
    def input_end_calls(self) -> Tuple[int, ...]:
        return tuple(self._input_end_calls)

    def appended_segments(self, playback_id: int) -> Tuple[SegmentSpec, ...]:
        return tuple(self._appended.get(playback_id, ()))

    def _plan_segment(
        self, request: SynthesisRequest, segment: SegmentSpec
    ) -> Deque[TransportEvent]:
        fmt = request.pcm_format
        chunk_frames = fmt.frames_for_ms(self._chunk_ms)
        chunk_bytes = max(fmt.frame_size, fmt.bytes_for_frames(chunk_frames))
        planned: Deque[TransportEvent] = deque()
        pcm = self._audio_factory(segment, fmt)
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise TypeError("audio_factory must return bytes-like PCM")
        for chunk in split_pcm(bytes(pcm), chunk_bytes):
            planned.append(
                TransportEvent(
                    type="audio",
                    playback_id=request.playback_id,
                    seq=segment.seq,
                    pcm=chunk,
                )
            )
        planned.append(
            TransportEvent(type="end", playback_id=request.playback_id, seq=segment.seq)
        )
        return planned

    def _plan(self, request: SynthesisRequest) -> Deque[TransportEvent]:
        planned: Deque[TransportEvent] = deque()
        for segment in request.segments:
            planned.extend(self._plan_segment(request, segment))
        return planned

    def _dispatch(self, event: TransportEvent) -> bool:
        emit = self._emitters.get(event.playback_id)
        if emit is None:
            return False
        emit(event)
        return True

    def deliver_next(self) -> bool:
        """Deliver one planned event synchronously. Returns False if none queued."""

        if not self._scheduled:
            return False
        event = self._scheduled.popleft()
        self._dispatch(event)
        return True

    def deliver_all(self) -> int:
        count = 0
        while self.deliver_next():
            count += 1
        return count

    def emit_event(self, event: TransportEvent) -> bool:
        return self._dispatch(event)

    def emit_chunk(self, playback_id: int, seq: int, pcm: bytes) -> bool:
        return self._dispatch(
            TransportEvent(type="audio", playback_id=playback_id, seq=seq, pcm=bytes(pcm))
        )

    def emit_end(self, playback_id: int, seq: int) -> bool:
        return self._dispatch(TransportEvent(type="end", playback_id=playback_id, seq=seq))

    def emit_error(
        self, playback_id: int, code: str = "simulated_error", message: str = "simulated error"
    ) -> bool:
        return self._dispatch(
            TransportEvent(
                type="error", playback_id=playback_id, code=code, message=message
            )
        )

    def planned_segment_bytes(self, playback_id: int) -> Sequence[Tuple[int, int]]:
        """(seq, planned_bytes) still queued; diagnostic helper for tests."""

        totals: Dict[int, int] = {}
        for event in self._scheduled:
            if event.playback_id != playback_id or event.type != "audio" or event.seq is None:
                continue
            totals[event.seq] = totals.get(event.seq, 0) + len(event.pcm)
        return tuple(sorted(totals.items()))
