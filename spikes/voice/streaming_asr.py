"""Replaceable streaming ASR transport, deterministic script simulator, and
V03 input-to-ASR session/pipeline.

The scripted transport is a test double: it emits caller-supplied synthetic
partial/final texts and never infers text from audio. No dialogue routing,
character decisions, logging, or persistence happen here. Results are held only
in memory for the caller and include business turn_id, internal unique
recognition_generation, utterance_id, sample/time ranges, and exactly one
terminal state per recognition.

Call-time credentials are optional and forwarded only to a transport that
explicitly declares ``accepts_call_credential = True`` (via the optional
``transport_credential`` keyword on admission methods); they are never stored in
AsrRequest, results, diagnostics, or retained after the transport.open call.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass, field
import re
from typing import Callable, Deque, Dict, List, Optional, Sequence, Tuple

from audio_input import (
    AudioFormatError,
    AudioInputClosedError,
    SpeechAudioChunk,
    StreamingVoiceInput,
    VadConfig,
    VadEvent,
    VadUpdate,
    VadUtterance,
    _validate_audio_config,
)
from voice_engine import PcmFormat

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
TERMINAL_STATES = frozenset({"completed", "failed", "cancelled", "superseded"})


def _safe_token(value: object, default: str) -> str:
    if isinstance(value, str) and _SAFE_TOKEN_RE.match(value):
        return value
    return default


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


class AsrSessionClosedError(RuntimeError):
    """Raised when submitting to or mutating a closed ASR session."""


@dataclass(frozen=True)
class AsrConfig:
    audio_chunk_ms: int = 40
    final_timeout_ms: Optional[int] = 5000
    max_active_recognitions: int = 2
    max_pending_utterances: int = 8

    def __post_init__(self) -> None:
        if (
            not isinstance(self.audio_chunk_ms, int)
            or isinstance(self.audio_chunk_ms, bool)
            or self.audio_chunk_ms <= 0
        ):
            raise ValueError("audio_chunk_ms must be a positive integer")
        if self.final_timeout_ms is not None and (
            not isinstance(self.final_timeout_ms, int)
            or isinstance(self.final_timeout_ms, bool)
            or self.final_timeout_ms <= 0
        ):
            raise ValueError("final_timeout_ms must be None or a positive integer")
        if (
            not isinstance(self.max_active_recognitions, int)
            or isinstance(self.max_active_recognitions, bool)
            or self.max_active_recognitions < 1
        ):
            raise ValueError("max_active_recognitions must be a positive integer")
        if (
            not isinstance(self.max_pending_utterances, int)
            or isinstance(self.max_pending_utterances, bool)
            or self.max_pending_utterances < 0
        ):
            raise ValueError("max_pending_utterances must be a non-negative integer")


@dataclass(frozen=True)
class AsrRequest:
    recognition_generation: int
    turn_id: str
    utterance_id: int
    start_sample: int
    end_sample: Optional[int]
    start_ms: float
    end_ms: Optional[float]
    pcm_format: PcmFormat


@dataclass(frozen=True)
class AsrTransportEvent:
    type: str  # "partial" | "final" | "error"
    recognition_generation: int
    text: str = ""
    code: Optional[str] = None
    sequence: Optional[int] = None


class StreamingAsrTransport(ABC):
    """Replaceable transport boundary for streaming PCM recognition."""

    @abstractmethod
    def open(
        self,
        request: AsrRequest,
        emit: Callable[[AsrTransportEvent], None],
    ) -> None:
        """Register one recognition generation and its event callback."""

    @abstractmethod
    def send_audio(self, recognition_generation: int, pcm: bytes) -> None:
        """Accept the next PCM16LE chunk for an active recognition, in order."""

    @abstractmethod
    def end_audio(self, recognition_generation: int) -> None:
        """Signal end of PCM input for a recognition; final is still pending."""

    def poll(self) -> None:
        """Optional non-blocking poll for transports that need one."""

    @abstractmethod
    def cancel(self, recognition_generation: int, reason: str) -> None:
        """Abort/release transport resources; must be safe if already finished."""

    @abstractmethod
    def close(self) -> None:
        """Release every transport resource; no further callbacks should matter."""


@dataclass(frozen=True)
class AsrScript:
    """Synthetic ASR script (not audio inference).

    ``partial_at_bytes`` optionally pairs each partial with a cumulative sent
    PCM byte threshold so scripted partials can be emitted while an utterance
    is still streaming (before ``end_audio``). When empty, partials are emitted
    at ``end_audio`` as before. ``error_code`` / ``final`` are always emitted
    at ``end_audio``.
    """

    partials: Tuple[str, ...] = ()
    final: Optional[str] = None
    error_code: Optional[str] = None
    partial_at_bytes: Tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.partials, (tuple, list)):
            raise TypeError("partials must be a tuple or list of strings")
        partials = tuple(self.partials)
        if any(not isinstance(text, str) for text in partials):
            raise TypeError("partials must contain strings")
        object.__setattr__(self, "partials", partials)
        if not isinstance(self.partial_at_bytes, (tuple, list)):
            raise TypeError("partial_at_bytes must be a tuple or list of integers")
        thresholds = tuple(self.partial_at_bytes)
        if thresholds:
            if len(thresholds) != len(partials):
                raise ValueError(
                    "partial_at_bytes must have one entry per partial (or be empty)"
                )
            previous = 0
            for threshold in thresholds:
                if not _is_strict_int(threshold) or threshold <= 0:
                    raise ValueError("partial_at_bytes entries must be positive integers")
                if threshold < previous:
                    raise ValueError("partial_at_bytes entries must be non-decreasing")
                previous = threshold
        object.__setattr__(self, "partial_at_bytes", thresholds)


@dataclass(frozen=True)
class AsrResult:
    recognition_generation: int
    turn_id: str
    utterance_id: int
    state: str  # partial | completed | failed | cancelled | superseded
    terminal: bool
    is_final: bool
    text: Optional[str]
    revision: int
    start_sample: int
    end_sample: Optional[int]
    start_ms: float
    end_ms: Optional[float]
    reason: Optional[str] = None
    error_code: Optional[str] = None


@dataclass(frozen=True)
class AsrDiagnostics:
    closed: bool
    now_ms: int
    next_generation: int
    active_generations: Tuple[int, ...]
    pending_utterances: int
    results_emitted: int
    terminal_results: int
    dropped_events: int
    callback_errors: int


class ScriptedAsrTransport(StreamingAsrTransport):
    """Deterministic offline ASR simulator (scripted, not audio inference).

    Scripts are consumed in `open()` order. If `auto_emit=True`, scripted
    partial/final/error events are emitted synchronously in `end_audio()`.
    Otherwise they are queued and delivered by `deliver_next()` /
    `deliver_all()`, or tests can inject exact events with `emit_*` / `emit_event`.
    The test double retains synthetic audio chunks and late-event emitters until
    `close()` so ordering/late-callback tests can inspect them; it performs no
    logging or persistence.
    """

    def __init__(
        self,
        scripts: Sequence[AsrScript] = (),
        *,
        auto_emit: bool = False,
    ) -> None:
        if not isinstance(auto_emit, bool):
            raise TypeError("auto_emit must be a bool")
        self._scripts = tuple(scripts)
        self._script_cursor = 0
        self._auto_emit = auto_emit
        self._requests: Dict[int, AsrRequest] = {}
        self._scripts_by_gen: Dict[int, AsrScript] = {}
        self._emitters: Dict[int, Callable[[AsrTransportEvent], None]] = {}
        self._active: set[int] = set()
        self._ended: set[int] = set()
        self._audio_chunks: Dict[int, List[bytes]] = {}
        self._send_log: List[Tuple[int, int]] = []
        self._scheduled: Deque[AsrTransportEvent] = deque()
        self._delivered: List[AsrTransportEvent] = []
        self._next_sequence: Dict[int, int] = {}
        self._sent_bytes: Dict[int, int] = {}
        self._next_partial: Dict[int, int] = {}
        self._end_audio_calls: Dict[int, int] = {}
        self._cancelled: List[Tuple[int, str]] = []
        self._closed = False

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def opened_generations(self) -> Tuple[int, ...]:
        return tuple(self._requests.keys())

    @property
    def active_generations(self) -> Tuple[int, ...]:
        return tuple(sorted(self._active))

    @property
    def cancelled_generations(self) -> Tuple[int, ...]:
        return tuple(gen for gen, _ in self._cancelled)

    @property
    def cancelled_calls(self) -> Tuple[Tuple[int, str], ...]:
        return tuple(self._cancelled)

    @property
    def send_log(self) -> Tuple[Tuple[int, int], ...]:
        return tuple(self._send_log)

    @property
    def ended_generations(self) -> Tuple[int, ...]:
        return tuple(sorted(self._ended))

    @property
    def end_audio_counts(self) -> Tuple[Tuple[int, int], ...]:
        return tuple(sorted(self._end_audio_calls.items()))

    @property
    def scheduled_count(self) -> int:
        return len(self._scheduled)

    @property
    def delivered_events(self) -> Tuple[AsrTransportEvent, ...]:
        return tuple(self._delivered)

    def request(self, recognition_generation: int) -> AsrRequest:
        if not _is_strict_int(recognition_generation):
            raise KeyError(recognition_generation)
        return self._requests[recognition_generation]

    def audio_chunks(self, recognition_generation: int) -> Tuple[bytes, ...]:
        if not _is_strict_int(recognition_generation):
            return ()
        return tuple(self._audio_chunks.get(recognition_generation, ()))

    def audio_bytes(self, recognition_generation: int) -> bytes:
        if not _is_strict_int(recognition_generation):
            return b""
        return b"".join(self._audio_chunks.get(recognition_generation, ()))

    def _ensure_open_for_call(self) -> None:
        if self._closed:
            raise RuntimeError("scripted ASR transport is closed")

    def open(
        self,
        request: AsrRequest,
        emit: Callable[[AsrTransportEvent], None],
    ) -> None:
        self._ensure_open_for_call()
        if not isinstance(request, AsrRequest):
            raise TypeError("request must be an AsrRequest")
        if not callable(emit):
            raise TypeError("emit must be callable")
        gen = request.recognition_generation
        if not _is_strict_int(gen):
            raise ValueError("recognition_generation must be a strict integer")
        if gen in self._requests:
            raise ValueError("recognition_generation was already opened")
        if self._script_cursor < len(self._scripts):
            script = self._scripts[self._script_cursor]
            self._script_cursor += 1
        else:
            script = AsrScript()
        self._requests[gen] = request
        self._scripts_by_gen[gen] = script
        self._emitters[gen] = emit
        self._active.add(gen)
        self._ended.discard(gen)
        self._audio_chunks[gen] = []
        self._next_sequence[gen] = 0
        self._sent_bytes[gen] = 0
        self._next_partial[gen] = 0
        self._end_audio_calls[gen] = 0

    def _plan_partial(
        self, recognition_generation: int, index: int
    ) -> AsrTransportEvent:
        gen = recognition_generation
        script = self._scripts_by_gen[gen]
        self._next_sequence[gen] += 1
        self._next_partial[gen] = index + 1
        return AsrTransportEvent(
            type="partial",
            recognition_generation=gen,
            text=script.partials[index],
            sequence=self._next_sequence[gen],
        )

    def _emit_or_queue(self, event: AsrTransportEvent) -> None:
        if self._auto_emit:
            self._dispatch(event)
        else:
            self._scheduled.append(event)

    def send_audio(self, recognition_generation: int, pcm: bytes) -> None:
        self._ensure_open_for_call()
        gen = recognition_generation
        if not _is_strict_int(gen):
            raise RuntimeError("send_audio for inactive or ended recognition")
        if gen not in self._active or gen in self._ended:
            raise RuntimeError("send_audio for inactive or ended recognition")
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise TypeError("pcm must be bytes-like")
        data = bytes(pcm)
        if not data:
            return
        self._audio_chunks[gen].append(data)
        self._send_log.append((gen, len(data)))
        self._sent_bytes[gen] += len(data)
        script = self._scripts_by_gen[gen]
        if script.partial_at_bytes:
            while self._next_partial[gen] < len(script.partials):
                index = self._next_partial[gen]
                if self._sent_bytes[gen] < script.partial_at_bytes[index]:
                    break
                self._emit_or_queue(self._plan_partial(gen, index))

    def end_audio(self, recognition_generation: int) -> None:
        self._ensure_open_for_call()
        gen = recognition_generation
        if not _is_strict_int(gen):
            raise RuntimeError("end_audio for inactive or already ended recognition")
        if gen not in self._active or gen in self._ended:
            raise RuntimeError("end_audio for inactive or already ended recognition")
        self._ended.add(gen)
        self._end_audio_calls[gen] = self._end_audio_calls.get(gen, 0) + 1
        script = self._scripts_by_gen[gen]
        events: List[AsrTransportEvent] = []
        while self._next_partial[gen] < len(script.partials):
            events.append(
                self._plan_partial(gen, self._next_partial[gen])
            )
        if script.error_code is not None:
            self._next_sequence[gen] += 1
            events.append(
                AsrTransportEvent(
                    type="error",
                    recognition_generation=gen,
                    code=script.error_code,
                    sequence=self._next_sequence[gen],
                )
            )
        if script.final is not None:
            self._next_sequence[gen] += 1
            events.append(
                AsrTransportEvent(
                    type="final",
                    recognition_generation=gen,
                    text=script.final,
                    sequence=self._next_sequence[gen],
                )
            )
        if self._auto_emit:
            for event in events:
                self._dispatch(event)
        else:
            self._scheduled.extend(events)

    def poll(self) -> None:
        return None

    def _dispatch(self, event: AsrTransportEvent) -> bool:
        if not isinstance(event, AsrTransportEvent):
            return False
        gen = event.recognition_generation
        if not _is_strict_int(gen):
            return False
        emitter = self._emitters.get(gen)
        if emitter is None:
            return False
        self._delivered.append(event)
        if event.type in ("final", "error"):
            self._active.discard(gen)
        emitter(event)
        return True

    def emit_event(self, event: AsrTransportEvent) -> bool:
        if not isinstance(event, AsrTransportEvent):
            raise TypeError("event must be an AsrTransportEvent")
        return self._dispatch(event)

    def emit_partial(
        self,
        recognition_generation: int,
        text: str,
        *,
        sequence: Optional[int] = None,
    ) -> bool:
        return self.emit_event(
            AsrTransportEvent(
                type="partial",
                recognition_generation=recognition_generation,
                text=text,
                sequence=sequence,
            )
        )

    def emit_final(
        self,
        recognition_generation: int,
        text: str,
        *,
        sequence: Optional[int] = None,
    ) -> bool:
        return self.emit_event(
            AsrTransportEvent(
                type="final",
                recognition_generation=recognition_generation,
                text=text,
                sequence=sequence,
            )
        )

    def emit_error(
        self,
        recognition_generation: int,
        code: str,
        *,
        sequence: Optional[int] = None,
    ) -> bool:
        return self.emit_event(
            AsrTransportEvent(
                type="error",
                recognition_generation=recognition_generation,
                code=code,
                sequence=sequence,
            )
        )

    def _clear_scheduled_for(self, recognition_generation: int) -> None:
        if not self._scheduled:
            return
        self._scheduled = deque(
            event
            for event in self._scheduled
            if event.recognition_generation != recognition_generation
        )

    def deliver_next(self) -> Optional[AsrTransportEvent]:
        if not self._scheduled:
            return None
        event = self._scheduled.popleft()
        self._dispatch(event)
        return event

    def deliver_all(self) -> int:
        delivered = 0
        while self._scheduled:
            self.deliver_next()
            delivered += 1
        return delivered

    def cancel(self, recognition_generation: int, reason: str) -> None:
        gen = recognition_generation
        if not _is_strict_int(gen):
            return
        self._cancelled.append((gen, str(reason)))
        self._active.discard(gen)
        self._ended.discard(gen)
        self._clear_scheduled_for(gen)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._active.clear()
        self._ended.clear()
        self._scheduled.clear()
        self._emitters.clear()


@dataclass
class _Recognition:
    generation: int
    turn_id: str
    utterance_id: int
    start_sample: int
    end_sample: Optional[int]
    start_ms: float
    end_ms: Optional[float]
    streaming: bool = False
    queued_chunks: List[bytes] = field(default_factory=list)
    state: str = "queued"
    started: bool = False
    terminal_emitted: bool = False
    last_partial_text: Optional[str] = None
    last_sequence: Optional[int] = None
    revision: int = 0
    waiting_ms: int = 0
    audio_ended: bool = False
    end_audio_sent: bool = False
    received_bytes: int = 0
    # Transient call-time credential used only when starting recognition;
    # excluded from repr/compare and cleared on start or termination.
    transport_credential: Optional[str] = field(default=None, repr=False, compare=False)


class AsrSession:
    """Ordered utterance streaming to a streaming ASR transport with bounded
    concurrency/queueing, unique terminal results, end-of-audio timeouts,
    cancellation, replacement, late/duplicate event rejection, and cleanup.

    Two input styles share the same queue/recognition state:
      * ``submit_utterance(VadUtterance)`` sends one complete utterance (known
        sample range) in ``audio_chunk_ms`` chunks and immediately ends audio.
      * ``open_utterance`` + ``send_audio_chunk`` + ``end_utterance_audio``
        streams committed PCM while a sentence is still being spoken; the end
        range stays ``None`` until the caller ends audio. Final timeout starts
        only after ``end_audio`` is sent.
    """

    def __init__(
        self,
        transport: StreamingAsrTransport,
        pcm_format: PcmFormat,
        *,
        config: Optional[AsrConfig] = None,
        on_result: Optional[Callable[[AsrResult], None]] = None,
        max_results_history: Optional[int] = None,
    ) -> None:
        for name in ("open", "send_audio", "end_audio", "poll", "cancel", "close"):
            if not callable(getattr(transport, name, None)):
                raise TypeError(f"transport must provide callable {name}()")
        self._config = config if config is not None else AsrConfig()
        if not isinstance(self._config, AsrConfig):
            raise TypeError("config must be an AsrConfig")
        self._chunk_frames = _validate_audio_config(pcm_format, self._config.audio_chunk_ms)
        self._pcm_format = pcm_format
        self._chunk_bytes = self._chunk_frames * pcm_format.frame_size
        if on_result is not None and not callable(on_result):
            raise TypeError("on_result must be callable or None")
        if max_results_history is not None and (
            not isinstance(max_results_history, int)
            or isinstance(max_results_history, bool)
            or max_results_history <= 0
        ):
            raise ValueError("max_results_history must be a positive integer or None")
        self._transport = transport
        self._on_result = on_result
        self._max_results_history = max_results_history
        self._next_generation = 1
        self._active: Dict[int, _Recognition] = {}
        self._pending: Deque[_Recognition] = deque()
        self._results: List[AsrResult] = []
        self._results_truncated = 0
        self._results_emitted_total = 0
        self._terminal_results_total = 0
        self._inbox: Deque[AsrResult] = deque()
        self._now_ms = 0
        self._closed = False
        self._pumping = False
        self._polling = False
        self._call_depth = 0
        self._dropped_events = 0
        self._callback_errors = 0

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def now_ms(self) -> int:
        return self._now_ms

    @property
    def results(self) -> List[AsrResult]:
        return self._results

    @property
    def pcm_format(self) -> PcmFormat:
        return self._pcm_format

    @property
    def results_truncated(self) -> int:
        return self._results_truncated

    @property
    def results_emitted_total(self) -> int:
        return self._results_emitted_total

    @property
    def terminal_results_total(self) -> int:
        return self._terminal_results_total

    def diagnostics(self) -> AsrDiagnostics:
        return AsrDiagnostics(
            closed=self._closed,
            now_ms=self._now_ms,
            next_generation=self._next_generation,
            active_generations=tuple(sorted(self._active)),
            pending_utterances=len(self._pending),
            results_emitted=self._results_emitted_total,
            terminal_results=self._terminal_results_total,
            dropped_events=self._dropped_events,
            callback_errors=self._callback_errors,
        )

    def _validate_transport_credential(
        self, transport_credential: Optional[str]
    ) -> Optional[str]:
        if transport_credential is None:
            return None
        if (
            not isinstance(transport_credential, str)
            or not transport_credential.strip()
            or any(ch in transport_credential for ch in "\r\n")
        ):
            raise ValueError(
                "transport_credential must be a non-empty single-line string"
            )
        if not bool(getattr(self._transport, "accepts_call_credential", False)):
            raise TypeError("transport does not accept call-time credential")
        return transport_credential

    def _validate_utterance(
        self,
        utterance: VadUtterance,
        turn_id: str,
    ) -> Tuple[int, int, float, float, bytes]:
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        if not isinstance(utterance, VadUtterance):
            raise TypeError("utterance must be a VadUtterance")
        if utterance.format != self._pcm_format:
            raise AudioFormatError("utterance format does not match ASR session format")
        if not isinstance(utterance.pcm, (bytes, bytearray, memoryview)):
            raise TypeError("utterance PCM must be bytes-like")
        pcm = bytes(utterance.pcm)
        if not pcm:
            raise ValueError("utterance PCM must not be empty")
        frame_size = self._pcm_format.frame_size
        if len(pcm) % frame_size != 0:
            raise ValueError("utterance PCM must contain whole PCM16LE samples")
        start_sample = utterance.start_sample
        end_sample = utterance.end_sample
        if (
            not _is_strict_int(start_sample)
            or not _is_strict_int(end_sample)
            or start_sample < 0
            or end_sample <= start_sample
        ):
            raise ValueError("utterance sample range is invalid")
        if len(pcm) != (end_sample - start_sample) * frame_size:
            raise ValueError("utterance PCM length does not match its sample range")
        rate = self._pcm_format.sample_rate
        start_ms = start_sample * 1000.0 / rate
        end_ms = end_sample * 1000.0 / rate
        return start_sample, end_sample, start_ms, end_ms, pcm

    def _find_recognition(self, generation: object) -> Optional[_Recognition]:
        if not _is_strict_int(generation):
            return None
        rec = self._active.get(generation)
        if rec is not None:
            return rec
        for item in self._pending:
            if item.generation == generation:
                return item
        return None

    def _emit_result(
        self,
        rec: _Recognition,
        *,
        state: str,
        terminal: bool,
        is_final: bool,
        text: Optional[str],
        reason: Optional[str] = None,
        error_code: Optional[str] = None,
    ) -> AsrResult:
        rec.revision += 1
        result = AsrResult(
            recognition_generation=rec.generation,
            turn_id=rec.turn_id,
            utterance_id=rec.utterance_id,
            state=state,
            terminal=terminal,
            is_final=is_final,
            text=text,
            revision=rec.revision,
            start_sample=rec.start_sample,
            end_sample=rec.end_sample,
            start_ms=rec.start_ms,
            end_ms=rec.end_ms,
            reason=reason,
            error_code=error_code,
        )
        self._results_emitted_total += 1
        if result.terminal:
            self._terminal_results_total += 1
        self._results.append(result)
        if (
            self._max_results_history is not None
            and len(self._results) > self._max_results_history
        ):
            excess = len(self._results) - self._max_results_history
            del self._results[:excess]
            self._results_truncated += excess
        self._inbox.append(result)
        if self._on_result is not None:
            try:
                self._on_result(result)
            except Exception:
                self._callback_errors += 1
        return result

    def _terminate_terminal(
        self,
        rec: _Recognition,
        *,
        state: str,
        text: Optional[str] = None,
        reason: Optional[str] = None,
        error_code: Optional[str] = None,
        cancel_transport: bool = False,
        transport_cancel_reason: Optional[str] = None,
    ) -> Optional[AsrResult]:
        if rec.terminal_emitted:
            return None
        if state == "completed" and (rec.end_sample is None or not rec.end_audio_sent):
            state = "failed"
            reason = "protocol_error"
            error_code = "protocol_error"
            text = None
            cancel_transport = True
            transport_cancel_reason = "protocol_error"
        rec.terminal_emitted = True
        rec.state = "terminal"
        rec.transport_credential = None
        self._active.pop(rec.generation, None)
        try:
            self._pending.remove(rec)
        except ValueError:
            pass
        if cancel_transport and rec.started:
            try:
                self._transport.cancel(
                    rec.generation,
                    transport_cancel_reason or reason or state,
                )
            except Exception:
                pass
        if state == "completed":
            is_final = True
            terminal_text = text if isinstance(text, str) else ""
        else:
            is_final = False
            terminal_text = None
        return self._emit_result(
            rec,
            state=state,
            terminal=True,
            is_final=is_final,
            text=terminal_text,
            reason=reason,
            error_code=error_code,
        )

    def _send_end_audio(self, rec: _Recognition) -> None:
        # Caller wraps this in _call_depth/exception handling. Mark before the
        # transport call so synchronously emitted events see a finished input.
        rec.end_audio_sent = True
        rec.waiting_ms = 0
        self._transport.end_audio(rec.generation)

    def _start_recognition(self, rec: _Recognition) -> None:
        if self._closed or rec.terminal_emitted:
            return
        gen = rec.generation
        rec.state = "processing"
        rec.started = True
        self._active[gen] = rec
        request = AsrRequest(
            recognition_generation=gen,
            turn_id=rec.turn_id,
            utterance_id=rec.utterance_id,
            start_sample=rec.start_sample,
            end_sample=rec.end_sample,
            start_ms=rec.start_ms,
            end_ms=rec.end_ms,
            pcm_format=self._pcm_format,
        )
        chunks = rec.queued_chunks
        rec.queued_chunks = []
        credential = rec.transport_credential
        rec.transport_credential = None
        try:
            self._call_depth += 1
            try:
                if credential is not None:
                    self._transport.open(
                        request, self._on_transport_event, credential=credential
                    )
                else:
                    self._transport.open(request, self._on_transport_event)
                if self._active.get(gen) is not rec:
                    return
                for chunk in chunks:
                    if self._active.get(gen) is not rec:
                        return
                    self._transport.send_audio(gen, chunk)
                if rec.audio_ended and not rec.end_audio_sent:
                    if self._active.get(gen) is not rec:
                        return
                    self._send_end_audio(rec)
            finally:
                self._call_depth -= 1
        except Exception:
            if self._active.get(gen) is rec:
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="transport_error",
                    error_code="transport_error",
                    cancel_transport=True,
                    transport_cancel_reason="transport_error",
                )

    def _pump_pending(self) -> None:
        if self._pumping or self._closed:
            return
        self._pumping = True
        try:
            while (
                not self._closed
                and self._pending
                and len(self._active) < self._config.max_active_recognitions
            ):
                rec = self._pending.popleft()
                if rec.terminal_emitted:
                    continue
                self._start_recognition(rec)
        finally:
            self._pumping = False

    def _pump_if_safe(self) -> None:
        if self._call_depth == 0 and not self._polling and not self._pumping:
            self._pump_pending()

    def _on_transport_event(self, event: AsrTransportEvent) -> None:
        if not isinstance(event, AsrTransportEvent):
            self._dropped_events += 1
            return
        generation = event.recognition_generation
        if not _is_strict_int(generation):
            self._dropped_events += 1
            return
        rec = self._active.get(generation)
        if rec is None or rec.terminal_emitted:
            self._dropped_events += 1
            return
        if event.sequence is not None:
            if not _is_strict_int(event.sequence) or event.sequence < 0:
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="protocol_error",
                    error_code="protocol_error",
                    cancel_transport=True,
                    transport_cancel_reason="protocol_error",
                )
                self._pump_if_safe()
                return
            if rec.last_sequence is not None and event.sequence <= rec.last_sequence:
                self._dropped_events += 1
                return
            rec.last_sequence = event.sequence
        if event.type == "partial":
            if not isinstance(event.text, str):
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="protocol_error",
                    error_code="protocol_error",
                    cancel_transport=True,
                    transport_cancel_reason="protocol_error",
                )
                self._pump_if_safe()
                return
            if event.text == rec.last_partial_text:
                self._dropped_events += 1
                return
            rec.last_partial_text = event.text
            self._emit_result(
                rec,
                state="partial",
                terminal=False,
                is_final=False,
                text=event.text,
            )
            return
        if event.type == "final":
            if not isinstance(event.text, str):
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="protocol_error",
                    error_code="protocol_error",
                    cancel_transport=True,
                    transport_cancel_reason="protocol_error",
                )
                self._pump_if_safe()
                return
            if not rec.end_audio_sent or rec.end_sample is None:
                # Final results are never accepted before end_audio was sent.
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="protocol_error",
                    error_code="protocol_error",
                    cancel_transport=True,
                    transport_cancel_reason="protocol_error",
                )
                self._pump_if_safe()
                return
            self._terminate_terminal(rec, state="completed", text=event.text)
            self._pump_if_safe()
            return
        if event.type == "error":
            code = _safe_token(event.code, "service_error")
            self._terminate_terminal(
                rec,
                state="failed",
                reason=code,
                error_code=code,
                cancel_transport=True,
                transport_cancel_reason=code,
            )
            self._pump_if_safe()
            return
        self._terminate_terminal(
            rec,
            state="failed",
            reason="protocol_error",
            error_code="protocol_error",
            cancel_transport=True,
            transport_cancel_reason="protocol_error",
        )
        self._pump_if_safe()

    def _admit(self, rec: _Recognition) -> None:
        if self._pending or len(self._active) >= self._config.max_active_recognitions:
            if len(self._pending) >= self._config.max_pending_utterances:
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="overload",
                    error_code="overload",
                )
                return
            self._pending.append(rec)
            self._pump_pending()
            return
        self._start_recognition(rec)
        self._pump_pending()

    def open_utterance(
        self,
        *,
        turn_id: str,
        utterance_id: int,
        start_sample: int,
        transport_credential: Optional[str] = None,
    ) -> int:
        """Open one streaming recognition before its audio endpoint is known.

        The returned generation accepts ``send_audio_chunk`` calls immediately
        (or buffers them while queued) and must be finished by
        ``end_utterance_audio`` once. Partial events may arrive before that.
        """

        if self._closed:
            raise AsrSessionClosedError("ASR session is closed")
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        if not _is_strict_int(utterance_id) or utterance_id < 0:
            raise ValueError("utterance_id must be a non-negative integer")
        if not _is_strict_int(start_sample) or start_sample < 0:
            raise ValueError("start_sample must be a non-negative integer")
        credential = self._validate_transport_credential(transport_credential)
        rate = self._pcm_format.sample_rate
        start_ms = start_sample * 1000.0 / rate
        generation = self._next_generation
        self._next_generation += 1
        rec = _Recognition(
            generation=generation,
            turn_id=turn_id,
            utterance_id=utterance_id,
            start_sample=start_sample,
            end_sample=None,
            start_ms=start_ms,
            end_ms=None,
            streaming=True,
            transport_credential=credential,
        )
        self._admit(rec)
        return generation

    def send_audio_chunk(self, generation: int, pcm: bytes) -> bool:
        if self._closed:
            return False
        rec = self._find_recognition(generation)
        if rec is None or rec.terminal_emitted or rec.audio_ended:
            return False
        if not rec.streaming:
            return False
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise TypeError("pcm must be bytes-like")
        data = bytes(pcm)
        if not data:
            return False
        if len(data) % self._pcm_format.frame_size != 0:
            raise ValueError("streaming audio chunk must contain whole PCM16LE samples")
        rec.received_bytes += len(data)
        if not rec.started:
            rec.queued_chunks.append(data)
            return True
        try:
            self._call_depth += 1
            try:
                if self._active.get(rec.generation) is not rec:
                    return False
                self._transport.send_audio(rec.generation, data)
            finally:
                self._call_depth -= 1
        except Exception:
            if self._active.get(rec.generation) is rec:
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="transport_error",
                    error_code="transport_error",
                    cancel_transport=True,
                    transport_cancel_reason="transport_error",
                )
            self._pump_if_safe()
            return False
        still_active = self._active.get(rec.generation) is rec
        self._pump_if_safe()
        return still_active

    def end_utterance_audio(self, generation: int, *, end_sample: int) -> bool:
        if self._closed:
            return False
        rec = self._find_recognition(generation)
        if rec is None or rec.terminal_emitted:
            return False
        if not rec.streaming or rec.audio_ended:
            return False
        if not _is_strict_int(end_sample) or end_sample <= rec.start_sample:
            raise ValueError("end_sample must be a strict integer greater than start_sample")
        expected_bytes = (end_sample - rec.start_sample) * self._pcm_format.frame_size
        if rec.received_bytes != expected_bytes:
            raise ValueError(
                "end_sample does not match the PCM bytes streamed for this recognition"
            )
        rec.end_sample = end_sample
        rec.end_ms = end_sample * 1000.0 / self._pcm_format.sample_rate
        rec.audio_ended = True
        if not rec.started:
            return True
        try:
            self._call_depth += 1
            try:
                if self._active.get(rec.generation) is not rec:
                    return False
                self._send_end_audio(rec)
            finally:
                self._call_depth -= 1
        except Exception:
            if self._active.get(rec.generation) is rec:
                self._terminate_terminal(
                    rec,
                    state="failed",
                    reason="transport_error",
                    error_code="transport_error",
                    cancel_transport=True,
                    transport_cancel_reason="transport_error",
                )
            self._pump_if_safe()
            return False
        self._pump_if_safe()
        return True

    def submit_utterance(
        self,
        utterance: VadUtterance,
        *,
        turn_id: str,
        transport_credential: Optional[str] = None,
    ) -> int:
        if self._closed:
            raise AsrSessionClosedError("ASR session is closed")
        start_sample, end_sample, start_ms, end_ms, pcm = self._validate_utterance(
            utterance, turn_id
        )
        credential = self._validate_transport_credential(transport_credential)
        generation = self._next_generation
        self._next_generation += 1
        chunks = [
            pcm[offset : offset + self._chunk_bytes]
            for offset in range(0, len(pcm), self._chunk_bytes)
        ]
        rec = _Recognition(
            generation=generation,
            turn_id=turn_id,
            utterance_id=utterance.utterance_id,
            start_sample=start_sample,
            end_sample=end_sample,
            start_ms=start_ms,
            end_ms=end_ms,
            streaming=False,
            queued_chunks=chunks,
            audio_ended=True,
            received_bytes=len(pcm),
            transport_credential=credential,
        )
        self._admit(rec)
        return generation

    def _drain_results(self) -> List[AsrResult]:
        drained = list(self._inbox)
        self._inbox.clear()
        return drained

    def poll_results(self) -> List[AsrResult]:
        if self._closed:
            return self._drain_results()
        self._polling = True
        try:
            try:
                self._transport.poll()
            except Exception:
                for rec in list(self._active.values()):
                    if rec.terminal_emitted:
                        continue
                    self._terminate_terminal(
                        rec,
                        state="failed",
                        reason="transport_error",
                        error_code="transport_error",
                        cancel_transport=True,
                        transport_cancel_reason="transport_error",
                    )
        finally:
            self._polling = False
        self._pump_pending()
        return self._drain_results()

    def advance(self, ms: int) -> List[AsrResult]:
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        if self._closed:
            return self._drain_results()
        self._now_ms += ms
        self._polling = True
        try:
            try:
                self._transport.poll()
            except Exception:
                for rec in list(self._active.values()):
                    if rec.terminal_emitted:
                        continue
                    self._terminate_terminal(
                        rec,
                        state="failed",
                        reason="transport_error",
                        error_code="transport_error",
                        cancel_transport=True,
                        transport_cancel_reason="transport_error",
                    )
        finally:
            self._polling = False
        if self._config.final_timeout_ms is not None:
            for rec in list(self._active.values()):
                if rec.terminal_emitted or not rec.end_audio_sent:
                    continue
                rec.waiting_ms += ms
                if rec.waiting_ms >= self._config.final_timeout_ms:
                    self._terminate_terminal(
                        rec,
                        state="failed",
                        reason="asr_timeout",
                        error_code="asr_timeout",
                        cancel_transport=True,
                        transport_cancel_reason="asr_timeout",
                    )
        self._pump_pending()
        return self._drain_results()

    def _terminate_all(
        self,
        *,
        state: str,
        reason: str,
    ) -> int:
        normalized = _safe_token(reason, state)
        records = sorted(
            list(self._active.values()) + list(self._pending),
            key=lambda item: item.generation,
        )
        count = 0
        for rec in records:
            if rec.terminal_emitted:
                continue
            self._terminate_terminal(
                rec,
                state=state,
                reason=normalized,
                cancel_transport=rec.started,
                transport_cancel_reason=normalized,
            )
            count += 1
        return count

    def cancel(self, recognition_generation: int, reason: str = "cancelled") -> bool:
        if self._closed or not _is_strict_int(recognition_generation):
            return False
        normalized = _safe_token(reason, "cancelled")
        rec = self._active.get(recognition_generation)
        if rec is not None:
            if rec.terminal_emitted:
                return False
            self._terminate_terminal(
                rec,
                state="cancelled",
                reason=normalized,
                cancel_transport=True,
                transport_cancel_reason=normalized,
            )
            self._pump_pending()
            return True
        for item in list(self._pending):
            if item.generation == recognition_generation:
                if item.terminal_emitted:
                    return False
                self._pending.remove(item)
                self._terminate_terminal(
                    item,
                    state="cancelled",
                    reason=normalized,
                )
                return True
        return False

    def cancel_all(self, reason: str = "cancelled") -> int:
        if self._closed:
            return 0
        return self._terminate_all(state="cancelled", reason=reason)

    def supersede_all(self, reason: str = "superseded") -> int:
        if self._closed:
            return 0
        return self._terminate_all(state="superseded", reason=reason)

    def replace_with(
        self,
        utterance: VadUtterance,
        *,
        turn_id: str,
        reason: str = "superseded",
        transport_credential: Optional[str] = None,
    ) -> int:
        if self._closed:
            raise AsrSessionClosedError("ASR session is closed")
        self._validate_utterance(utterance, turn_id)
        credential = self._validate_transport_credential(transport_credential)
        self.supersede_all(reason)
        return self.submit_utterance(
            utterance, turn_id=turn_id, transport_credential=credential
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._terminate_all(state="cancelled", reason="session_closed")
        self._pending.clear()
        try:
            self._transport.close()
        except Exception:
            pass


class VoiceInputPipeline:
    """Streaming PCM -> frames -> energy VAD -> edge-in streaming ASR.

    Speech onset opens a recognition and sends pre-roll/confirmation audio
    immediately; committed speech chunks continue in order while the sentence
    is still being spoken; sentence end calls ``end_audio`` exactly once (never
    a second whole-utterance submission). This is audio engineering only: no
    dialogue routing, no character/policy decisions, and no logging or
    persistence of audio/text.
    """

    def __init__(
        self,
        pcm_format: PcmFormat = PcmFormat(sample_rate=16000),
        *,
        frame_ms: int = 20,
        vad_config: Optional[VadConfig] = None,
        asr_transport: StreamingAsrTransport,
        asr_config: Optional[AsrConfig] = None,
        turn_id: str = "turn-1",
        input_generation: int = 1,
        on_vad_event: Optional[Callable[[VadEvent], None]] = None,
        on_asr_result: Optional[Callable[[AsrResult], None]] = None,
        max_results_history: Optional[int] = None,
    ) -> None:
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        if on_vad_event is not None and not callable(on_vad_event):
            raise TypeError("on_vad_event must be callable or None")
        if on_asr_result is not None and not callable(on_asr_result):
            raise TypeError("on_asr_result must be callable or None")
        self._pcm_format = pcm_format
        self._turn_id = turn_id
        self._unread: Deque[AsrResult] = deque()
        self._user_vad_callback = on_vad_event
        self._user_asr_callback = on_asr_result
        self._closed = False
        self._input_finished = False
        self._active_streams: Dict[int, int] = {}
        self.vad_callback_errors = 0
        self.asr_callback_errors = 0
        self.input = StreamingVoiceInput(
            pcm_format,
            frame_ms=frame_ms,
            vad_config=vad_config,
            input_generation=input_generation,
        )
        self.asr = AsrSession(
            asr_transport,
            pcm_format,
            config=asr_config,
            on_result=self._handle_asr_result,
            max_results_history=max_results_history,
        )

    @property
    def pcm_format(self) -> PcmFormat:
        return self._pcm_format

    @property
    def turn_id(self) -> str:
        return self._turn_id

    @property
    def input_generation(self) -> int:
        return self.input.input_generation

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def results(self) -> List[AsrResult]:
        return self.asr.results

    def _handle_asr_result(self, result: AsrResult) -> None:
        self._unread.append(result)
        if self._user_asr_callback is not None:
            try:
                self._user_asr_callback(result)
            except Exception:
                self.asr_callback_errors += 1

    def _drain_unread(self) -> List[AsrResult]:
        output = list(self._unread)
        self._unread.clear()
        return output

    def _process_vad_updates(self, updates: List[VadUpdate]) -> List[VadEvent]:
        events: List[VadEvent] = []
        for update in updates:
            if isinstance(update, SpeechAudioChunk):
                generation = self._active_streams.get(update.utterance_id)
                if generation is not None:
                    self.asr.send_audio_chunk(generation, update.pcm)
                continue
            if not isinstance(update, VadEvent):
                continue
            event = update
            if self._user_vad_callback is not None:
                try:
                    self._user_vad_callback(event)
                except Exception:
                    self.vad_callback_errors += 1
            if event.type == "speech_start" and event.utterance_id is not None:
                generation = self.asr.open_utterance(
                    turn_id=self._turn_id,
                    utterance_id=event.utterance_id,
                    start_sample=event.start_sample,
                )
                self._active_streams[event.utterance_id] = generation
            elif event.type == "speech_end" and event.utterance_id is not None:
                generation = self._active_streams.pop(event.utterance_id, None)
                if generation is not None and event.utterance is not None:
                    self.asr.end_utterance_audio(
                        generation, end_sample=event.utterance.end_sample
                    )
            events.append(event)
        self.asr.poll_results()
        return events

    def feed(self, pcm: bytes) -> List[VadEvent]:
        if self._closed:
            raise AudioInputClosedError("voice input pipeline is closed")
        updates = self.input.feed_updates(pcm)
        return self._process_vad_updates(updates)

    def finish_input(self) -> List[VadEvent]:
        if self._closed:
            raise AudioInputClosedError("voice input pipeline is closed")
        if self._input_finished:
            return []
        self._input_finished = True
        updates = self.input.finish_updates()
        return self._process_vad_updates(updates)

    def begin_turn(self, turn_id: str) -> List[VadEvent]:
        """Switch business turn without leaking old candidates/pre-roll.

        Any active old utterance is finalized with reason ``turn_change`` and
        its already-open recognition is ended once under its original turn_id;
        unconfirmed old candidates become ``noise_rejected``/``turn_change``;
        old pre-roll history and unframed partial bytes are discarded. Returned
        VAD events have already been wired to ASR (no resubmission occurs).
        """

        if self._closed:
            raise AsrSessionClosedError("voice input pipeline is closed")
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        updates = self.input.begin_new_turn()
        processed = self._process_vad_updates(updates)
        self._turn_id = turn_id
        return processed

    def poll_asr(self) -> List[AsrResult]:
        if not self._closed:
            self.asr.poll_results()
        return self._drain_unread()

    def advance(self, ms: int) -> List[AsrResult]:
        if not self._closed:
            self.asr.advance(ms)
        return self._drain_unread()

    def cancel(
        self,
        recognition_generation: int,
        reason: str = "cancelled",
    ) -> bool:
        if self._closed:
            return False
        cancelled = self.asr.cancel(recognition_generation, reason)
        if cancelled:
            self._active_streams = {
                utterance_id: generation
                for utterance_id, generation in self._active_streams.items()
                if generation != recognition_generation
            }
        return cancelled

    def cancel_all(self, reason: str = "cancelled") -> int:
        if self._closed:
            return 0
        count = self.asr.cancel_all(reason)
        if count:
            self._active_streams.clear()
        return count

    def replace_with(
        self,
        utterance: VadUtterance,
        *,
        turn_id: str,
        reason: str = "superseded",
    ) -> int:
        if self._closed:
            raise AsrSessionClosedError("voice input pipeline is closed")
        generation = self.asr.replace_with(utterance, turn_id=turn_id, reason=reason)
        self._active_streams.clear()
        return generation

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._active_streams.clear()
        self.asr.close()
        self.input.close()
