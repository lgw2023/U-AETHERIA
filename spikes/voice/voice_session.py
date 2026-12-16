"""V09 unified, offline-verifiable voice session runtime.

Composes the verified V01-V08 boundaries into one deterministic runtime:

  synthetic PCM input -> optional V07 echo processing -> V03/V05 VAD + ASR
  -> transcript engineering events -> caller-supplied incremental TTS text
  (V02 PlaybackEngine) -> actual output consumption -> playback receipts and
  V08 lip events -> optional V03 barge-in interrupt / recovery.

This module makes no dialogue, character, policy, emotion, action, or content
decisions. It never turns an ASR transcript into playback text automatically;
the upstream caller explicitly submits text segments. It does not open audio
devices, read credentials, perform network I/O, or persist audio/text.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from typing import Callable, Deque, Dict, List, Optional, Tuple

from audio_input import Pcm16Framer, VadConfig, VadEvent
from barge_in import BargeInBinding, BargeInController
from echo_canceller import DuplexEchoSuppressor
from lip_timeline import LipSyncProcessor, LipTimelineError, LipObserveResult
from streaming_asr import (
    AsrConfig,
    AsrResult,
    StreamingAsrTransport,
    VoiceInputPipeline,
)
from voice_engine import (
    AudioOutput,
    DeterministicSilentSink,
    EngineClosedError,
    EngineReentrancyError,
    IncrementalStreamError,
    LipSyncCue,
    PcmFormat,
    PlaybackEngine,
    PlaybackHandle,
    PlaybackTransport,
    SegmentReceipt,
    SegmentSpec,
    StalePlaybackError,
    TurnReceipt,
)

V09_TTS_SERVICE = "dashscope-cn-beijing"
V09_TTS_MODEL = "qwen3-tts-flash-realtime"
V09_TTS_VOICE = "Momo"
V09_TTS_ENDPOINT = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"
)
V09_ASR_SERVICE = "dashscope-cn-beijing"
V09_ASR_MODEL = "qwen3-asr-flash-realtime"
V09_ASR_ENDPOINT = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
)
MAX_ADVANCE_MS = 60_000
_DEFAULT_MAX_INPUT_CHUNK_BYTES = 1_048_576
_DEFAULT_MAX_LIPSYNC_HISTORY = 2048
_DEFAULT_MAX_SEGMENT_RECEIPTS = 1024
_DEFAULT_MAX_TURN_RECEIPTS = 256
_DEFAULT_MAX_ASR_RESULTS = 512

VOICE_SESSION_EVENT_TYPES = frozenset(
    {"vad", "barge_in", "transcript", "segment_receipt", "turn_receipt", "lip", "error"}
)


def _bytes_like_nbytes(data: object) -> int:
    if isinstance(data, (bytes, bytearray)):
        return len(data)
    if isinstance(data, memoryview):
        return data.nbytes
    raise TypeError("PCM must be bytes-like")


class VoiceSessionError(RuntimeError):
    """Stable-code runtime/control error for V09."""

    def __init__(self, code: str, message: Optional[str] = None) -> None:
        self.code = code
        super().__init__(message or f"V09 voice session error: {code}")


@dataclass(frozen=True)
class VoiceSessionEvent:
    """Engineering-only event. Never contains raw audio or submitted TTS text."""

    type: str
    at_ms: int
    session_id: str
    scope_id: str
    state: Optional[str] = None
    reason: Optional[str] = None
    error_code: Optional[str] = None
    playback_id: Optional[int] = None
    turn_id: Optional[str] = None
    segment_id: Optional[str] = None
    seq: Optional[int] = None
    utterance_id: Optional[int] = None
    input_generation: Optional[int] = None
    recognition_generation: Optional[int] = None
    binding_generation: Optional[int] = None
    text: Optional[str] = None
    is_final: Optional[bool] = None
    terminal: Optional[bool] = None
    received_bytes: Optional[int] = None
    consumed_bytes: Optional[int] = None
    consumed_frames: Optional[int] = None
    position_ms: Optional[float] = None
    received_complete: Optional[bool] = None
    playback_complete: Optional[bool] = None
    lip_value: Optional[float] = None
    lip_ms: Optional[float] = None
    audio_start_ms: Optional[float] = None
    audio_end_ms: Optional[float] = None
    sample_start: Optional[int] = None
    sample_end: Optional[int] = None

    @property
    def kind(self) -> str:
        return self.type

    def to_dict(self) -> Dict[str, object]:
        return {key: value for key, value in asdict(self).items() if value is not None}


class _ObservingLipProcessor:
    """Delegates V08 lip processing and observes the post-update result."""

    requires_binding_generation = True

    def __init__(
        self,
        inner: LipSyncProcessor,
        on_observation: Callable[[LipSyncCue, LipObserveResult], None],
        *,
        allowed: Callable[[], bool],
    ) -> None:
        self._inner = inner
        self._on_observation = on_observation
        self._allowed = allowed

    @property
    def binding_generation(self) -> int:
        if not self._allowed():
            return 0
        return self._inner.binding_generation

    def on_playback_started(self, *args: object, **kwargs: object) -> bool:
        if not self._allowed():
            return False
        return self._inner.on_playback_started(*args, **kwargs)

    def observe_cue(self, cue: LipSyncCue, **kwargs: object) -> LipObserveResult:
        if not self._allowed():
            result = LipObserveResult(
                accepted=False,
                reason="session_capability_disabled",
                openness=0.0,
                playback_ms=float(cue.end_ms),
                playback_id=cue.playback_id,
            )
            self._on_observation(cue, result)
            return result
        result = self._inner.observe_cue(cue, **kwargs)
        self._on_observation(cue, result)
        return result


class VoiceSession:
    """Single-caller deterministic voice runtime for A-line upstream use.

    The session owns one V02 playback engine, one V03/V05 input/VAD/ASR
    pipeline, an optional V07 echo processor, a V08 lip processor, and an
    opt-in V03 barge-in controller. ``advance(ms)`` drives the shared virtual
    playback/session clock and ASR timers in bounded ``block_ms`` steps.
    """

    def __init__(
        self,
        *,
        asr_transport: StreamingAsrTransport,
        tts_transport: PlaybackTransport,
        sink: Optional[AudioOutput] = None,
        output_format: Optional[PcmFormat] = None,
        input_format: Optional[PcmFormat] = None,
        vad_config: Optional[VadConfig] = None,
        asr_config: Optional[AsrConfig] = None,
        input_frame_ms: int = 20,
        block_ms: int = 10,
        input_generation: int = 1,
        input_turn_id: str = "voice-input-turn",
        session_id: str = "voice-session",
        scope_id: str = "voice-session",
        character_id: Optional[str] = None,
        voice_enabled: bool = False,
        lip_capable: bool = False,
        lip_processor: Optional[LipSyncProcessor] = None,
        echo_processor: Optional[DuplexEchoSuppressor] = None,
        echo_enabled: bool = False,
        max_reference_frames: int = 256,
        max_input_chunk_bytes: int = _DEFAULT_MAX_INPUT_CHUNK_BYTES,
        max_lipsync_history: int = _DEFAULT_MAX_LIPSYNC_HISTORY,
        max_segment_receipts: int = _DEFAULT_MAX_SEGMENT_RECEIPTS,
        max_turn_receipts: int = _DEFAULT_MAX_TURN_RECEIPTS,
        max_asr_results: int = _DEFAULT_MAX_ASR_RESULTS,
        barge_in_enabled: bool = False,
        barge_in_reason: str = "barge_in",
        max_events: int = 2048,
        on_event: Optional[Callable[[VoiceSessionEvent], None]] = None,
        max_buffered_bytes_per_segment: int = 4 * 1024 * 1024,
        max_buffered_bytes_total: int = 16 * 1024 * 1024,
        input_idle_timeout_ms: Optional[int] = 10_000,
        first_audio_timeout_ms: Optional[int] = 10_000,
        stall_timeout_ms: Optional[int] = 10_000,
        max_incremental_segments: int = 256,
        max_incremental_text_bytes: int = 256 * 1024,
    ) -> None:
        if not isinstance(block_ms, int) or isinstance(block_ms, bool) or block_ms <= 0:
            raise ValueError("block_ms must be a positive integer")
        if input_format is None:
            input_format = PcmFormat(sample_rate=16000)
        if not isinstance(input_format, PcmFormat) or input_format.sample_rate != 16000:
            raise ValueError("V09 input_format must be 16 kHz mono PCM16LE")
        if sink is None:
            actual_format = output_format or PcmFormat(sample_rate=24000)
            if not isinstance(actual_format, PcmFormat):
                raise TypeError("output_format must be a PcmFormat")
            sink = DeterministicSilentSink(actual_format)
        else:
            if not isinstance(sink, AudioOutput):
                raise TypeError("sink must implement AudioOutput")
            if output_format is not None and output_format != sink.format:
                raise ValueError("output_format must match sink.format")
            actual_format = sink.format
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id must be a non-empty string")
        if not isinstance(scope_id, str) or not scope_id:
            raise ValueError("scope_id must be a non-empty string")
        if not isinstance(input_turn_id, str) or not input_turn_id:
            raise ValueError("input_turn_id must be a non-empty string")
        if character_id is not None and (
            not isinstance(character_id, str) or not character_id
        ):
            raise ValueError("character_id must be None or a non-empty string")
        for name, value in (
            ("voice_enabled", voice_enabled),
            ("lip_capable", lip_capable),
            ("echo_enabled", echo_enabled),
            ("barge_in_enabled", barge_in_enabled),
        ):
            if not isinstance(value, bool):
                raise TypeError(f"{name} must be a bool")
        for name, value in (
            ("max_events", max_events),
            ("max_reference_frames", max_reference_frames),
            ("max_input_chunk_bytes", max_input_chunk_bytes),
            ("max_lipsync_history", max_lipsync_history),
            ("max_segment_receipts", max_segment_receipts),
            ("max_turn_receipts", max_turn_receipts),
            ("max_asr_results", max_asr_results),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if on_event is not None and not callable(on_event):
            raise TypeError("on_event must be callable or None")
        self._validate_fixed_profiles(asr_transport, tts_transport)
        if echo_processor is not None:
            if not isinstance(echo_processor, DuplexEchoSuppressor):
                raise TypeError("echo_processor must be a DuplexEchoSuppressor")
            if echo_processor.closed:
                raise VoiceSessionError("echo_closed")
            if echo_processor.format.sample_rate != input_format.sample_rate:
                raise ValueError("echo_processor format must match 16 kHz input")
            if echo_processor.enabled and not echo_enabled:
                raise ValueError(
                    "echo_processor is enabled but echo_enabled=False; "
                    "explicit echo opt-in is required"
                )
            if echo_enabled and not echo_processor.enabled:
                echo_processor.set_enabled(True)
            self._echo = echo_processor
        elif echo_enabled:
            self._echo = DuplexEchoSuppressor(enabled=True)
        else:
            self._echo = None
        if lip_processor is not None:
            if not isinstance(lip_processor, LipSyncProcessor):
                raise TypeError("lip_processor must be a LipSyncProcessor")
            if lip_processor.closed:
                raise VoiceSessionError("lip_closed")
            if lip_processor.enabled and not (voice_enabled and lip_capable):
                raise ValueError(
                    "enabled lip_processor requires explicit voice_enabled=True "
                    "and lip_capable=True"
                )
            self._lip_processor = lip_processor
        else:
            self._lip_processor = LipSyncProcessor(
                enabled=True,
                voice_enabled=voice_enabled,
                lip_capable=lip_capable,
                scope_id=scope_id,
                character_id=character_id,
                sample_rate=actual_format.sample_rate,
            )
        self._input_format = input_format
        self._output_format = actual_format
        self._session_id = session_id
        self._scope_id = scope_id
        self._character_id = character_id
        self._voice_enabled = voice_enabled
        self._lip_capable = lip_capable
        self._echo_enabled = echo_enabled
        self._max_reference_frames = max_reference_frames
        self._max_input_chunk_bytes = max_input_chunk_bytes
        self._max_lipsync_history = max_lipsync_history
        self._max_segment_receipts = max_segment_receipts
        self._max_turn_receipts = max_turn_receipts
        self._max_asr_results = max_asr_results
        self._max_events = max_events
        self._on_event = on_event
        self._events: Deque[VoiceSessionEvent] = deque(maxlen=max_events)
        self._unread: Deque[VoiceSessionEvent] = deque(maxlen=max_events)
        self._events_truncated = 0
        self._unread_truncated = 0
        self._event_callback_errors = 0
        self._collector: Optional[List[VoiceSessionEvent]] = None
        self._in_event_callback = False
        self._closed = False
        self._closing = False
        self._revoked = False
        self._close_errors = 0
        self._input_finished = False
        self._input_turn_id = input_turn_id
        self._text_handle: Optional[PlaybackHandle] = None
        self._text_next_seq = 0
        self._next_turn_index = 1
        self._pipeline = VoiceInputPipeline(
            input_format,
            frame_ms=input_frame_ms,
            vad_config=vad_config,
            asr_transport=asr_transport,
            asr_config=asr_config,
            turn_id=input_turn_id,
            input_generation=input_generation,
            on_vad_event=self._on_vad_event,
            on_asr_result=self._on_asr_result,
            max_results_history=max_asr_results,
        )
        self._lip_wrapper = _ObservingLipProcessor(
            self._lip_processor,
            self._on_lip_observation,
            allowed=self._lip_allowed,
        )
        self._engine = PlaybackEngine(
            tts_transport,
            sink,
            block_ms=block_ms,
            max_buffered_bytes_per_segment=max_buffered_bytes_per_segment,
            max_buffered_bytes_total=max_buffered_bytes_total,
            input_idle_timeout_ms=input_idle_timeout_ms,
            first_audio_timeout_ms=first_audio_timeout_ms,
            stall_timeout_ms=stall_timeout_ms,
            max_incremental_segments=max_incremental_segments,
            max_incremental_text_bytes=max_incremental_text_bytes,
            on_segment_receipt=self._on_segment_receipt,
            on_turn_receipt=self._on_turn_receipt,
            lip_sync_processor=self._lip_wrapper,
            max_lipsync_history=max_lipsync_history,
            max_segment_receipts=max_segment_receipts,
            max_turn_receipts=max_turn_receipts,
        )
        self._block_ms = block_ms
        self._barge_in_requested = barge_in_enabled
        self._barge_in = BargeInController(
            self._engine,
            enabled=barge_in_enabled and voice_enabled,
            reason=barge_in_reason,
        )
        self._barge_in_binding: Optional[BargeInBinding] = None
        self._input_framer = Pcm16Framer(input_format, frame_ms=10)
        self._reference_pending = b""
        self._reference_queue: Deque[Tuple[int, bytes]] = deque()
        self._reference_frames_dropped = 0
        self._reference_partial_bytes_dropped = 0
        self._echo_frames_processed = 0
        self._echo_modes: Dict[str, int] = {}
        self._echo_error = False
        self._echo_generation = self._current_echo_generation()

    @staticmethod
    def _validate_fixed_profiles(
        asr_transport: StreamingAsrTransport, tts_transport: PlaybackTransport
    ) -> None:
        if asr_transport is None:
            raise TypeError("asr_transport is required")
        if tts_transport is None:
            raise TypeError("tts_transport is required")
        for name in ("open", "send_audio", "end_audio", "cancel", "close"):
            if not callable(getattr(asr_transport, name, None)):
                raise TypeError(f"asr_transport must provide callable {name}()")
        for name in ("start", "append_segment", "end_input", "stop", "close"):
            if not callable(getattr(tts_transport, name, None)):
                raise TypeError(f"tts_transport must provide callable {name}()")
        tts_model = getattr(tts_transport, "model", None)
        if tts_model is not None and tts_model != V09_TTS_MODEL:
            raise ValueError("V09 TTS model is fixed to qwen3-tts-flash-realtime")
        tts_voice = getattr(tts_transport, "voice", None)
        if tts_voice is not None and tts_voice != V09_TTS_VOICE:
            raise ValueError("V09 TTS voice is fixed to Momo")
        tts_service = getattr(tts_transport, "service", None)
        if tts_service is not None and tts_service != V09_TTS_SERVICE:
            raise ValueError("V09 TTS service is fixed to dashscope-cn-beijing")
        tts_endpoint = getattr(tts_transport, "endpoint", None)
        if tts_endpoint is not None and tts_endpoint != V09_TTS_ENDPOINT:
            raise ValueError("V09 TTS endpoint is fixed to Beijing qwen3-tts endpoint")
        asr_model = getattr(asr_transport, "model", None)
        if asr_model is not None and asr_model != V09_ASR_MODEL:
            raise ValueError("V09 ASR model is fixed to qwen3-asr-flash-realtime")
        asr_service = getattr(asr_transport, "service", None)
        if asr_service is not None and asr_service != V09_ASR_SERVICE:
            raise ValueError("V09 ASR service is fixed to dashscope-cn-beijing")
        asr_endpoint = getattr(asr_transport, "endpoint", None)
        if asr_endpoint is not None and asr_endpoint != V09_ASR_ENDPOINT:
            raise ValueError("V09 ASR endpoint is fixed to qwen3-asr-realtime endpoint")
        asr_sample_rate = getattr(asr_transport, "sample_rate", None)
        if asr_sample_rate is not None and asr_sample_rate != 16000:
            raise ValueError("V09 ASR sample rate is fixed to 16 kHz")

    # ------------------------------------------------------------------ properties
    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def scope_id(self) -> str:
        return self._scope_id

    @property
    def character_id(self) -> Optional[str]:
        return self._character_id

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def revoked(self) -> bool:
        return self._revoked

    @property
    def voice_enabled(self) -> bool:
        return (
            self._voice_enabled
            and not self._revoked
            and not self._closed
            and not self._closing
        )

    @property
    def lip_capable(self) -> bool:
        return (
            self._lip_capable
            and not self._revoked
            and not self._closed
            and not self._closing
        )

    def _lip_allowed(self) -> bool:
        return self.voice_enabled and self.lip_capable

    @property
    def now_ms(self) -> int:
        return self._engine.now_ms

    @property
    def events(self) -> List[VoiceSessionEvent]:
        return list(self._events)

    @property
    def events_truncated(self) -> int:
        return self._events_truncated

    @property
    def active_playback_handle(self) -> Optional[PlaybackHandle]:
        handle = self._text_handle
        if handle is None:
            return None
        active = self._engine.active_handle
        if (
            active is None
            or active.playback_id != handle.playback_id
            or active.turn_id != handle.turn_id
        ):
            return None
        return handle

    @property
    def active_turn_id(self) -> Optional[str]:
        handle = self.active_playback_handle
        return handle.turn_id if handle is not None else None

    @property
    def input_generation(self) -> int:
        return self._pipeline.input_generation

    @property
    def input_turn_id(self) -> str:
        return self._input_turn_id

    @property
    def input_finished(self) -> bool:
        return self._input_finished

    @property
    def playback_engine(self) -> PlaybackEngine:
        return self._engine

    @property
    def input_pipeline(self) -> VoiceInputPipeline:
        return self._pipeline

    @property
    def lip_processor(self) -> LipSyncProcessor:
        return self._lip_processor

    @property
    def echo_processor(self) -> Optional[DuplexEchoSuppressor]:
        return self._echo

    @property
    def barge_in_controller(self) -> BargeInController:
        return self._barge_in

    @property
    def current_mouth(self) -> float:
        if not self._lip_allowed():
            return 0.0
        return float(self._lip_processor.current_openness)

    @property
    def lip_timeline_points(self) -> List[Tuple[float, float]]:
        return list(self._lip_processor.timeline_points)

    @property
    def lipsync_timeline(self) -> List[LipSyncCue]:
        return list(self._engine.lipsync_timeline)

    @property
    def asr_results(self) -> List[AsrResult]:
        return list(self._pipeline.asr.results)

    @property
    def segment_receipts(self) -> List[SegmentReceipt]:
        return list(self._engine.segment_receipts)

    @property
    def turn_receipts(self) -> List[TurnReceipt]:
        return list(self._engine.turn_receipts)

    def export_lip_timeline(self) -> Dict[str, object]:
        return self._lip_processor.export_timeline()

    def export_lip_fixture(self, *, fps: int = 30) -> Dict[str, object]:
        return self._lip_processor.export_fixture(fps=fps)

    # ------------------------------------------------------------------ event plumbing
    def _emit_event(self, kind: str, **fields: object) -> Optional[VoiceSessionEvent]:
        if kind not in VOICE_SESSION_EVENT_TYPES:
            raise VoiceSessionError("invalid_event_type")
        if self._closed:
            return None
        event = VoiceSessionEvent(
            type=kind,
            at_ms=int(self._engine.now_ms),
            session_id=self._session_id,
            scope_id=self._scope_id,
            **fields,
        )
        if len(self._events) >= self._max_events:
            self._events_truncated += 1
        self._events.append(event)
        if len(self._unread) >= self._max_events:
            self._unread_truncated += 1
        self._unread.append(event)
        if self._collector is not None:
            self._collector.append(event)
        if self._on_event is not None:
            self._in_event_callback = True
            try:
                self._on_event(event)
            except Exception:
                self._event_callback_errors += 1
            finally:
                self._in_event_callback = False
        return event

    def _emit_error(self, code: str, *, reason: Optional[str] = None, **fields: object) -> None:
        self._emit_event(
            "error",
            state="error",
            error_code=code,
            reason=reason,
            **fields,
        )

    def _check_mutable(self) -> None:
        if self._closed or self._closing:
            raise VoiceSessionError("closed")
        if self._revoked:
            raise VoiceSessionError("revoked")
        if self._in_event_callback:
            raise VoiceSessionError("callback_reentrant")

    def _start_collect(self) -> Tuple[List[VoiceSessionEvent], bool]:
        if self._collector is not None:
            return self._collector, False
        collected: List[VoiceSessionEvent] = []
        self._collector = collected
        return collected, True

    def _finish_collect(self, own: bool) -> None:
        if own:
            self._collector = None

    def drain_events(self) -> List[VoiceSessionEvent]:
        output = list(self._unread)
        self._unread.clear()
        return output

    # ------------------------------------------------------------------ internal callbacks
    def _on_vad_event(self, event: VadEvent) -> None:
        if self._closed:
            return
        self._emit_event(
            "vad",
            state=event.type,
            reason=event.reason,
            utterance_id=event.utterance_id,
            input_generation=event.input_generation,
            sample_start=event.start_sample,
            sample_end=event.end_sample,
            audio_start_ms=float(event.start_ms),
            audio_end_ms=float(event.end_ms),
        )
        binding = self._barge_in_binding
        if (
            binding is not None
            and event.type == "speech_start"
            and not self._barge_in.closed
            and not self._barge_in.binding_triggered
        ):
            turn_id_before = (
                self._text_handle.turn_id if self._text_handle is not None else None
            )
            result = self._barge_in.on_vad_event(binding, event)
            self._emit_event(
                "barge_in",
                state=result.action,
                reason=result.reason,
                playback_id=result.playback_id,
                turn_id=turn_id_before,
                utterance_id=result.utterance_id,
                input_generation=result.input_generation,
                binding_generation=result.binding_generation,
            )

    def _on_asr_result(self, result: AsrResult) -> None:
        if self._closed:
            return
        fields: Dict[str, object] = {
            "state": result.state,
            "reason": result.reason,
            "error_code": result.error_code,
            "turn_id": result.turn_id,
            "utterance_id": result.utterance_id,
            "recognition_generation": result.recognition_generation,
            "input_generation": self.input_generation,
            "text": result.text,
            "is_final": result.is_final,
            "terminal": result.terminal,
            "audio_start_ms": result.start_ms,
            "audio_end_ms": result.end_ms,
        }
        self._emit_event("transcript", **fields)
        if result.state == "failed" or result.error_code:
            self._emit_error(
                result.error_code or "asr_failed",
                reason=result.reason,
                turn_id=result.turn_id,
                utterance_id=result.utterance_id,
                recognition_generation=result.recognition_generation,
            )

    def _on_segment_receipt(self, receipt: SegmentReceipt) -> None:
        if self._closed:
            return
        self._emit_event(
            "segment_receipt",
            state=receipt.state,
            reason=receipt.reason,
            playback_id=receipt.playback_id,
            turn_id=receipt.turn_id,
            seq=receipt.seq,
            segment_id=receipt.segment_id,
            terminal=receipt.terminal,
            received_bytes=receipt.received_bytes,
            consumed_bytes=receipt.consumed_bytes,
            consumed_frames=receipt.consumed_frames,
            position_ms=receipt.position_ms,
            received_complete=receipt.received_complete,
            playback_complete=receipt.playback_complete,
        )

    def _on_turn_receipt(self, receipt: TurnReceipt) -> None:
        if self._closed:
            return
        self._emit_event(
            "turn_receipt",
            state=receipt.state,
            reason=receipt.reason,
            error_code=receipt.error_code,
            playback_id=receipt.playback_id,
            turn_id=receipt.turn_id,
            terminal=receipt.terminal,
            received_bytes=receipt.received_bytes,
            consumed_bytes=receipt.consumed_bytes,
            consumed_frames=receipt.consumed_frames,
            position_ms=receipt.position_ms,
        )
        if receipt.state == "failed":
            self._emit_error(
                receipt.error_code or "playback_failed",
                reason=receipt.reason,
                playback_id=receipt.playback_id,
                turn_id=receipt.turn_id,
            )
        if (
            self._text_handle is not None
            and self._text_handle.playback_id == receipt.playback_id
            and self._text_handle.turn_id == receipt.turn_id
        ):
            self._text_handle = None
            self._text_next_seq = 0
        binding = self._barge_in_binding
        if binding is not None and binding.playback_id == receipt.playback_id:
            if not self._barge_in.closed:
                self._barge_in.disarm()
            self._barge_in_binding = None
        if receipt.terminal:
            self._clear_reference_state()

    def _on_lip_observation(self, cue: LipSyncCue, result: LipObserveResult) -> None:
        if self._closed:
            return
        if not result.accepted and cue.kind != "reset":
            return
        reason = cue.reason if cue.kind == "reset" and cue.reason else result.reason
        self._emit_event(
            "lip",
            state=cue.kind,
            reason=reason,
            playback_id=cue.playback_id,
            turn_id=cue.turn_id,
            lip_value=float(result.openness),
            lip_ms=float(result.playback_ms),
            binding_generation=int(self._lip_wrapper.binding_generation),
        )

    # ------------------------------------------------------------------ echo helpers
    def _current_echo_generation(self) -> int:
        if self._echo is None:
            return 1
        try:
            diagnostics = self._echo.diagnostics()
            return int(diagnostics.get("generation", 1))
        except Exception:
            return 1

    def _discard_reference_frames(self, *, stale_only: bool) -> int:
        dropped = 0
        if stale_only:
            while (
                self._reference_queue
                and self._reference_queue[0][0] != self._echo_generation
            ):
                self._reference_queue.popleft()
                dropped += 1
            self._reference_frames_dropped += dropped
        else:
            dropped = self._clear_reference_state()
        return dropped

    def _clear_reference_state(self) -> int:
        dropped = len(self._reference_queue)
        self._reference_frames_dropped += dropped
        self._reference_queue.clear()
        if self._reference_pending:
            self._reference_partial_bytes_dropped += len(self._reference_pending)
        self._reference_pending = b""
        return dropped

    def _begin_echo_generation(self) -> None:
        self._clear_reference_state()
        if self._echo is None or self._echo.closed:
            return
        try:
            diagnostics = self._echo.diagnostics()
            current = int(diagnostics.get("generation", self._echo_generation))
            target = max(self._echo_generation, current) + 1
            self._echo.begin_generation(target, preserve_echo_path=False)
            self._echo_generation = target
        except Exception:
            self._echo_error = True
            self._emit_error("echo_generation_failed")

    def _push_reference_pcm(self, pcm: object) -> int:
        if self._echo is None:
            raise VoiceSessionError("echo_unavailable")
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise TypeError("reference PCM must be bytes-like")
        raw_size = _bytes_like_nbytes(pcm)
        frame_bytes = self._input_format.bytes_for_frames(
            self._input_format.frames_for_ms(10)
        )
        if raw_size > self._max_reference_frames * frame_bytes:
            self._emit_error(
                "reference_backlog_limit",
                reason="reference_chunk_too_large",
            )
            raise VoiceSessionError("reference_backlog_limit")
        data = bytes(pcm)
        if not data:
            return 0
        combined = self._reference_pending + data
        if len(combined) % 2:
            effective = combined[:-1]
            carry = combined[-1:]
        else:
            effective = combined
            carry = b""
        frame_count = len(effective) // frame_bytes
        if frame_count > self._max_reference_frames - len(self._reference_queue):
            self._emit_error(
                "reference_backlog_limit",
                reason="reference_queue_full",
            )
            raise VoiceSessionError("reference_backlog_limit")
        leftover = effective[frame_count * frame_bytes :] + carry
        for index in range(frame_count):
            start = index * frame_bytes
            self._reference_queue.append(
                (self._echo_generation, effective[start : start + frame_bytes])
            )
        self._reference_pending = leftover
        return frame_count

    def _pop_reference_frame(self) -> Optional[bytes]:
        self._discard_reference_frames(stale_only=True)
        if not self._reference_queue:
            return None
        return self._reference_queue.popleft()[1]

    def _echo_usable(self) -> bool:
        return (
            self._echo_enabled
            and self._echo is not None
            and not self._echo.closed
            and not self._echo_error
            and bool(self._echo.enabled)
        )

    def _process_echo_frame(
        self, mic_pcm: bytes, *, allow_reference: bool = True
    ) -> None:
        reference = self._pop_reference_frame() if allow_reference else None
        try:
            result = self._echo.process_frame(  # type: ignore[union-attr]
                mic_pcm,
                reference,
                reference_present=reference is not None,
                generation=self._echo_generation,
            )
        except Exception:
            self._emit_error("echo_failed", reason="echo_frame_failed")
            raise VoiceSessionError("echo_failed") from None
        self._echo_frames_processed += 1
        self._echo_modes[result.mode] = self._echo_modes.get(result.mode, 0) + 1
        if not result.accepted or not result.pcm:
            return
        try:
            self._pipeline.feed(result.pcm)
        except Exception:
            self._emit_error("input_feed_failed", reason="pipeline_feed_failed")
            raise
        self._pipeline.poll_asr()

    def _reset_input_state_after_cancel(self) -> None:
        """Discard old VAD/pre-roll/echo carry after cancel/disable/revoke."""

        if not self._barge_in.closed:
            self._barge_in.disarm()
        self._barge_in_binding = None
        try:
            self._pipeline.begin_turn(self._input_turn_id)
            self._pipeline.poll_asr()
        except Exception:
            pass
        self._clear_reference_state()
        self._input_framer = Pcm16Framer(self._input_format, frame_ms=10)

    # ------------------------------------------------------------------ input API
    def feed_input_pcm(
        self,
        pcm: object,
        *,
        reference_pcm: Optional[object] = None,
        reference_present: bool = True,
    ) -> List[VoiceSessionEvent]:
        """Feed synthetic 16 kHz mic PCM through optional echo -> VAD -> ASR."""

        self._check_mutable()
        if not self._voice_enabled:
            self._emit_error("voice_disabled", reason="input_rejected")
            raise VoiceSessionError("voice_disabled")
        if self._input_finished:
            self._emit_error("input_finished", reason="input_rejected")
            raise VoiceSessionError("input_finished")
        if not isinstance(reference_present, bool):
            raise TypeError("reference_present must be a bool")
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise TypeError("input PCM must be bytes-like")
        raw_size = _bytes_like_nbytes(pcm)
        if raw_size > self._max_input_chunk_bytes:
            self._emit_error(
                "input_chunk_too_large",
                reason="chunk_exceeds_limit",
            )
            raise VoiceSessionError("input_chunk_too_large")
        data = bytes(pcm)
        collected, own = self._start_collect()
        try:
            echo_usable = self._echo_usable()
            if echo_usable:
                if reference_pcm is not None:
                    if not isinstance(reference_pcm, (bytes, bytearray, memoryview)):
                        raise TypeError("reference PCM must be bytes-like")
                    self._push_reference_pcm(reference_pcm)
            if data:
                frames = self._input_framer.feed(data)
                if echo_usable:
                    for frame in frames:
                        self._process_echo_frame(
                            frame.pcm, allow_reference=reference_present
                        )
                elif frames:
                    try:
                        for frame in frames:
                            self._pipeline.feed(frame.pcm)
                        self._pipeline.poll_asr()
                    except Exception:
                        self._emit_error(
                            "input_feed_failed", reason="pipeline_feed_failed"
                        )
                        raise
            return collected
        finally:
            self._finish_collect(own)

    def push_reference_pcm(self, pcm: object) -> int:
        """Queue synthetic 16 kHz playback-reference PCM for optional echo."""

        self._check_mutable()
        if not self._voice_enabled:
            self._emit_error("voice_disabled", reason="reference_rejected")
            raise VoiceSessionError("voice_disabled")
        if self._input_finished:
            self._emit_error("input_finished", reason="reference_rejected")
            raise VoiceSessionError("input_finished")
        if not self._echo_usable():
            self._emit_error("echo_unavailable", reason="echo_disabled")
            raise VoiceSessionError("echo_unavailable")
        count = self._push_reference_pcm(pcm)
        return count

    def finish_input(self) -> List[VoiceSessionEvent]:
        self._check_mutable()
        if not self._voice_enabled:
            self._emit_error("voice_disabled", reason="input_rejected")
            raise VoiceSessionError("voice_disabled")
        if self._input_finished:
            return []
        collected, own = self._start_collect()
        try:
            self._input_finished = True
            echo_usable = self._echo_usable()
            report = self._input_framer.finish()
            for frame in report.frames:
                if frame.partial:
                    if frame.pcm:
                        self._pipeline.feed(frame.pcm)
                        self._pipeline.poll_asr()
                elif echo_usable:
                    self._process_echo_frame(
                        frame.pcm, allow_reference=False
                    )
                else:
                    if frame.pcm:
                        self._pipeline.feed(frame.pcm)
                        self._pipeline.poll_asr()
            self._clear_reference_state()
            self._pipeline.finish_input()
            self._pipeline.poll_asr()
            return collected
        finally:
            self._finish_collect(own)

    def begin_input_turn(self, turn_id: str) -> List[VoiceSessionEvent]:
        """Switch the input business turn without leaking old VAD/ASR state."""

        self._check_mutable()
        if not self._voice_enabled:
            self._emit_error("voice_disabled", reason="input_turn_rejected")
            raise VoiceSessionError("voice_disabled")
        if self._input_finished:
            self._emit_error("input_finished", reason="input_turn_rejected")
            raise VoiceSessionError("input_finished")
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        collected, own = self._start_collect()
        try:
            if not self._barge_in.closed:
                self._barge_in.disarm()
            self._barge_in_binding = None
            self._clear_reference_state()
            self._input_framer = Pcm16Framer(self._input_format, frame_ms=10)
            try:
                self._pipeline.begin_turn(turn_id)
                self._pipeline.poll_asr()
            except Exception:
                self._emit_error(
                    "input_turn_failed", reason="pipeline_turn_change_failed"
                )
                raise
            self._input_turn_id = turn_id
            return collected
        finally:
            self._finish_collect(own)

    # ------------------------------------------------------------------ playback API
    def start_text_turn(
        self,
        turn_id: Optional[str] = None,
        *,
        arm_barge_in: bool = False,
    ) -> PlaybackHandle:
        """Open a new explicit incremental TTS turn for upstream text segments."""

        self._check_mutable()
        if not isinstance(arm_barge_in, bool):
            raise TypeError("arm_barge_in must be a bool")
        if turn_id is None:
            turn_id = f"voice-turn-{self._next_turn_index}"
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        self._clear_reference_state()
        if not self._barge_in.closed:
            self._barge_in.disarm()
        self._barge_in_binding = None
        try:
            handle = self._engine.open_turn(turn_id)
        except Exception:
            self._emit_error("open_turn_failed", reason="open_turn_failed", turn_id=turn_id)
            raise
        self._next_turn_index += 1
        if self._engine.active_handle is not None:
            self._text_handle = handle
            self._text_next_seq = 0
            self._begin_echo_generation()
            if arm_barge_in:
                self._arm_barge_in()
        else:
            self._text_handle = None
            self._text_next_seq = 0
        return handle

    def _require_owned_text_handle(
        self, handle: Optional[PlaybackHandle], *, operation: str
    ) -> PlaybackHandle:
        current = self.active_playback_handle
        if handle is None:
            if current is None:
                self._emit_error(
                    "no_open_text_turn",
                    reason=f"{operation}_without_open_turn",
                )
                raise VoiceSessionError("no_open_text_turn")
            return current
        if not isinstance(handle, PlaybackHandle):
            self._emit_error(
                "stale_playback",
                reason="invalid_handle_type",
                turn_id=getattr(handle, "turn_id", None),
            )
            raise StalePlaybackError("handle must be a PlaybackHandle")
        if current is None or handle is not current:
            self._emit_error(
                "stale_playback",
                reason="handle_not_owned",
                playback_id=handle.playback_id,
                turn_id=handle.turn_id,
            )
            raise StalePlaybackError(
                "playback handle is not the active object owned by this VoiceSession"
            )
        return current

    def _validate_control_handle(
        self, handle: Optional[PlaybackHandle]
    ) -> bool:
        if handle is None:
            return True
        current = self.active_playback_handle
        if not isinstance(handle, PlaybackHandle):
            self._emit_error(
                "stale_playback",
                reason="invalid_handle_type",
            )
            return False
        if current is None or handle is not current:
            self._emit_error(
                "stale_playback",
                reason="handle_not_owned",
                playback_id=handle.playback_id,
                turn_id=handle.turn_id,
            )
            return False
        return True

    def append_text_segment(
        self,
        text: str,
        segment_id: Optional[str] = None,
        *,
        handle: Optional[PlaybackHandle] = None,
    ) -> SegmentSpec:
        """Submit one upstream-finalized incremental text segment to TTS."""

        self._check_mutable()
        target = self._require_owned_text_handle(handle, operation="append")
        seq = self._text_next_seq
        try:
            spec = self._engine.append_segment(
                target, seq, text, segment_id=segment_id
            )
        except Exception as exc:
            code = "append_segment_failed"
            if isinstance(exc, StalePlaybackError):
                code = "stale_playback"
            elif isinstance(exc, IncrementalStreamError):
                code = "incremental_stream_error"
            elif isinstance(exc, EngineClosedError):
                code = "engine_closed"
            elif isinstance(exc, EngineReentrancyError):
                code = "engine_reentrant"
            self._emit_error(
                code,
                reason=type(exc).__name__,
                playback_id=getattr(target, "playback_id", None),
                turn_id=getattr(target, "turn_id", None),
            )
            raise
        self._text_next_seq += 1
        return spec

    def end_text_input(self, *, handle: Optional[PlaybackHandle] = None) -> bool:
        """Seal the current incremental text input (idempotent via engine)."""

        self._check_mutable()
        target = self._require_owned_text_handle(handle, operation="end")
        try:
            sealed = self._engine.end_input(target)
        except Exception as exc:
            code = "end_input_failed"
            if isinstance(exc, StalePlaybackError):
                code = "stale_playback"
            elif isinstance(exc, IncrementalStreamError):
                code = "incremental_stream_error"
            elif isinstance(exc, EngineClosedError):
                code = "engine_closed"
            elif isinstance(exc, EngineReentrancyError):
                code = "engine_reentrant"
            self._emit_error(
                code,
                reason=type(exc).__name__,
                playback_id=getattr(target, "playback_id", None),
                turn_id=getattr(target, "turn_id", None),
            )
            raise
        return sealed

    def advance(self, ms: int) -> List[VoiceSessionEvent]:
        """Advance unified controllable playback/session and ASR clocks."""

        if self._closed or self._closing:
            raise VoiceSessionError("closed")
        if self._in_event_callback:
            raise VoiceSessionError("callback_reentrant")
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        if ms > MAX_ADVANCE_MS:
            self._emit_error(
                "clock_advance_limit",
                reason="advance_exceeds_bound",
            )
            raise VoiceSessionError("clock_advance_limit")
        collected, own = self._start_collect()
        try:
            if ms == 0:
                self._engine.advance(0)
                self._pipeline.advance(0)
            else:
                remaining = ms
                while remaining > 0:
                    tick = self._block_ms if remaining > self._block_ms else remaining
                    self._engine.advance(tick)
                    self._pipeline.advance(tick)
                    remaining -= tick
            return collected
        finally:
            self._finish_collect(own)

    def poll(self) -> List[VoiceSessionEvent]:
        return self.advance(0)

    # ------------------------------------------------------------------ barge-in/capabilities
    def _arm_barge_in(self) -> BargeInBinding:
        active = self.active_playback_handle
        if active is None:
            self._emit_error("no_active_playback", reason="barge_in_arm")
            raise VoiceSessionError("no_active_playback")
        binding = self._barge_in.arm(
            input_generation=self._pipeline.input_generation,
            playback_id=active.playback_id,
        )
        self._barge_in_binding = binding
        return binding

    def arm_barge_in(self) -> BargeInBinding:
        """Explicitly bind current input generation to active playback."""

        self._check_mutable()
        if not self._voice_enabled:
            self._emit_error("voice_disabled", reason="barge_in_arm")
            raise VoiceSessionError("voice_disabled")
        return self._arm_barge_in()

    def disarm_barge_in(self) -> None:
        self._check_mutable()
        if not self._barge_in.closed:
            self._barge_in.disarm()
        self._barge_in_binding = None

    def set_barge_in_enabled(self, enabled: bool) -> None:
        self._check_mutable()
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        self._barge_in_requested = enabled
        if not self._barge_in.closed:
            self._barge_in.set_enabled(enabled and self._voice_enabled)

    def set_echo_enabled(self, enabled: bool) -> None:
        self._check_mutable()
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if enabled == self._echo_enabled:
            if (
                enabled
                and self._echo is not None
                and not self._echo.closed
                and not self._echo.enabled
            ):
                self._echo.set_enabled(True)
            return
        self._clear_reference_state()
        if enabled:
            self._echo_enabled = True
            if self._echo is None:
                self._echo = DuplexEchoSuppressor(enabled=True)
                self._echo_generation = self._current_echo_generation()
            elif not self._echo.closed:
                self._echo.set_enabled(True)
        else:
            self._echo_enabled = False
            if self._echo is not None and not self._echo.closed:
                self._echo.set_enabled(False)

    def _emit_lip_closed(self, reason: str) -> None:
        active = self.active_playback_handle
        playback_id = active.playback_id if active is not None else None
        turn_id = active.turn_id if active is not None else None
        self._emit_event(
            "lip",
            state="reset",
            reason=reason,
            playback_id=playback_id,
            turn_id=turn_id,
            lip_value=self.current_mouth,
            lip_ms=float(self._engine.now_ms),
            binding_generation=int(self._lip_wrapper.binding_generation),
        )

    def set_voice_enabled(self, enabled: bool) -> None:
        self._check_mutable()
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if enabled == self._voice_enabled:
            return
        if not enabled:
            self._pipeline.cancel_all("voice_disabled")
            self._pipeline.poll_asr()
            self._reset_input_state_after_cancel()
            if not self._barge_in.closed:
                self._barge_in.set_enabled(False)
            self._barge_in_binding = None
            if not self._barge_in.closed:
                self._barge_in.disarm()
        self._voice_enabled = enabled
        self._lip_processor.set_voice_enabled(enabled)
        if not enabled:
            self._emit_lip_closed("voice_disabled")
        else:
            if not self._barge_in.closed:
                self._barge_in.set_enabled(self._barge_in_requested)

    def set_lip_capable(self, enabled: bool) -> None:
        self._check_mutable()
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if enabled == self._lip_capable:
            return
        self._lip_capable = enabled
        character = self._character_id or self._scope_id
        self._character_id = character
        self._lip_processor.set_character(character, lip_capable=enabled)
        self._emit_lip_closed("lip_capability_changed")

    def set_character(
        self, character_id: str, *, lip_capable: Optional[bool] = None
    ) -> None:
        self._check_mutable()
        if not isinstance(character_id, str) or not character_id:
            raise ValueError("character_id must be a non-empty string")
        if lip_capable is not None and not isinstance(lip_capable, bool):
            raise TypeError("lip_capable must be a bool or None")
        if lip_capable is not None:
            self._lip_capable = lip_capable
        self._character_id = character_id
        self._lip_processor.set_character(
            character_id, lip_capable=self._lip_capable
        )
        self._emit_lip_closed("character_changed")

    # ------------------------------------------------------------------ controls/lifecycle
    def interrupt_playback(
        self,
        reason: str = "user_interrupt",
        *,
        handle: Optional[PlaybackHandle] = None,
    ) -> bool:
        self._check_mutable()
        if not self._validate_control_handle(handle):
            return False
        if handle is None:
            result = self._engine.interrupt(reason)
        else:
            result = self._engine.interrupt(
                reason,
                playback_id=handle.playback_id,
                turn_id=handle.turn_id,
            )
        self._clear_reference_state()
        return result

    def cancel_playback(
        self,
        reason: str = "user_cancel",
        *,
        handle: Optional[PlaybackHandle] = None,
    ) -> bool:
        self._check_mutable()
        if not self._validate_control_handle(handle):
            return False
        if handle is None:
            result = self._engine.cancel(reason)
        else:
            result = self._engine.cancel(
                reason,
                playback_id=handle.playback_id,
                turn_id=handle.turn_id,
            )
        self._clear_reference_state()
        return result

    def cancel_input(self, reason: str = "user_cancel") -> int:
        self._check_mutable()
        count = self._pipeline.cancel_all(reason)
        self._pipeline.poll_asr()
        self._reset_input_state_after_cancel()
        return count

    def revoke(self, reason: str = "revoked") -> None:
        """Revoke voice/session capabilities, cancel active work, and zero lip."""

        if self._closed or self._closing:
            raise VoiceSessionError("closed")
        if self._in_event_callback:
            raise VoiceSessionError("callback_reentrant")
        if self._revoked:
            return
        self._revoked = True
        self._voice_enabled = False
        if not self._barge_in.closed:
            self._barge_in.set_enabled(False)
            self._barge_in.disarm()
        self._barge_in_binding = None
        self._pipeline.cancel_all(reason)
        self._pipeline.poll_asr()
        self._reset_input_state_after_cancel()
        self._input_framer.discard()
        if self._engine.active_handle is not None:
            self._engine.cancel(reason)
        self._text_handle = None
        self._text_next_seq = 0
        if not self._lip_processor.closed:
            try:
                self._lip_processor.revoke(reason)
            except LipTimelineError:
                pass
        self._echo_enabled = False
        self._clear_reference_state()
        if self._echo is not None and not self._echo.closed:
            try:
                self._echo.set_enabled(False)
            except Exception:
                pass
        self._emit_lip_closed("revoked")

    def close(self) -> None:
        """Idempotently cancel active work and release all owned resources."""

        if self._closed:
            return
        if self._in_event_callback:
            raise VoiceSessionError("callback_reentrant")
        self._closing = True
        close_errors = 0
        try:
            if not self._barge_in.closed:
                self._barge_in.disarm()
                self._barge_in.close()
            self._barge_in_binding = None
            self._clear_reference_state()
            self._input_framer.discard()
            self._echo_enabled = False
            try:
                self._pipeline.close()
            except Exception:
                close_errors += 1
            try:
                self._engine.close()
            except Exception:
                close_errors += 1
            if self._echo is not None and not self._echo.closed:
                try:
                    self._echo.close()
                except Exception:
                    close_errors += 1
            if not self._lip_processor.closed:
                try:
                    self._lip_processor.close()
                except Exception:
                    close_errors += 1
            self._text_handle = None
            self._text_next_seq = 0
        finally:
            self._close_errors = close_errors
            self._closed = True
            self._closing = False

    # ------------------------------------------------------------------ diagnostics
    def diagnostics(self) -> Dict[str, object]:
        engine_diag = self._engine.diagnostics()
        asr_diag = self._pipeline.asr.diagnostics()
        lip_diag = self._lip_processor.diagnostics()
        active = self.active_playback_handle
        binding = self._barge_in.binding
        echo_diag: Optional[Dict[str, object]] = None
        if self._echo is not None:
            try:
                raw = self._echo.diagnostics()
                echo_diag = {
                    key: raw.get(key)
                    for key in (
                        "enabled",
                        "closed",
                        "generation",
                        "frame_index",
                        "frame_clock_ms",
                        "adapted_blocks",
                        "active_blocks",
                        "frozen_blocks",
                        "bypass_frames",
                        "missing_reference_frames",
                        "stale_inputs_rejected",
                        "reset_count",
                        "undo_count",
                        "generation_count",
                    )
                    if key in raw
                }
            except Exception:
                echo_diag = {"error": "diagnostics_unavailable"}
        return {
            "schema": "v09.voice-session.diagnostics.v1",
            "session_id": self._session_id,
            "scope_id": self._scope_id,
            "character_id": self._character_id,
            "closed": self._closed,
            "revoked": self._revoked,
            "voice_enabled": self.voice_enabled,
            "lip_capable": self.lip_capable,
            "close_errors": self._close_errors,
            "now_ms": self.now_ms,
            "input_turn_id": self._input_turn_id,
            "input_generation": self.input_generation,
            "input_finished": self._input_finished,
            "pipeline_closed": self._pipeline.closed,
            "text_turn_open": active is not None,
            "active_playback": (
                {
                    "playback_id": active.playback_id,
                    "turn_id": active.turn_id,
                }
                if active is not None
                else None
            ),
            "events_retained": len(self._events),
            "events_truncated": self._events_truncated,
            "events_unread": len(self._unread),
            "events_unread_truncated": self._unread_truncated,
            "event_callback_errors": self._event_callback_errors,
            "reference_frames_queued": len(self._reference_queue),
            "reference_pending_bytes": len(self._reference_pending),
            "reference_frames_dropped": self._reference_frames_dropped,
            "reference_partial_bytes_dropped": self._reference_partial_bytes_dropped,
            "reference_backlog_limit": self._max_reference_frames,
            "echo_enabled": bool(
                self._echo_enabled and not self._closed and not self._revoked
            ),
            "echo_frames_processed": self._echo_frames_processed,
            "echo_modes": dict(self._echo_modes),
            "echo_error": self._echo_error,
            "echo_generation": self._echo_generation,
            "echo": echo_diag,
            "barge_in": {
                "requested": self._barge_in_requested,
                "enabled": self._barge_in.enabled if not self._barge_in.closed else False,
                "closed": self._barge_in.closed,
                "binding_generation": (
                    binding.binding_generation if binding is not None else None
                ),
                "input_generation": (
                    binding.input_generation if binding is not None else None
                ),
                "playback_id": binding.playback_id if binding is not None else None,
                "triggered": self._barge_in.binding_triggered,
            },
            "lip": {
                "current_openness": self.current_mouth,
                "active": bool(self._lip_allowed() and self._lip_processor.active),
                "closed": self._lip_processor.closed,
                "revoked": self._lip_processor.revoked,
                "binding_generation": int(self._lip_wrapper.binding_generation),
                "scope_generation": self._lip_processor.scope_generation,
                "timeline_points": len(self._lip_processor.timeline_points),
                "character_id": self._lip_processor.character_id,
                "lip_capable": self.lip_capable,
                "voice_enabled": self.voice_enabled,
                "diagnostics": lip_diag,
            },
            "asr": {
                "closed": asr_diag.closed,
                "now_ms": asr_diag.now_ms,
                "next_generation": asr_diag.next_generation,
                "active_generations": list(asr_diag.active_generations),
                "pending_utterances": asr_diag.pending_utterances,
                "results_emitted": asr_diag.results_emitted,
                "terminal_results": asr_diag.terminal_results,
                "results_retained": len(self._pipeline.asr.results),
                "results_truncated": self._pipeline.asr.results_truncated,
                "results_history_limit": self._max_asr_results,
                "dropped_events": asr_diag.dropped_events,
                "callback_errors": asr_diag.callback_errors,
            },
            "playback": {
                "active": engine_diag.active,
                "closed": engine_diag.closed,
                "playback_id": engine_diag.playback_id,
                "turn_id": engine_diag.turn_id,
                "current_seq": engine_diag.current_seq,
                "now_ms": engine_diag.now_ms,
                "current_mouth": engine_diag.current_mouth,
                "engine_buffered_bytes": engine_diag.engine_buffered_bytes,
                "sink_pending_bytes": engine_diag.sink_pending_bytes,
                "unplayed_audio_bytes": engine_diag.unplayed_audio_bytes,
                "dropped_events": engine_diag.dropped_events,
                "discarded_bytes_total": engine_diag.discarded_bytes_total,
                "last_error_code": engine_diag.last_error_code,
                "callback_errors": engine_diag.callback_errors,
                "transport_stop_errors": engine_diag.transport_stop_errors,
                "sealed": engine_diag.sealed,
                "incremental": engine_diag.incremental,
                "segment_count": engine_diag.segment_count,
                "wait_phase": engine_diag.wait_phase,
                "segment_receipts": len(self._engine.segment_receipts),
                "turn_receipts": len(self._engine.turn_receipts),
                "lipsync_cues": len(self._engine.lipsync_timeline),
                "segment_receipts_truncated": self._engine.segment_receipts_truncated,
                "turn_receipts_truncated": self._engine.turn_receipts_truncated,
                "lipsync_cues_truncated": self._engine.lipsync_history_truncated,
            },
            "histories": {
                "events": {
                    "retained": len(self._events),
                    "truncated": self._events_truncated,
                    "limit": self._max_events,
                },
                "lipsync_cues": {
                    "retained": len(self._engine.lipsync_timeline),
                    "truncated": self._engine.lipsync_history_truncated,
                    "limit": self._max_lipsync_history,
                },
                "segment_receipts": {
                    "retained": len(self._engine.segment_receipts),
                    "truncated": self._engine.segment_receipts_truncated,
                    "limit": self._max_segment_receipts,
                },
                "turn_receipts": {
                    "retained": len(self._engine.turn_receipts),
                    "truncated": self._engine.turn_receipts_truncated,
                    "limit": self._max_turn_receipts,
                },
                "asr_results": {
                    "retained": len(self._pipeline.asr.results),
                    "truncated": self._pipeline.asr.results_truncated,
                    "emitted_total": self._pipeline.asr.results_emitted_total,
                    "terminal_total": self._pipeline.asr.terminal_results_total,
                    "limit": self._max_asr_results,
                },
            },
        }
