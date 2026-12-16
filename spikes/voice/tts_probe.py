"""V04 silent TTS probe for the fixed DashScope TTS-Realtime adapter + V02 engine.

Default/invocation without ``--live`` is an offline deterministic simulation:
it never reads environment credentials and never opens a network connection.
Only explicit ``--live`` reads ``DASHSCOPE_API_KEY`` from the environment and
injects it into the existing ``DashScopeRealtimeTransport`` (fixed Beijing
endpoint, model ``qwen3-tts-flash-realtime``, voice ``Momo``, commit mode,
24 kHz mono PCM16LE). There is no real audio device, no recording, no retry,
and no automatic fallback of model/voice/service or TLS verification.

The probe never prints or writes credentials, the fixed test texts, upstream
message text, response/session/event identifiers, or raw protocol packets. It
exports only a silent WAV on verified success and a sanitized JSON report.

Output safety: the explicit output directory is reserved before credentials or
transport/network use via an exclusive lock file (``.tts_probe.lock``). If
``tts_probe.wav`` or ``tts_probe_report.json`` already exists (file, directory,
or symlink, including dangling symlink) or the lock is held, the run refuses
with a nonzero exit and leaves all existing entries untouched. Final files are
published with no-overwrite hard-link semantics and cleanup removes only files
created by the current run. A single independent live run (2026-12-16, macOS
arm64) succeeded; automated tests remain offline/fake-WebSocket only.
"""

from __future__ import annotations

import argparse
import base64
from collections import deque
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import time
from typing import Callable, Deque, Dict, List, Optional, Sequence, Tuple
import wave

from dashscope_realtime import (
    DASHSCOPE_MODEL,
    DASHSCOPE_REALTIME_URL,
    DASHSCOPE_SERVICE,
    DASHSCOPE_VOICE,
    DashScopeRealtimeTransport,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    EngineDiagnostics,
    LipSyncCue,
    PcmFormat,
    PlaybackEngine,
    PlaybackTransport,
    SegmentReceipt,
    SegmentSpec,
    SynthesisRequest,
    TransportEvent,
    TurnReceipt,
)
from ws_client import StdlibWebSocket, WebSocketClosedError

PROBE_WAV_NAME = "tts_probe.wav"
PROBE_REPORT_NAME = "tts_probe_report.json"
PROBE_LOCK_NAME = ".tts_probe.lock"
PROBE_SEGMENT_TEXTS = ("你好，今天阳光很好。", "我们出发吧。")
PROBE_TURN_ID = "v04-tts-probe"
PROBE_SAMPLE_RATE = 24000
PROBE_PCM_FORMAT = PcmFormat(sample_rate=PROBE_SAMPLE_RATE)
FIXED_ENDPOINT = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"
)
FIXED_MODEL = "qwen3-tts-flash-realtime"
FIXED_VOICE = "Momo"

SILENCE_THRESHOLD_LSB = 32  # ~ -60.2 dBFS
CLIP_THRESHOLD_LSB = 32760  # ~ -0.002 dBFS
MIN_SEGMENT_RMS_NORMALIZED = 0.002  # ~ -54 dBFS
MIN_SEGMENT_NON_SILENT_RATIO = 0.02
MAX_CLIPPING_RATIO = 0.5
HIGH_SILENCE_WARNING_RATIO = 0.90
CLIPPING_WARNING_RATIO = 0.01

OFFLINE_SCENARIOS = (
    "normal",
    "timeout",
    "error",
    "silent",
    "empty",
    "odd_pcm",
    "one_segment",
    "missing_credential",
)

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SAFE_FIELD_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_OFFLINE_CREDENTIAL = "offline-synthetic-credential-not-a-secret"
_OFFLINE_SENTINEL_MESSAGE = "OFFLINE_PRIVATE_UPSTREAM_MESSAGE_SENTINEL"
_OFFLINE_SENTINEL_ID = "OFFLINE_IDENTIFIER_SENTINEL"
_OFFLINE_SENTINEL_CODE = "OFFLINE_ERROR_CODE_SENTINEL"

_PROBE_SERVER_EVENT_NAMES = frozenset(
    {
        "session.created",
        "session.updated",
        "session.finished",
        "response.created",
        "response.done",
        "response.audio.delta",
        "response.audio.done",
        "response.content_part.added",
        "response.content_part.done",
        "response.output_item.added",
        "response.output_item.done",
        "input_text_buffer.committed",
        "input_text_buffer.cleared",
        "error",
        "<unexpected>",
    }
)
_PROBE_CLIENT_EVENT_NAMES = frozenset(
    {
        "session.update",
        "input_text_buffer.append",
        "input_text_buffer.commit",
        "session.finish",
    }
)

_SAFE_ERROR_CODES = frozenset(
    {
        "audio_output_error",
        "buffer_limit_exceeded",
        "callback_error",
        "candidate_rejected",
        "chunk_after_end",
        "connection_closed",
        "credential_missing",
        "duplicate_end",
        "duplicate_session_created",
        "duplicate_session_updated",
        "empty_segment",
        "empty_stream",
        "engine_failed",
        "error",
        "first_audio_timeout",
        "format_mismatch",
        "input_idle_timeout",
        "invalid_audio_chunk",
        "invalid_json",
        "invalid_state",
        "invalid_websocket",
        "model_mismatch",
        "mode_mismatch",
        "no_active_segment",
        "odd_pcm_byte_count",
        "output_busy",
        "output_conflict",
        "output_path_invalid",
        "output_write_failed",
        "probe_exception",
        "protocol_error",
        "response_cancelled",
        "response_failed",
        "response_incomplete",
        "response_not_completed",
        "sample_rate_mismatch",
        "server_error",
        "stall_timeout",
        "transport_append_failed",
        "transport_end_input_failed",
        "transport_error",
        "transport_poll_failed",
        "transport_start_failed",
        "unexpected_server_event",
        "upstream_or_unknown",
        "validation_failed",
        "voice_mismatch",
        "wall_timeout",
        "websocket_receive_failed",
        "websocket_send_failed",
        "config_mismatch",
    }
)


class ProbeTimeoutError(RuntimeError):
    pass


class ProbeConfigError(RuntimeError):
    pass


class OutputPathError(RuntimeError):
    """Safe output-path refusal; code is a fixed non-sensitive token."""

    def __init__(self, code: str) -> None:
        cleaned = code if code in ("output_conflict", "output_busy", "output_path_invalid", "output_write_failed") else "output_path_invalid"
        self.code = cleaned
        super().__init__(cleaned)


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _safe_label(value: object, allowed: Optional[frozenset[str]] = None) -> Optional[str]:
    if not isinstance(value, str):
        return None
    if allowed is not None:
        return value if value in allowed else "other"
    return value if _SAFE_TOKEN_RE.fullmatch(value) else "other"


def _error_code_category(code: object) -> Optional[str]:
    if not isinstance(code, str) or not code:
        return None
    return code if code in _SAFE_ERROR_CODES else "upstream_or_unknown"


def _exception_type_name(exc: BaseException) -> str:
    name = type(exc).__name__
    return name if _SAFE_TOKEN_RE.fullmatch(name) else "Exception"


def _relative_ms(start_wall: float, wall: float) -> float:
    return (wall - start_wall) * 1000.0


def _round_ms(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 3)


def _interval_summary(values: Sequence[float]) -> Dict[str, object]:
    if len(values) < 2:
        return {"count": 0, "min_ms": None, "mean_ms": None, "max_ms": None}
    diffs = [values[i] - values[i - 1] for i in range(1, len(values))]
    return {
        "count": len(diffs),
        "min_ms": round(min(diffs), 3),
        "mean_ms": round(sum(diffs) / len(diffs), 3),
        "max_ms": round(max(diffs), 3),
    }


class ProbeRecorder:
    """Collects sanitized wall-clock/network/protocol observations."""

    def __init__(self, clock: Callable[[], float], start_wall: float) -> None:
        self.clock = clock
        self.start_wall = start_wall
        self.connection_establishment_ms: Optional[float] = None
        self.connection_attempted = False
        self.connection_failed = False
        self.transport_close_called = False
        self.transport_stop_codes: List[str] = []
        self.transport_event_counts = {"audio": 0, "end": 0, "error": 0, "other": 0}
        self.received_pcm: Dict[int, bytearray] = {}
        self.audio_event_count_by_seq: Dict[int, int] = {}
        self.valid_pcm_wall_times_by_seq: Dict[int, List[float]] = {}
        self.first_audio_event_wall_ms: Optional[float] = None
        self.first_valid_pcm_wall_ms: Optional[float] = None
        self.end_counts_by_seq: Dict[int, int] = {}
        self.transport_error_seen = False
        self.handshake = {
            "websocket_connected": False,
            "session_created": False,
            "session_updated": False,
            "finish_sent": False,
            "session_finished": False,
            "websocket_closed": False,
        }
        self.handshake_times_ms: Dict[str, float] = {}
        self.server_event_order: List[str] = []
        self.server_event_counts: Dict[str, int] = {}
        self.server_event_facts_first_seen: Dict[str, Dict[str, object]] = {}
        self.client_event_order: List[str] = []
        self.client_event_counts: Dict[str, int] = {}
        self.protocol_abort_code: Optional[str] = None

    def now_rel_ms(self) -> float:
        return _relative_ms(self.start_wall, self.clock())

    def observe_protocol(self, event: object) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("kind")
        if kind == "handshake":
            state = event.get("state")
            if isinstance(state, str) and state in self.handshake:
                if not self.handshake[state]:
                    self.handshake[state] = True
                    self.handshake_times_ms[state] = self.now_rel_ms()
            return
        if kind == "server_event":
            name = event.get("name")
            if not isinstance(name, str) or name not in _PROBE_SERVER_EVENT_NAMES:
                name = "<unexpected>"
            self.server_event_order.append(name)
            self.server_event_counts[name] = self.server_event_counts.get(name, 0) + 1
            facts = event.get("facts")
            if name not in self.server_event_facts_first_seen and isinstance(facts, dict):
                fields_in = facts.get("fields")
                enums_in = facts.get("enums")
                safe_fields: Dict[str, bool] = {}
                safe_enums: Dict[str, object] = {}
                if isinstance(fields_in, dict):
                    for key, value in fields_in.items():
                        if isinstance(key, str) and _SAFE_FIELD_RE.fullmatch(key):
                            safe_fields[key] = bool(value)
                if isinstance(enums_in, dict):
                    for key, value in enums_in.items():
                        if not isinstance(key, str) or not _SAFE_FIELD_RE.fullmatch(key):
                            continue
                        if isinstance(value, bool):
                            safe_enums[key] = value
                        elif isinstance(value, str) and _SAFE_FIELD_RE.fullmatch(value):
                            safe_enums[key] = value
                        else:
                            safe_enums[key] = "other"
                self.server_event_facts_first_seen[name] = {
                    "fields": safe_fields,
                    "enums": safe_enums,
                }
            return
        if kind == "client_event":
            name = event.get("name")
            if not isinstance(name, str) or name not in _PROBE_CLIENT_EVENT_NAMES:
                name = "other"
            self.client_event_order.append(name)
            self.client_event_counts[name] = self.client_event_counts.get(name, 0) + 1
            return
        if kind == "abort":
            code = event.get("code")
            if self.protocol_abort_code is None:
                self.protocol_abort_code = (
                    code
                    if isinstance(code, str) and _SAFE_ERROR_CODES.__contains__(code)
                    else "other"
                )

    def observe_transport_event(self, event: TransportEvent) -> None:
        if not isinstance(event, TransportEvent):
            self.transport_event_counts["other"] += 1
            return
        etype = event.type if event.type in ("audio", "end", "error") else "other"
        self.transport_event_counts[etype] += 1
        now_ms = self.now_rel_ms()
        if etype == "audio":
            seq = event.seq if _is_strict_int(event.seq) else None
            pcm = bytes(event.pcm) if isinstance(event.pcm, (bytes, bytearray, memoryview)) else b""
            if self.first_audio_event_wall_ms is None:
                self.first_audio_event_wall_ms = now_ms
            valid = len(pcm) > 0 and len(pcm) % 2 == 0
            if valid and self.first_valid_pcm_wall_ms is None:
                self.first_valid_pcm_wall_ms = now_ms
            if seq is not None:
                self.audio_event_count_by_seq[seq] = (
                    self.audio_event_count_by_seq.get(seq, 0) + 1
                )
                if pcm:
                    self.received_pcm.setdefault(seq, bytearray()).extend(pcm)
                if valid:
                    self.valid_pcm_wall_times_by_seq.setdefault(seq, []).append(now_ms)
            return
        if etype == "end":
            seq = event.seq if _is_strict_int(event.seq) else None
            if seq is not None:
                self.end_counts_by_seq[seq] = self.end_counts_by_seq.get(seq, 0) + 1
            return
        if etype == "error":
            self.transport_error_seen = True

    def record_connection(self, elapsed_ms: float, *, failed: bool) -> None:
        self.connection_attempted = True
        self.connection_establishment_ms = elapsed_ms
        self.connection_failed = failed

    def record_stop_code(self, reason: str) -> None:
        self.transport_stop_codes.append(_safe_label(reason) or "other")

    def record_close(self) -> None:
        self.transport_close_called = True


class RecordingSilentSink(DeterministicSilentSink):
    """Silent deterministic sink that records actually consumed PCM blocks."""

    def __init__(self, pcm_format: PcmFormat) -> None:
        super().__init__(pcm_format)
        self.consumed_seqs: List[int] = []
        self.consumed_pcm: Dict[int, bytearray] = {}
        self.consumed_blocks = 0
        self.advance_calls = 0

    def advance(self, ms: int):
        self.advance_calls += 1
        blocks = super().advance(ms)
        for block in blocks:
            self.consumed_blocks += 1
            self.consumed_seqs.append(block.seq)
            self.consumed_pcm.setdefault(block.seq, bytearray()).extend(block.pcm)
        return blocks


class ObservingTransport(PlaybackTransport):
    """Thin delegation wrapper; not a second synthesis implementation."""

    def __init__(self, inner: PlaybackTransport, recorder: ProbeRecorder) -> None:
        self.inner = inner
        self._recorder = recorder

    @property
    def supports_incremental(self) -> bool:
        return bool(getattr(self.inner, "supports_incremental", False))

    def start(
        self,
        request: SynthesisRequest,
        emit: Callable[[TransportEvent], None],
        *,
        credential: Optional[str] = None,
    ) -> None:
        def wrapped_emit(event: TransportEvent) -> None:
            self._recorder.observe_transport_event(event)
            emit(event)

        start_wall = self._recorder.clock()
        self._recorder.connection_attempted = True
        try:
            self.inner.start(request, wrapped_emit, credential=credential)
        except Exception:
            elapsed = (self._recorder.clock() - start_wall) * 1000.0
            self._recorder.record_connection(elapsed, failed=True)
            raise
        elapsed = (self._recorder.clock() - start_wall) * 1000.0
        self._recorder.record_connection(elapsed, failed=False)

    def append_segment(self, playback_id: int, segment: SegmentSpec) -> None:
        self.inner.append_segment(playback_id, segment)

    def end_input(self, playback_id: int) -> None:
        self.inner.end_input(playback_id)

    def poll(self) -> None:
        self.inner.poll()

    def stop(self, playback_id: int, reason: str) -> None:
        self._recorder.record_stop_code(reason)
        self.inner.stop(playback_id, reason)

    def close(self) -> None:
        self._recorder.record_close()
        self.inner.close()

    def __getattr__(self, name: str):
        return getattr(self.inner, name)


def _validate_fixed_config(transport: object) -> None:
    if not isinstance(transport, DashScopeRealtimeTransport):
        raise ProbeConfigError("transport must be DashScopeRealtimeTransport")
    if (
        DASHSCOPE_SERVICE != "dashscope-cn-beijing"
        or DASHSCOPE_MODEL != FIXED_MODEL
        or DASHSCOPE_VOICE != FIXED_VOICE
        or DASHSCOPE_REALTIME_URL != FIXED_ENDPOINT
    ):
        raise ProbeConfigError("DashScope fixed constants changed")
    if (
        transport.model != FIXED_MODEL
        or transport.voice != FIXED_VOICE
        or transport.endpoint != FIXED_ENDPOINT
        or transport.enabled is not True
    ):
        raise ProbeConfigError("transport configuration is not the fixed enabled config")
    if (
        PROBE_SEGMENT_TEXTS != ("你好，今天阳光很好。", "我们出发吧。")
        or PROBE_PCM_FORMAT.sample_rate != 24000
        or PROBE_PCM_FORMAT.channels != 1
        or PROBE_PCM_FORMAT.sample_width != 2
    ):
        raise ProbeConfigError("probe text/format constants changed")
    if PROBE_PCM_FORMAT.frame_size != 2:
        raise ProbeConfigError("probe PCM format must be PCM16LE mono")


class _OfflineWebSocket:
    """Deterministic offline server double for the existing DashScope adapter."""

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self.incoming: Deque[str] = deque()
        self.closed = False
        self.peer_closed = False
        self.close_calls: List[Tuple[int, str]] = []
        self.sent_types: List[str] = []
        self.append_texts: List[str] = []
        self._commit_index = 0
        self._event_counter = 0
        self.push(
            {
                "event_id": f"{_OFFLINE_SENTINEL_ID}_evt_created",
                "type": "session.created",
                "session": {
                    "id": _OFFLINE_SENTINEL_ID,
                    "object": "realtime.session",
                    "mode": "server_commit",
                    "model": FIXED_MODEL,
                    "voice": "Cherry",
                    "response_format": "pcm",
                    "sample_rate": PROBE_SAMPLE_RATE,
                },
            }
        )

    def push(self, item: object) -> None:
        if isinstance(item, str):
            self.incoming.append(item)
        else:
            self.incoming.append(json.dumps(item, ensure_ascii=False, separators=(",", ":")))

    def _next_event_id(self) -> str:
        self._event_counter += 1
        return f"{_OFFLINE_SENTINEL_ID}_evt_{self._event_counter}"

    def _session_updated(self) -> dict:
        return {
            "event_id": self._next_event_id(),
            "type": "session.updated",
            "session": {
                "id": _OFFLINE_SENTINEL_ID,
                "object": "realtime.session",
                "mode": "commit",
                "model": FIXED_MODEL,
                "voice": FIXED_VOICE,
                "response_format": "pcm",
                "sample_rate": PROBE_SAMPLE_RATE,
            },
        }

    def _response_created(self, response_id: str) -> dict:
        return {
            "event_id": self._next_event_id(),
            "type": "response.created",
            "response": {
                "id": response_id,
                "object": "realtime.response",
                "status": "in_progress",
                "voice": FIXED_VOICE,
                "output": [],
            },
        }

    def _push_audio(self, response_id: str, pcm: bytes) -> None:
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "response.audio.delta",
                "response_id": response_id,
                "delta": base64.b64encode(pcm).decode("ascii"),
            }
        )

    def _push_response_complete(self, response_id: str) -> None:
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "response.audio.done",
                "response_id": response_id,
            }
        )
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "response.done",
                "response": {
                    "id": response_id,
                    "object": "realtime.response",
                    "status": "completed",
                    "voice": FIXED_VOICE,
                    "output": [],
                    "usage": {"characters": 1},
                },
            }
        )

    def _queue_response(self, index: int) -> None:
        response_id = f"{_OFFLINE_SENTINEL_ID}_resp_{index + 1}"
        scenario = self.scenario
        if scenario == "timeout":
            if index == 0:
                self.push(self._response_created(response_id))
            return
        if scenario == "one_segment":
            if index == 0:
                self._queue_audio_response(response_id, 0)
            else:
                self.peer_closed = True
            return
        if scenario == "empty" and index == 0:
            self.push(self._response_created(response_id))
            self._push_response_complete(response_id)
            return
        if scenario == "odd_pcm" and index == 0:
            self.push(self._response_created(response_id))
            self._push_audio(response_id, b"\x01\x02\x03")
            self._push_response_complete(response_id)
            return
        if scenario == "error" and index == 0:
            self.push(self._response_created(response_id))
            self._push_audio(
                response_id,
                tone_pcm(40, freq_hz=440, amplitude=0.35, sample_rate=PROBE_SAMPLE_RATE),
            )
            self.push(
                {
                    "event_id": f"{_OFFLINE_SENTINEL_ID}_evt_error",
                    "type": "error",
                    "response_id": response_id,
                    "error": {
                        "code": _OFFLINE_SENTINEL_CODE,
                        "message": _OFFLINE_SENTINEL_MESSAGE,
                    },
                }
            )
            return
        if index < 2:
            self._queue_audio_response(response_id, index)

    def _queue_audio_response(self, response_id: str, index: int) -> None:
        duration_ms = (120, 100)[index]
        if self.scenario == "silent":
            audio = silence_pcm(duration_ms, sample_rate=PROBE_SAMPLE_RATE)
        else:
            audio = tone_pcm(
                duration_ms,
                freq_hz=(440.0, 554.37)[index],
                amplitude=0.35,
                sample_rate=PROBE_SAMPLE_RATE,
            )
        self.push(self._response_created(response_id))
        midpoint = (len(audio) // 4) * 2  # even byte boundary
        midpoint = min(max(midpoint, 2), len(audio))
        chunks = [audio[:midpoint], audio[midpoint:]]
        for chunk in chunks:
            if chunk:
                self._push_audio(response_id, chunk)
        self._push_response_complete(response_id)

    def send_text(self, text: str) -> None:
        if self.closed:
            raise RuntimeError("offline websocket closed")
        try:
            payload = json.loads(text)
        except Exception:
            raise RuntimeError("invalid client payload") from None
        if not isinstance(payload, dict):
            raise RuntimeError("invalid client payload")
        etype = payload.get("type")
        if isinstance(etype, str):
            self.sent_types.append(etype)
        if etype == "session.update":
            self.push(self._session_updated())
        elif etype == "input_text_buffer.append":
            text_value = payload.get("text")
            if isinstance(text_value, str):
                self.append_texts.append(text_value)
        elif etype == "input_text_buffer.commit":
            index = self._commit_index
            self._commit_index += 1
            self._queue_response(index)
        elif etype == "session.finish":
            if self.scenario in ("normal", "silent"):
                self.push(
                    {
                        "event_id": self._next_event_id(),
                        "type": "session.finished",
                    }
                )

    def recv_text(self, timeout: float = 0.0) -> Optional[str]:
        if self.incoming:
            return self.incoming.popleft()
        if self.peer_closed:
            raise WebSocketClosedError("offline peer closed")
        return None

    def close(self, code: int = 1000, reason: str = "") -> None:
        self.close_calls.append((code, reason))
        self.closed = True


class _OfflineFactory:
    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self.calls = 0
        self.websocket: Optional[_OfflineWebSocket] = None

    def __call__(self, url: str, headers: Dict[str, str]) -> object:
        self.calls += 1
        if self.calls > 1:
            raise AssertionError("offline factory must be called once")
        self.websocket = _OfflineWebSocket(self.scenario)
        return self.websocket


def _pcm_metrics(pcm: bytes, sample_rate: int = PROBE_SAMPLE_RATE) -> Dict[str, object]:
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        pcm = b""
    data = bytes(pcm)
    frames = len(data) // 2
    if frames == 0:
        return {
            "frames": 0,
            "bytes": len(data),
            "duration_ms": 0.0,
            "rms_lsb": 0.0,
            "rms_normalized": 0.0,
            "peak_lsb": 0,
            "peak_normalized": 0.0,
            "silence_ratio": 1.0,
            "non_silent_ratio": 0.0,
            "clipping_ratio": 0.0,
            "has_sound": False,
        }
    usable = data[: frames * 2]
    sum_sq = 0
    peak = 0
    silent = 0
    clipped = 0
    for (sample,) in struct.iter_unpack("<h", usable):
        magnitude = abs(sample)
        sum_sq += sample * sample
        if magnitude > peak:
            peak = magnitude
        if magnitude <= SILENCE_THRESHOLD_LSB:
            silent += 1
        if magnitude >= CLIP_THRESHOLD_LSB:
            clipped += 1
    rms_lsb = math.sqrt(sum_sq / frames)
    rms_norm = rms_lsb / 32768.0
    peak_norm = peak / 32768.0
    silence_ratio = silent / frames
    non_silent_ratio = 1.0 - silence_ratio
    clipping_ratio = clipped / frames
    has_sound = (
        rms_norm >= MIN_SEGMENT_RMS_NORMALIZED
        and non_silent_ratio >= MIN_SEGMENT_NON_SILENT_RATIO
        and peak > 0
    )
    return {
        "frames": frames,
        "bytes": len(data),
        "duration_ms": round(frames * 1000.0 / sample_rate, 3),
        "rms_lsb": round(rms_lsb, 3),
        "rms_normalized": round(rms_norm, 6),
        "peak_lsb": peak,
        "peak_normalized": round(peak_norm, 6),
        "silence_ratio": round(silence_ratio, 6),
        "non_silent_ratio": round(non_silent_ratio, 6),
        "clipping_ratio": round(clipping_ratio, 6),
        "has_sound": has_sound,
    }


def _combine_pcm(chunks: Sequence[bytes]) -> bytes:
    return b"".join(bytes(chunk) for chunk in chunks)


def _quality_for_segments(consumed_pcm: Dict[int, bytes]) -> Dict[int, Dict[str, object]]:
    return {seq: _pcm_metrics(consumed_pcm.get(seq, b"")) for seq in (0, 1)}


def _receipt_brief_segment(receipt: SegmentReceipt) -> Dict[str, object]:
    return {
        "segment": receipt.seq,
        "state": receipt.state,
        "terminal": receipt.terminal,
        "received_bytes": receipt.received_bytes,
        "received_frames": receipt.received_frames,
        "received_complete": receipt.received_complete,
        "consumed_bytes": receipt.consumed_bytes,
        "consumed_frames": receipt.consumed_frames,
        "position_ms": round(receipt.position_ms, 3),
        "received_ms": round(receipt.received_ms, 3),
        "playback_complete": receipt.playback_complete,
        "reason": _safe_label(receipt.reason) if receipt.reason is not None else None,
    }


def _receipt_brief_turn(receipt: TurnReceipt) -> Dict[str, object]:
    return {
        "state": receipt.state,
        "terminal": receipt.terminal,
        "segment_states": list(receipt.segment_states),
        "received_bytes": receipt.received_bytes,
        "consumed_bytes": receipt.consumed_bytes,
        "consumed_frames": receipt.consumed_frames,
        "position_ms": round(receipt.position_ms, 3),
        "reason": _safe_label(receipt.reason) if receipt.reason is not None else None,
        "error_code": _error_code_category(receipt.error_code),
        "error_message_present": bool(receipt.error_message),
    }


def validate_probe_evidence(
    *,
    turn_receipts: Sequence[TurnReceipt],
    segment_receipts: Sequence[SegmentReceipt],
    received_pcm: Dict[int, bytes],
    consumed_pcm: Dict[int, bytes],
    consumed_seq_blocks: Sequence[int],
    lipsync_timeline: Sequence[LipSyncCue],
    current_mouth: float,
    diagnostics: EngineDiagnostics,
    quality: Dict[int, Dict[str, object]],
    flow: Dict[str, object],
    protocol: Dict[str, object],
    cleanup: Dict[str, object],
) -> Tuple[List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []

    # Quality and audio bytes per required segment.
    for seq in (0, 1):
        q = quality.get(seq)
        if not isinstance(q, dict):
            errors.append(f"segment_{seq}_metrics_missing")
            continue
        if int(q.get("bytes", 0)) <= 0 or int(q.get("frames", 0)) <= 0:
            errors.append(f"segment_{seq}_empty")
        elif not q.get("has_sound"):
            if int(q.get("peak_lsb", 0)) == 0:
                errors.append(f"segment_{seq}_silent")
            else:
                errors.append(f"segment_{seq}_not_audible_enough")
        if float(q.get("clipping_ratio", 0.0)) > MAX_CLIPPING_RATIO:
            errors.append(f"segment_{seq}_excessive_clipping")
        if float(q.get("clipping_ratio", 0.0)) > CLIPPING_WARNING_RATIO:
            warnings.append(f"segment_{seq}_clipping_observed")
        if float(q.get("silence_ratio", 1.0)) > HIGH_SILENCE_WARNING_RATIO and q.get("has_sound"):
            warnings.append(f"segment_{seq}_high_silence_ratio")
        recv = bytes(received_pcm.get(seq, b""))
        cons = bytes(consumed_pcm.get(seq, b""))
        if not recv:
            errors.append(f"segment_{seq}_missing_received_audio")
        if len(recv) % 2 != 0 or len(cons) % 2 != 0:
            errors.append(f"segment_{seq}_odd_pcm_byte_count")
        if not cons:
            errors.append(f"segment_{seq}_missing_consumed_audio")
        if recv != cons:
            errors.append(f"segment_{seq}_received_consumed_mismatch")
        if q.get("bytes") != len(cons):
            errors.append(f"segment_{seq}_metrics_bytes_mismatch")

    # Sequential consumption order (0 before 1, no extra/missing/reordering).
    unique_order: List[int] = []
    for seq in consumed_seq_blocks:
        if seq not in unique_order:
            unique_order.append(seq)
    if not consumed_seq_blocks or any(seq not in (0, 1) for seq in consumed_seq_blocks):
        errors.append("invalid_consumed_segment_sequence")
    elif consumed_seq_blocks != sorted(consumed_seq_blocks) or unique_order != [0, 1]:
        errors.append("consumed_segment_order_mismatch")

    # Unique completed segment/turn receipts.
    terminal_counts: Dict[int, int] = {}
    terminal_by_seq: Dict[int, SegmentReceipt] = {}
    for receipt in segment_receipts:
        if receipt.terminal:
            terminal_counts[receipt.seq] = terminal_counts.get(receipt.seq, 0) + 1
            terminal_by_seq.setdefault(receipt.seq, receipt)
    for seq in (0, 1):
        count = terminal_counts.get(seq, 0)
        if count == 0:
            errors.append(f"segment_{seq}_terminal_receipt_missing")
        elif count > 1:
            errors.append(f"segment_{seq}_terminal_receipt_not_unique")
        receipt = terminal_by_seq.get(seq)
        if receipt is not None:
            if receipt.state != "completed" or not receipt.playback_complete or not receipt.received_complete:
                errors.append(f"segment_{seq}_receipt_not_completed")
            if receipt.received_bytes <= 0 or receipt.consumed_bytes != receipt.received_bytes:
                errors.append(f"segment_{seq}_receipt_byte_mismatch")
            if receipt.received_bytes != len(bytes(received_pcm.get(seq, b""))):
                errors.append(f"segment_{seq}_receipt_received_bytes_mismatch")
            if receipt.consumed_bytes != len(bytes(consumed_pcm.get(seq, b""))):
                errors.append(f"segment_{seq}_receipt_consumed_bytes_mismatch")
    for seq in terminal_counts:
        if seq not in (0, 1):
            errors.append("unexpected_terminal_segment")

    if len(turn_receipts) != 1:
        errors.append("turn_terminal_receipt_not_unique")
    else:
        turn = turn_receipts[0]
        if not turn.terminal or turn.state != "completed":
            errors.append("turn_receipt_not_completed")
        if tuple(turn.segment_states) != ("completed", "completed"):
            errors.append("turn_segment_states_not_both_completed")
        expected_recv = len(bytes(received_pcm.get(0, b""))) + len(bytes(received_pcm.get(1, b"")))
        expected_cons = len(bytes(consumed_pcm.get(0, b""))) + len(bytes(consumed_pcm.get(1, b"")))
        if turn.received_bytes != expected_recv or turn.received_bytes <= 0:
            errors.append("turn_receipt_received_bytes_mismatch")
        if turn.consumed_bytes != expected_cons or turn.consumed_bytes != turn.received_bytes:
            errors.append("turn_receipt_consumed_bytes_mismatch")
        if turn.error_code is not None:
            errors.append("turn_receipt_has_error_code")

    # Engine clean state.
    if diagnostics.active or not diagnostics.closed:
        errors.append("engine_not_closed_cleanly")
    if diagnostics.last_error_code is not None:
        errors.append("engine_has_error_code")
    if diagnostics.callback_errors != 0:
        errors.append("engine_callback_errors")
    if diagnostics.transport_stop_errors != 0:
        errors.append("engine_transport_stop_errors")
    if diagnostics.discarded_bytes_total != 0:
        errors.append("engine_discarded_audio_bytes")
    if diagnostics.dropped_events != 0:
        warnings.append("engine_dropped_events")

    # Lipsync timeline: audio for both segments and final reset to zero.
    audio_cue_seqs = set()
    for cue in lipsync_timeline:
        if cue.kind == "audio" and cue.seq in (0, 1):
            audio_cue_seqs.add(cue.seq)
    if not lipsync_timeline:
        errors.append("lipsync_timeline_missing")
    if not any(cue.kind == "audio" for cue in lipsync_timeline):
        errors.append("lipsync_audio_cues_missing")
    if audio_cue_seqs != {0, 1}:
        errors.append("lipsync_missing_segment_audio")
    if not lipsync_timeline or lipsync_timeline[-1].kind != "reset":
        errors.append("lipsync_reset_cue_missing_at_end")
    else:
        last = lipsync_timeline[-1]
        if last.openness != 0.0 or last.rms != 0.0:
            errors.append("lipsync_reset_not_zeroed")
        if last.reason != "completed":
            errors.append("lipsync_reset_reason_not_completed")
    if current_mouth != 0.0:
        errors.append("current_mouth_not_zero")

    # Flow guarantees.
    if not flow.get("handshake_session_updated_observed"):
        errors.append("handshake_session_updated_not_observed")
    if not flow.get("first_segment_append_after_session_updated"):
        errors.append("first_segment_not_appended_after_session_updated")
    if flow.get("second_segment_append_calls") != 1:
        errors.append("second_segment_not_appended_exactly_once")
    if not flow.get("first_valid_pcm_observed_before_second_append"):
        errors.append("second_segment_appended_before_first_valid_pcm")
    if flow.get("explicit_end_input_calls") != 1 or not flow.get("end_input_returned"):
        errors.append("explicit_end_input_not_called_once")

    # Protocol / cleanup checks.
    handshake = protocol.get("handshake")
    if not isinstance(handshake, dict):
        errors.append("protocol_handshake_missing")
    else:
        for state in ("websocket_connected", "session_created", "session_updated"):
            if not handshake.get(state):
                errors.append(f"handshake_{state}_missing")
    client_counts = protocol.get("client_event_counts")
    if not isinstance(client_counts, dict):
        errors.append("protocol_client_events_missing")
    else:
        if client_counts.get("input_text_buffer.append") != 2:
            errors.append("protocol_append_count_not_two")
        if client_counts.get("input_text_buffer.commit") != 2:
            errors.append("protocol_commit_count_not_two")
        if client_counts.get("session.finish") != 1:
            errors.append("protocol_finish_count_not_one")
    server_counts = protocol.get("server_event_counts")
    if not isinstance(server_counts, dict):
        errors.append("protocol_server_events_missing")
    else:
        if server_counts.get("session.created") != 1:
            errors.append("protocol_session_created_count_not_one")
        if server_counts.get("session.updated") != 1:
            errors.append("protocol_session_updated_count_not_one")
        if server_counts.get("response.done") != 2:
            errors.append("protocol_response_done_count_not_two")
    if protocol.get("abort_code") is not None:
        errors.append("protocol_abort_observed")
    if "error" in protocol.get("server_event_order", []):
        errors.append("protocol_error_event_observed")
    for key in ("engine_closed", "transport_close_called", "websocket_closed"):
        if not cleanup.get(key):
            errors.append(f"cleanup_{key}_false")
    return errors, warnings


def _lipsync_brief(cue: LipSyncCue) -> Dict[str, object]:
    return {
        "seq": cue.seq if _is_strict_int(cue.seq) else None,
        "kind": cue.kind if cue.kind in ("audio", "underrun", "reset") else "other",
        "start_ms": cue.start_ms,
        "end_ms": cue.end_ms,
        "openness": round(cue.openness, 6),
        "rms": round(cue.rms, 6),
        "reason": _safe_label(cue.reason) if cue.reason is not None else None,
    }


def _stat_identity(stat_result: os.stat_result) -> Tuple[int, int]:
    return (int(stat_result.st_dev), int(stat_result.st_ino))


def _unlink_if_same_identity(path: Path, identity: Optional[Tuple[int, int]]) -> bool:
    if identity is None:
        return False
    try:
        current = os.lstat(path)
    except OSError:
        return False
    if _stat_identity(current) != identity:
        return False
    try:
        os.unlink(path)
        return True
    except OSError:
        return False


class OutputReservation:
    """Directory lock plus ownership-safe cleanup tracking for one probe run."""

    def __init__(
        self,
        output_dir: Path,
        lock_path: Path,
        lock_identity: Tuple[int, int],
    ) -> None:
        self.output_dir = output_dir
        self.lock_path = lock_path
        self.lock_identity = lock_identity
        self.created_files: List[Tuple[Path, Tuple[int, int]]] = []
        self._released = False

    @property
    def released(self) -> bool:
        return self._released

    def track_created(self, path: Path, identity: Tuple[int, int]) -> None:
        self.created_files.append((path, identity))

    def cleanup_created_files(self) -> None:
        for path, identity in reversed(self.created_files):
            _unlink_if_same_identity(path, identity)
        self.created_files.clear()

    def release(self) -> None:
        if self._released:
            return
        self._released = True
        _unlink_if_same_identity(self.lock_path, self.lock_identity)


def _prepare_output_dir(output_dir: Path) -> OutputReservation:
    """Reserve an explicit output directory before any credential/network use.

    Never deletes or replaces existing history. Refuses existing probe outputs
    (regular files, directories, or symlinks including dangling symlinks) and
    refuses a concurrent/stale probe lock. Acquires the lock with O_EXCL so two
    runs in the same directory cannot both enter the probe concurrently.
    """

    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        if not output_dir.is_dir():
            raise OutputPathError("output_path_invalid")
    except OutputPathError:
        raise
    except OSError:
        raise OutputPathError("output_path_invalid") from None

    lock_path = output_dir / PROBE_LOCK_NAME
    try:
        fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise OutputPathError("output_busy") from None
    except OSError:
        raise OutputPathError("output_path_invalid") from None

    lock_identity: Optional[Tuple[int, int]] = None
    try:
        try:
            lock_identity = _stat_identity(os.fstat(fd))
        finally:
            os.close(fd)
        for name in (PROBE_WAV_NAME, PROBE_REPORT_NAME):
            target = output_dir / name
            try:
                os.lstat(target)
            except FileNotFoundError:
                continue
            except OSError:
                raise OutputPathError("output_path_invalid") from None
            raise OutputPathError("output_conflict")
        return OutputReservation(output_dir, lock_path, lock_identity)
    except Exception as exc:
        if lock_identity is not None:
            _unlink_if_same_identity(lock_path, lock_identity)
        if isinstance(exc, OutputPathError):
            raise
        raise OutputPathError("output_path_invalid") from None


def _publish_temp_exclusive(
    temp_path: Path,
    final_path: Path,
    temp_identity: Tuple[int, int],
) -> Tuple[int, int]:
    """Atomically publish a temp file only if final_path does not exist.

    Uses hard-link no-replace semantics (POSIX): an existing file or symlink at
    final_path causes EEXIST, so historical evidence is never overwritten. The
    caller removes the temp link; the returned identity belongs to the created
    final inode for ownership-checked cleanup.
    """

    try:
        os.link(str(temp_path), str(final_path))
    except FileExistsError:
        raise OutputPathError("output_conflict") from None
    except OSError:
        raise OutputPathError("output_write_failed") from None
    return temp_identity


def _atomic_write_bytes(final_path: Path, data: bytes) -> Tuple[int, int]:
    fd, temp_name = tempfile.mkstemp(prefix=".tts_probe_", suffix=".tmp", dir=str(final_path.parent))
    temp_path = Path(temp_name)
    temp_identity: Optional[Tuple[int, int]] = None
    fd_open = True
    try:
        temp_identity = _stat_identity(os.fstat(fd))
        with os.fdopen(fd, "wb") as handle:
            fd_open = False
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        return _publish_temp_exclusive(temp_path, final_path, temp_identity)
    finally:
        if fd_open:
            try:
                os.close(fd)
            except OSError:
                pass
        _unlink_if_same_identity(temp_path, temp_identity)


def _atomic_write_json(final_path: Path, payload: Dict[str, object]) -> Tuple[int, int]:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    return _atomic_write_bytes(final_path, text.encode("utf-8"))


def _atomic_write_wav(final_path: Path, pcm: bytes) -> Tuple[int, int]:
    fd, temp_name = tempfile.mkstemp(prefix=".tts_probe_", suffix=".wav.tmp", dir=str(final_path.parent))
    temp_path = Path(temp_name)
    temp_identity: Optional[Tuple[int, int]] = None
    try:
        temp_identity = _stat_identity(os.fstat(fd))
        os.close(fd)
        fd = -1
        with wave.open(temp_name, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(PROBE_SAMPLE_RATE)
            wav_file.writeframes(pcm)
        return _publish_temp_exclusive(temp_path, final_path, temp_identity)
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        _unlink_if_same_identity(temp_path, temp_identity)


def _build_protocol_report(recorder: ProbeRecorder) -> Dict[str, object]:
    return {
        "handshake": dict(recorder.handshake),
        "handshake_times_ms": {
            state: _round_ms(value) for state, value in recorder.handshake_times_ms.items()
        },
        "server_event_order": list(recorder.server_event_order),
        "server_event_counts": dict(recorder.server_event_counts),
        "server_event_facts_first_seen": recorder.server_event_facts_first_seen,
        "client_event_order": list(recorder.client_event_order),
        "client_event_counts": dict(recorder.client_event_counts),
        "abort_code": recorder.protocol_abort_code,
    }


def _build_timing_report(
    recorder: ProbeRecorder,
    sink: RecordingSilentSink,
    engine: Optional[PlaybackEngine],
    *,
    flow_times: Dict[str, Optional[float]],
    start_wall: float,
    clock: Callable[[], float],
    timeout_seconds: float,
) -> Dict[str, object]:
    seg_timing: List[Dict[str, object]] = []
    for seq in (0, 1):
        times = recorder.valid_pcm_wall_times_by_seq.get(seq, [])
        first = times[0] if times else None
        last = times[-1] if times else None
        seg_timing.append(
            {
                "segment": seq,
                "first_valid_pcm_wall_ms": _round_ms(first),
                "last_valid_pcm_wall_ms": _round_ms(last),
                "receive_span_ms": _round_ms(last - first) if times else None,
                "audio_event_count": recorder.audio_event_count_by_seq.get(seq, 0),
                "valid_pcm_event_count": len(times),
                "bytes_received": len(recorder.received_pcm.get(seq, b"")),
                "inter_arrival": _interval_summary(times),
            }
        )
    first0 = seg_timing[0]["first_valid_pcm_wall_ms"]
    last0 = seg_timing[0]["last_valid_pcm_wall_ms"]
    first1 = seg_timing[1]["first_valid_pcm_wall_ms"]
    first_valid = recorder.first_valid_pcm_wall_ms
    submit1 = flow_times.get("first_submit_wall_ms")
    handshake_updated = recorder.handshake_times_ms.get("session_updated")
    timeline = engine.lipsync_timeline if engine is not None else []
    audio_cues = [cue for cue in timeline if cue.kind == "audio"]
    first_audio_cue = min((cue.start_ms for cue in audio_cues), default=None)
    last_audio_cue = max((cue.end_ms for cue in audio_cues), default=None)
    total_consumed_frames = sum(len(data) // 2 for data in sink.consumed_pcm.values())
    return {
        "wall_clock": "time.monotonic (real wall clock, ms)",
        "connection_establishment_ms": _round_ms(recorder.connection_establishment_ms),
        "open_turn_total_ms": _round_ms(flow_times.get("open_turn_total_ms")),
        "startup_to_first_valid_pcm_ms": _round_ms(first_valid),
        "first_segment_submit_to_first_valid_pcm_ms": (
            _round_ms(first_valid - submit1)
            if first_valid is not None and submit1 is not None
            else None
        ),
        "handshake_ready_to_first_valid_pcm_ms": (
            _round_ms(first_valid - handshake_updated)
            if first_valid is not None and handshake_updated is not None
            else None
        ),
        "second_append_after_first_valid_pcm_ms": flow_times.get("second_append_after_first_pcm_ms"),
        "second_append_wall_ms": _round_ms(flow_times.get("second_append_wall_ms")),
        "end_input_wall_ms": _round_ms(flow_times.get("end_input_wall_ms")),
        "wall_total_ms": _round_ms(_relative_ms(start_wall, clock())),
        "wall_timeout_seconds": timeout_seconds,
        "network_receive": {
            "clock": "time.monotonic timestamps relative to probe start; includes poll cadence",
            "first_audio_event_wall_ms": _round_ms(recorder.first_audio_event_wall_ms),
            "first_valid_pcm_wall_ms": _round_ms(first_valid),
            "per_segment": seg_timing,
            "between_segments_first_pcm_ms": (
                _round_ms(first1 - first0) if first1 is not None and first0 is not None else None
            ),
            "between_segments_audio_gap_ms": (
                _round_ms(first1 - last0) if first1 is not None and last0 is not None else None
            ),
            "all_valid_pcm_inter_arrival": _interval_summary(
                [
                    t
                    for seq in (0, 1)
                    for t in recorder.valid_pcm_wall_times_by_seq.get(seq, [])
                ]
            ),
        },
        "metric_definitions": {
            "connection_establishment_ms": "transport.start duration = WebSocket connect + adapter setup, wall clock",
            "open_turn_total_ms": "engine.open_turn duration including transport.start, wall clock",
            "startup_to_first_valid_pcm_ms": "probe start to first non-empty even-length PCM16 audio event from adapter, wall clock",
            "first_segment_submit_to_first_valid_pcm_ms": "first append_segment call to first valid PCM event, wall clock; includes handshake/commit/network",
            "handshake_ready_to_first_valid_pcm_ms": "session.updated observation to first valid PCM event, wall clock",
            "network_receive": "monotonic timestamps of valid PCM events relative to probe start; quantized by probe poll cadence; not playback time",
            "virtual_playback": "DeterministicSilentSink virtual clock consumed by engine.advance(10); separate from wall/network timestamps",
        },
        "virtual_playback": {
            "clock": "DeterministicSilentSink virtual milliseconds (not wall clock)",
            "engine_now_ms": engine.now_ms if engine is not None else None,
            "first_audio_cue_start_ms": first_audio_cue,
            "last_audio_cue_end_ms": last_audio_cue,
            "total_consumed_frames": total_consumed_frames,
            "total_consumed_ms": round(
                total_consumed_frames * 1000.0 / PROBE_SAMPLE_RATE, 3
            ),
            "sink_advance_calls": sink.advance_calls,
            "sink_consumed_blocks": sink.consumed_blocks,
        },
    }


def _build_output_refusal_report(
    *,
    mode: str,
    offline_scenario: Optional[str],
    credential_source: str,
    timeout_seconds: float,
    error_code: str,
    start_wall: float,
    clock: Callable[[], float],
) -> Dict[str, object]:
    zero_audio = {
        "frames": 0,
        "bytes": 0,
        "duration_ms": 0.0,
        "rms_lsb": 0.0,
        "rms_normalized": 0.0,
        "peak_lsb": 0,
        "peak_normalized": 0.0,
        "silence_ratio": 1.0,
        "non_silent_ratio": 0.0,
        "clipping_ratio": 0.0,
        "has_sound": False,
    }
    return {
        "schema": "u-aetheria-v04-tts-probe/v1",
        "mode": mode,
        "offline_scenario": offline_scenario if mode == "offline" else None,
        "success": False,
        "config": {
            "service": DASHSCOPE_SERVICE,
            "model": FIXED_MODEL,
            "voice": FIXED_VOICE,
            "endpoint": FIXED_ENDPOINT,
            "mode": "commit",
            "response_format": "pcm",
            "sample_rate": PROBE_SAMPLE_RATE,
            "channels": 1,
            "sample_width": 2,
            "block_ms": 10,
            "expected_segments": 2,
            "fixed_texts_valid": True,
            "automatic_retries": 0,
            "engine_virtual_timeouts": "disabled",
            "wall_timeout_seconds": float(timeout_seconds),
            "credential_source": credential_source,
            "credential_value_recorded": False,
        },
        "flow": {
            "open_called": False,
            "handshake_session_updated_observed": False,
            "first_segment_appended": False,
            "first_segment_append_after_session_updated": False,
            "first_valid_pcm_observed_before_second_append": False,
            "second_segment_append_calls": 0,
            "explicit_end_input_calls": 0,
            "end_input_returned": False,
            "automatic_retries": 0,
        },
        "timing": {
            "wall_clock": "time.monotonic (real wall clock, ms)",
            "connection_establishment_ms": None,
            "open_turn_total_ms": None,
            "startup_to_first_valid_pcm_ms": None,
            "first_segment_submit_to_first_valid_pcm_ms": None,
            "handshake_ready_to_first_valid_pcm_ms": None,
            "second_append_after_first_valid_pcm_ms": None,
            "second_append_wall_ms": None,
            "end_input_wall_ms": None,
            "wall_total_ms": _round_ms(_relative_ms(start_wall, clock())),
            "wall_timeout_seconds": float(timeout_seconds),
            "network_receive": {
                "clock": "time.monotonic timestamps relative to probe start; includes poll cadence",
                "first_audio_event_wall_ms": None,
                "first_valid_pcm_wall_ms": None,
                "per_segment": [
                    {
                        "segment": seq,
                        "first_valid_pcm_wall_ms": None,
                        "last_valid_pcm_wall_ms": None,
                        "receive_span_ms": None,
                        "audio_event_count": 0,
                        "valid_pcm_event_count": 0,
                        "bytes_received": 0,
                        "inter_arrival": {"count": 0, "min_ms": None, "mean_ms": None, "max_ms": None},
                    }
                    for seq in (0, 1)
                ],
                "between_segments_first_pcm_ms": None,
                "between_segments_audio_gap_ms": None,
                "all_valid_pcm_inter_arrival": {"count": 0, "min_ms": None, "mean_ms": None, "max_ms": None},
            },
            "virtual_playback": {
                "clock": "DeterministicSilentSink virtual milliseconds (not wall clock)",
                "engine_now_ms": 0,
                "first_audio_cue_start_ms": None,
                "last_audio_cue_end_ms": None,
                "total_consumed_frames": 0,
                "total_consumed_ms": 0.0,
                "sink_advance_calls": 0,
                "sink_consumed_blocks": 0,
            },
        },
        "protocol": {
            "handshake": {
                "websocket_connected": False,
                "session_created": False,
                "session_updated": False,
                "finish_sent": False,
                "session_finished": False,
                "websocket_closed": False,
            },
            "handshake_times_ms": {},
            "server_event_order": [],
            "server_event_counts": {},
            "server_event_facts_first_seen": {},
            "client_event_order": [],
            "client_event_counts": {},
            "abort_code": None,
        },
        "audio": {
            "format": {
                "sample_rate": PROBE_SAMPLE_RATE,
                "channels": 1,
                "sample_width": 2,
                "encoding": "PCM16LE",
            },
            "wav_file": None,
            "wav_written": False,
            "wav_bytes": 0,
            "total_frames": 0,
            "total_duration_ms": 0.0,
            "total_bytes": 0,
            "segments": [
                {"segment": seq, **zero_audio} for seq in (0, 1)
            ],
            "combined": dict(zero_audio),
            "thresholds": {
                "silence_threshold_lsb": SILENCE_THRESHOLD_LSB,
                "clip_threshold_lsb": CLIP_THRESHOLD_LSB,
                "min_segment_rms_normalized": MIN_SEGMENT_RMS_NORMALIZED,
                "min_segment_non_silent_ratio": MIN_SEGMENT_NON_SILENT_RATIO,
                "max_clipping_ratio": MAX_CLIPPING_RATIO,
                "high_silence_warning_ratio": HIGH_SILENCE_WARNING_RATIO,
                "clipping_warning_ratio": CLIPPING_WARNING_RATIO,
            },
            "received_consumed_bytes_match": False,
            "consumed_order": [],
            "quality_warnings": [],
        },
        "transport_events": {
            "counts": {"audio": 0, "end": 0, "error": 0, "other": 0},
            "end_counts_by_segment": {},
            "error_seen": False,
        },
        "lipsync": {
            "cue_count": 0,
            "counts": {"audio": 0, "underrun": 0, "reset": 0, "other": 0},
            "max_openness": 0.0,
            "first_audio_cue_start_ms": None,
            "last_audio_cue_end_ms": None,
            "reset_zero": False,
            "current_mouth_zero": False,
            "cues_included": False,
            "cues": [],
        },
        "receipts": {
            "segment_terminal_count": 0,
            "segments": [],
            "turn": None,
            "turn_receipt_count": 0,
            "engine_diagnostics": {
                "active": False,
                "closed": False,
                "current_mouth": 0.0,
                "engine_now_ms": 0,
                "dropped_events": 0,
                "discarded_bytes_total": 0,
                "last_error_code": None,
                "callback_errors": 0,
                "transport_stop_errors": 0,
            },
        },
        "validation": {
            "passed": False,
            "errors": [error_code],
            "warnings": [],
        },
        "failure": {
            "stage": "output",
            "error_code": error_code,
            "engine_error_code": None,
            "exception_type": None,
        },
        "cleanup": {
            "engine_closed": False,
            "transport_close_called": False,
            "websocket_closed": False,
            "cleanup_errors": 0,
        },
        "report_written": False,
    }


def run_probe(
    output_dir: str | os.PathLike[str],
    *,
    transport_builder: Callable[[ProbeRecorder, float], PlaybackTransport],
    credential: Optional[str],
    mode: str,
    offline_scenario: Optional[str],
    credential_source: str,
    timeout_seconds: float,
    connect_timeout_seconds: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval_seconds: float = 0.005,
) -> Dict[str, object]:
    if mode not in ("offline", "live"):
        raise ValueError("mode must be offline or live")
    if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool):
        raise ValueError("timeout_seconds must be positive")
    if not math.isfinite(float(timeout_seconds)) or float(timeout_seconds) <= 0:
        raise ValueError("timeout_seconds must be positive finite")
    if not isinstance(connect_timeout_seconds, (int, float)) or isinstance(
        connect_timeout_seconds, bool
    ):
        raise ValueError("connect_timeout_seconds must be positive")
    if not math.isfinite(float(connect_timeout_seconds)) or float(connect_timeout_seconds) <= 0:
        raise ValueError("connect_timeout_seconds must be positive finite")
    if not isinstance(poll_interval_seconds, (int, float)) or float(poll_interval_seconds) < 0:
        raise ValueError("poll_interval_seconds must be non-negative")

    output_path = Path(output_dir)
    start_wall = clock()
    deadline = start_wall + float(timeout_seconds)
    try:
        reservation = _prepare_output_dir(output_path)
    except OutputPathError as exc:
        return _build_output_refusal_report(
            mode=mode,
            offline_scenario=offline_scenario,
            credential_source=credential_source,
            timeout_seconds=float(timeout_seconds),
            error_code=exc.code,
            start_wall=start_wall,
            clock=clock,
        )
    try:
        return _run_probe_locked(
            output_path,
            start_wall=start_wall,
            deadline=deadline,
            reservation=reservation,
            transport_builder=transport_builder,
            credential=credential,
            mode=mode,
            offline_scenario=offline_scenario,
            credential_source=credential_source,
            timeout_seconds=float(timeout_seconds),
            clock=clock,
            sleep=sleep,
            poll_interval_seconds=float(poll_interval_seconds),
        )
    except BaseException:
        reservation.cleanup_created_files()
        raise
    finally:
        reservation.release()


def _run_probe_locked(
    output_path: Path,
    *,
    start_wall: float,
    deadline: float,
    reservation: OutputReservation,
    transport_builder: Callable[[ProbeRecorder, float], PlaybackTransport],
    credential: Optional[str],
    mode: str,
    offline_scenario: Optional[str],
    credential_source: str,
    timeout_seconds: float,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval_seconds: float = 0.005,
) -> Dict[str, object]:
    recorder = ProbeRecorder(clock, start_wall)
    sink = RecordingSilentSink(PROBE_PCM_FORMAT)
    engine: Optional[PlaybackEngine] = None
    transport: Optional[PlaybackTransport] = None
    failure: Optional[Dict[str, object]] = None
    stage = "initialise"
    flow: Dict[str, object] = {
        "open_called": False,
        "handshake_session_updated_observed": False,
        "first_segment_appended": False,
        "first_segment_append_after_session_updated": False,
        "first_valid_pcm_observed_before_second_append": False,
        "second_segment_append_calls": 0,
        "explicit_end_input_calls": 0,
        "end_input_returned": False,
        "automatic_retries": 0,
    }
    flow_times: Dict[str, Optional[float]] = {
        "open_turn_total_ms": None,
        "first_submit_wall_ms": None,
        "second_append_wall_ms": None,
        "second_append_after_first_pcm_ms": None,
        "end_input_wall_ms": None,
    }
    cleanup_errors = 0
    handshake_reader = recorder.handshake

    def infer_stage(default_stage: str) -> str:
        if not handshake_reader["websocket_connected"]:
            return "connect"
        if not handshake_reader["session_updated"]:
            return "handshake"
        return default_stage

    try:
        stage = "credential"
        if not isinstance(credential, str) or not credential.strip():
            failure = {
                "stage": "credential",
                "error_code": "credential_missing",
                "engine_error_code": None,
                "exception_type": None,
            }
        else:
            stage = "config"
            transport = transport_builder(recorder, deadline)
            _validate_fixed_config(transport)
            stage = "connect"
            wrapped = ObservingTransport(transport, recorder)
            engine = PlaybackEngine(
                wrapped,
                sink,
                block_ms=10,
                input_idle_timeout_ms=None,
                first_audio_timeout_ms=None,
                stall_timeout_ms=None,
            )
            stage = "open_turn"
            open_wall = clock()
            handle = engine.open_turn(PROBE_TURN_ID, transport_credential=credential)
            flow["open_called"] = True
            flow_times["open_turn_total_ms"] = (clock() - open_wall) * 1000.0
            if engine.turn_receipts or engine.active_handle is None:
                receipt = engine.turn_receipts[0] if engine.turn_receipts else None
                failure = {
                    "stage": infer_stage("open_turn"),
                    "error_code": "engine_failed",
                    "engine_error_code": _error_code_category(
                        receipt.error_code if receipt is not None else engine.diagnostics().last_error_code
                    ),
                    "exception_type": None,
                }
            else:
                try:
                    # Wait for the real session.updated handshake before the
                    # first append_segment. advance(0) polls transport without
                    # moving the virtual playback clock.
                    stage = "wait_session_updated"
                    while not recorder.handshake["session_updated"]:
                        if clock() >= deadline:
                            raise ProbeTimeoutError("wall deadline exceeded")
                        if engine.turn_receipts:
                            break
                        engine.advance(0)
                        if engine.turn_receipts:
                            break
                        if recorder.handshake["session_updated"]:
                            break
                        remaining = min(
                            float(poll_interval_seconds),
                            max(0.0, deadline - clock()),
                        )
                        if remaining > 0 and poll_interval_seconds > 0:
                            sleep(remaining)
                    if not engine.turn_receipts and not recorder.handshake["session_updated"]:
                        raise ProbeTimeoutError("wall deadline exceeded before session.updated")
                    if not engine.turn_receipts:
                        flow["handshake_session_updated_observed"] = True
                        stage = "submit_first_segment"
                        submit1_wall = clock()
                        flow_times["first_submit_wall_ms"] = _relative_ms(
                            start_wall, submit1_wall
                        )
                        engine.append_segment(handle, 0, PROBE_SEGMENT_TEXTS[0], "seg-0")
                        flow["first_segment_appended"] = True
                        flow["first_segment_append_after_session_updated"] = bool(
                            recorder.handshake["session_updated"]
                            and recorder.handshake_times_ms.get("session_updated", 0.0)
                            <= float(flow_times["first_submit_wall_ms"])
                        )
                        stage = "first_audio"
                        while True:
                            if clock() >= deadline:
                                raise ProbeTimeoutError("wall deadline exceeded")
                            if engine.turn_receipts:
                                break
                            engine.advance(10)
                            if engine.turn_receipts:
                                break
                            if (
                                flow["second_segment_append_calls"] == 0
                                and recorder.first_valid_pcm_wall_ms is not None
                            ):
                                if engine.active_handle is None:
                                    break
                                stage = "append_second_segment"
                                second_wall = clock()
                                flow["second_segment_append_calls"] += 1
                                flow_times["second_append_wall_ms"] = _relative_ms(
                                    start_wall, second_wall
                                )
                                flow_times["second_append_after_first_pcm_ms"] = round(
                                    second_wall * 1000.0 - start_wall * 1000.0
                                    - recorder.first_valid_pcm_wall_ms,
                                    3,
                                )
                                engine.append_segment(
                                    handle, 1, PROBE_SEGMENT_TEXTS[1], "seg-1"
                                )
                                flow["first_valid_pcm_observed_before_second_append"] = (
                                    recorder.first_valid_pcm_wall_ms is not None
                                    and float(flow_times["second_append_wall_ms"])
                                    >= recorder.first_valid_pcm_wall_ms
                                )
                                stage = "seal_input"
                                flow["explicit_end_input_calls"] += 1
                                end_wall = clock()
                                flow_times["end_input_wall_ms"] = _relative_ms(
                                    start_wall, end_wall
                                )
                                flow["end_input_returned"] = bool(engine.end_input(handle))
                                stage = "finalize"
                            remaining = min(
                                float(poll_interval_seconds),
                                max(0.0, deadline - clock()),
                            )
                            if remaining > 0 and poll_interval_seconds > 0:
                                sleep(remaining)
                except ProbeTimeoutError:
                    failure = {
                        "stage": infer_stage(stage),
                        "error_code": "wall_timeout",
                        "engine_error_code": _error_code_category(
                            engine.diagnostics().last_error_code
                        ),
                        "exception_type": None,
                    }
                except Exception as exc:
                    failure = {
                        "stage": infer_stage(stage),
                        "error_code": "probe_exception",
                        "engine_error_code": _error_code_category(
                            engine.diagnostics().last_error_code
                        ),
                        "exception_type": _exception_type_name(exc),
                    }
                if failure is None and engine.turn_receipts:
                    receipt = engine.turn_receipts[0]
                    if not receipt.terminal or receipt.state != "completed":
                        failure = {
                            "stage": infer_stage(stage),
                            "error_code": "engine_failed",
                            "engine_error_code": _error_code_category(receipt.error_code),
                            "exception_type": None,
                        }
                elif failure is None and not engine.turn_receipts:
                    failure = {
                        "stage": infer_stage(stage),
                        "error_code": "engine_failed",
                        "engine_error_code": _error_code_category(
                            engine.diagnostics().last_error_code
                        ),
                        "exception_type": None,
                    }
    except ProbeConfigError:
        failure = {
            "stage": "config",
            "error_code": "config_mismatch",
            "engine_error_code": None,
            "exception_type": None,
        }
    except OSError:
        failure = {
            "stage": "output",
            "error_code": "output_write_failed",
            "engine_error_code": None,
            "exception_type": "OSError",
        }
    except Exception as exc:
        failure = {
            "stage": infer_stage(stage),
            "error_code": "probe_exception",
            "engine_error_code": _error_code_category(
                engine.diagnostics().last_error_code if engine is not None else None
            ),
            "exception_type": _exception_type_name(exc),
        }
    finally:
        if engine is not None:
            try:
                engine.close()
            except Exception:
                cleanup_errors += 1
        elif transport is not None:
            try:
                transport.close()
                recorder.record_close()
            except Exception:
                cleanup_errors += 1

    # Capture sanitized evidence after cleanup.
    received_pcm = {
        seq: bytes(data) for seq, data in recorder.received_pcm.items() if _is_strict_int(seq)
    }
    consumed_pcm = {
        seq: bytes(data) for seq, data in sink.consumed_pcm.items() if _is_strict_int(seq)
    }
    quality = _quality_for_segments(consumed_pcm)
    consumed_seq_blocks = list(sink.consumed_seqs)
    protocol_report = _build_protocol_report(recorder)
    cleanup_report = {
        "engine_closed": bool(engine.closed) if engine is not None else False,
        "transport_close_called": bool(recorder.transport_close_called),
        "websocket_closed": bool(recorder.handshake["websocket_closed"]),
        "cleanup_errors": cleanup_errors,
    }
    diagnostics = (
        engine.diagnostics()
        if engine is not None
        else EngineDiagnostics(
            active=False,
            closed=False,
            playback_id=None,
            turn_id=None,
            current_seq=None,
            now_ms=sink.now_ms,
            current_mouth=0.0,
            engine_buffered_bytes=0,
            sink_pending_bytes=0,
            dropped_events=0,
            discarded_bytes_total=0,
            last_error_code=None,
            last_error_message=None,
            callback_errors=0,
            transport_stop_errors=0,
        )
    )
    timeline = list(engine.lipsync_timeline) if engine is not None else []
    turn_receipts = list(engine.turn_receipts) if engine is not None else []
    segment_receipts = list(engine.segment_receipts) if engine is not None else []
    current_mouth = engine.current_mouth if engine is not None else 0.0
    validation_errors, warnings = validate_probe_evidence(
        turn_receipts=turn_receipts,
        segment_receipts=segment_receipts,
        received_pcm=received_pcm,
        consumed_pcm=consumed_pcm,
        consumed_seq_blocks=consumed_seq_blocks,
        lipsync_timeline=timeline,
        current_mouth=current_mouth,
        diagnostics=diagnostics,
        quality=quality,
        flow=flow,
        protocol=protocol_report,
        cleanup=cleanup_report,
    )
    success = failure is None and not validation_errors
    if failure is None and validation_errors:
        failure = {
            "stage": "validation",
            "error_code": "validation_failed",
            "engine_error_code": _error_code_category(diagnostics.last_error_code),
            "exception_type": None,
        }
    if cleanup_errors:
        validation_errors.append("cleanup_error")
        if success:
            success = False
            failure = {
                "stage": "cleanup",
                "error_code": "probe_exception",
                "engine_error_code": None,
                "exception_type": "CleanupError",
            }

    # Export WAV only after every validation check succeeded. Publication is
    # exclusive (no-overwrite); historical files are never removed or replaced.
    wav_path = output_path / PROBE_WAV_NAME
    report_path = output_path / PROBE_REPORT_NAME
    wav_written = False
    wav_bytes = b""
    wav_identity: Optional[Tuple[int, int]] = None
    if success:
        wav_bytes = _combine_pcm(
            [consumed_pcm.get(0, b""), consumed_pcm.get(1, b"")]
        )
        try:
            wav_identity = _atomic_write_wav(wav_path, wav_bytes)
            reservation.track_created(wav_path, wav_identity)
            wav_written = True
        except OutputPathError as exc:
            success = False
            failure = {
                "stage": "output",
                "error_code": exc.code,
                "engine_error_code": None,
                "exception_type": None,
            }
            validation_errors.append("wav_write_failed")
            wav_bytes = b""
            wav_written = False
            wav_identity = None
        except Exception as exc:
            success = False
            failure = {
                "stage": "output",
                "error_code": "output_write_failed",
                "engine_error_code": None,
                "exception_type": _exception_type_name(exc),
            }
            validation_errors.append("wav_write_failed")
            wav_bytes = b""
            wav_written = False
            wav_identity = None

    total_pcm = _combine_pcm(
        [consumed_pcm.get(seq, b"") for seq in sorted(consumed_pcm)]
    )
    total_metrics = _pcm_metrics(total_pcm)
    terminal_segments = [
        _receipt_brief_segment(receipt)
        for receipt in sorted(
            (r for r in segment_receipts if r.terminal),
            key=lambda r: (r.seq, r.state),
        )
    ]
    lipsync_counts = {"audio": 0, "underrun": 0, "reset": 0, "other": 0}
    for cue in timeline:
        key = cue.kind if cue.kind in lipsync_counts else "other"
        lipsync_counts[key] += 1
    audio_cues = [cue for cue in timeline if cue.kind == "audio"]
    lipsync_report = {
        "cue_count": len(timeline),
        "counts": lipsync_counts,
        "max_openness": round(max((cue.openness for cue in timeline), default=0.0), 6),
        "first_audio_cue_start_ms": min((cue.start_ms for cue in audio_cues), default=None),
        "last_audio_cue_end_ms": max((cue.end_ms for cue in audio_cues), default=None),
        "reset_zero": bool(
            timeline
            and timeline[-1].kind == "reset"
            and timeline[-1].openness == 0.0
            and timeline[-1].rms == 0.0
        ),
        "current_mouth_zero": current_mouth == 0.0,
        "cues_included": bool(success),
        "cues": [_lipsync_brief(cue) for cue in timeline] if success else [],
    }
    if success and len(lipsync_report["cues"]) > 5000:
        lipsync_report["cues"] = lipsync_report["cues"][:5000]
        lipsync_report["cues_truncated"] = True

    segment_timing = _build_timing_report(
        recorder,
        sink,
        engine,
        flow_times=flow_times,
        start_wall=start_wall,
        clock=clock,
        timeout_seconds=float(timeout_seconds),
    )
    report: Dict[str, object] = {
        "schema": "u-aetheria-v04-tts-probe/v1",
        "mode": mode,
        "offline_scenario": offline_scenario if mode == "offline" else None,
        "success": bool(success),
        "config": {
            "service": DASHSCOPE_SERVICE,
            "model": FIXED_MODEL,
            "voice": FIXED_VOICE,
            "endpoint": FIXED_ENDPOINT,
            "mode": "commit",
            "response_format": "pcm",
            "sample_rate": PROBE_SAMPLE_RATE,
            "channels": 1,
            "sample_width": 2,
            "block_ms": 10,
            "expected_segments": 2,
            "fixed_texts_valid": True,
            "automatic_retries": 0,
            "engine_virtual_timeouts": "disabled",
            "wall_timeout_seconds": float(timeout_seconds),
            "credential_source": credential_source,
            "credential_value_recorded": False,
        },
        "flow": flow,
        "timing": segment_timing,
        "protocol": protocol_report,
        "audio": {
            "format": {
                "sample_rate": PROBE_SAMPLE_RATE,
                "channels": 1,
                "sample_width": 2,
                "encoding": "PCM16LE",
            },
            "wav_file": PROBE_WAV_NAME if wav_written else None,
            "wav_written": wav_written,
            "wav_bytes": len(wav_bytes) if wav_written else 0,
            "total_frames": total_metrics["frames"],
            "total_duration_ms": total_metrics["duration_ms"],
            "total_bytes": total_metrics["bytes"],
            "segments": [
                {"segment": seq, **(quality.get(seq) or _pcm_metrics(b"", PROBE_SAMPLE_RATE))}
                for seq in (0, 1)
            ],
            "combined": total_metrics,
            "thresholds": {
                "silence_threshold_lsb": SILENCE_THRESHOLD_LSB,
                "clip_threshold_lsb": CLIP_THRESHOLD_LSB,
                "min_segment_rms_normalized": MIN_SEGMENT_RMS_NORMALIZED,
                "min_segment_non_silent_ratio": MIN_SEGMENT_NON_SILENT_RATIO,
                "max_clipping_ratio": MAX_CLIPPING_RATIO,
                "high_silence_warning_ratio": HIGH_SILENCE_WARNING_RATIO,
                "clipping_warning_ratio": CLIPPING_WARNING_RATIO,
            },
            "received_consumed_bytes_match": bool(
                received_pcm.get(0, b"") == consumed_pcm.get(0, b"")
                and received_pcm.get(1, b"") == consumed_pcm.get(1, b"")
            ),
            "consumed_order": [
                seq
                for seq in dict.fromkeys(consumed_seq_blocks)
            ],
            "quality_warnings": warnings,
        },
        "transport_events": {
            "counts": dict(recorder.transport_event_counts),
            "end_counts_by_segment": {
                str(seq): count for seq, count in sorted(recorder.end_counts_by_seq.items())
            },
            "error_seen": recorder.transport_error_seen,
        },
        "lipsync": lipsync_report,
        "receipts": {
            "segment_terminal_count": len(terminal_segments),
            "segments": terminal_segments,
            "turn": _receipt_brief_turn(turn_receipts[0]) if turn_receipts else None,
            "turn_receipt_count": len(turn_receipts),
            "engine_diagnostics": {
                "active": diagnostics.active,
                "closed": diagnostics.closed,
                "current_mouth": round(diagnostics.current_mouth, 6),
                "engine_now_ms": diagnostics.now_ms,
                "dropped_events": diagnostics.dropped_events,
                "discarded_bytes_total": diagnostics.discarded_bytes_total,
                "last_error_code": _error_code_category(diagnostics.last_error_code),
                "callback_errors": diagnostics.callback_errors,
                "transport_stop_errors": diagnostics.transport_stop_errors,
            },
        },
        "validation": {
            "passed": bool(success),
            "errors": list(validation_errors),
            "warnings": list(warnings),
        },
        "failure": failure if not success else None,
        "cleanup": cleanup_report,
    }

    report_written = False
    report["report_written"] = True
    try:
        report_identity = _atomic_write_json(report_path, report)
        reservation.track_created(report_path, report_identity)
        report_written = True
    except Exception as exc:
        report["report_written"] = False
        # Remove only the WAV created by this run and only while its inode is
        # still ours; never touch pre-existing/other-run files.
        if wav_written and wav_identity is not None:
            _unlink_if_same_identity(wav_path, wav_identity)
        wav_written = False
        wav_identity = None
        if isinstance(exc, OutputPathError):
            failure_code = exc.code
            failure_type: Optional[str] = None
        else:
            failure_code = "output_write_failed"
            failure_type = _exception_type_name(exc)
        # Fall back to a minimal sanitized failure report only for write
        # failures; on a path conflict do not attempt to overwrite the other
        # run's/external report entry.
        fallback = {
            "schema": "u-aetheria-v04-tts-probe/v1",
            "success": False,
            "failure": {
                "stage": "output",
                "error_code": failure_code,
                "engine_error_code": None,
                "exception_type": failure_type,
            },
            "wav_file": None,
            "report_written": True,
        }
        if not (isinstance(exc, OutputPathError) and exc.code == "output_conflict"):
            try:
                fallback_identity = _atomic_write_json(report_path, fallback)
                reservation.track_created(report_path, fallback_identity)
                report_written = True
            except Exception:
                report_written = False
                fallback["report_written"] = False
        else:
            report_written = False
            fallback["report_written"] = False
        report["success"] = False
        report["failure"] = fallback["failure"]
        if isinstance(report.get("audio"), dict):
            report["audio"]["wav_written"] = False
            report["audio"]["wav_file"] = None
            report["audio"]["wav_bytes"] = 0
        if isinstance(report.get("validation"), dict):
            report["validation"]["passed"] = False
            if "report_write_failed" not in report["validation"]["errors"]:
                report["validation"]["errors"].append("report_write_failed")
        report["report_written"] = report_written
        return report
    return report


def _offline_builder(scenario: str) -> Callable[[ProbeRecorder, float], PlaybackTransport]:
    def build(recorder: ProbeRecorder, deadline: float) -> PlaybackTransport:
        factory = _OfflineFactory(scenario)
        adapter = DashScopeRealtimeTransport(
            enabled=True,
            websocket_factory=factory,
            observer=recorder.observe_protocol,
        )
        # Keep factory reference only in memory for adapter lifetime; no report.
        return adapter

    return build


def run_offline_probe(
    output_dir: str | os.PathLike[str],
    *,
    scenario: str = "normal",
    timeout_seconds: float = 45.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval_seconds: float = 0.005,
) -> Dict[str, object]:
    if scenario not in OFFLINE_SCENARIOS:
        raise ValueError("unknown offline scenario")
    credential: Optional[str] = (
        None if scenario == "missing_credential" else _OFFLINE_CREDENTIAL
    )
    credential_source = "offline_none" if credential is None else "offline_synthetic"
    if credential is None:
        def builder(recorder: ProbeRecorder, deadline: float) -> PlaybackTransport:
            raise AssertionError("transport builder must not be used without credential")
    else:
        def builder(recorder: ProbeRecorder, deadline: float) -> PlaybackTransport:
            # Defer builder creation until after output-path preflight so an
            # existing-file/symlink/busy-lock rejection touches no transport.
            return _offline_builder(scenario)(recorder, deadline)

    return run_probe(
        output_dir,
        transport_builder=builder,
        credential=credential,
        mode="offline",
        offline_scenario=scenario,
        credential_source=credential_source,
        timeout_seconds=timeout_seconds,
        connect_timeout_seconds=float(min(10.0, max(0.1, timeout_seconds))),
        clock=clock,
        sleep=sleep,
        poll_interval_seconds=poll_interval_seconds,
    )


def _live_builder(
    clock: Callable[[], float],
    connect_timeout_seconds: float,
) -> Callable[[ProbeRecorder, float], PlaybackTransport]:
    def build(recorder: ProbeRecorder, deadline: float) -> PlaybackTransport:
        def factory(url: str, headers: Dict[str, str]) -> object:
            remaining = deadline - clock()
            if remaining <= 0:
                raise TimeoutError("probe deadline expired before connect")
            timeout = max(0.05, min(float(connect_timeout_seconds), remaining))
            # Existing stdlib client with certificate verification unchanged.
            return StdlibWebSocket.connect(url, headers, timeout=timeout)

        return DashScopeRealtimeTransport(
            enabled=True,
            websocket_factory=factory,
            observer=recorder.observe_protocol,
        )

    return build


def run_live_probe(
    output_dir: str | os.PathLike[str],
    *,
    credential: Optional[str] = None,
    timeout_seconds: float = 45.0,
    connect_timeout_seconds: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval_seconds: float = 0.005,
) -> Dict[str, object]:
    def builder(recorder: ProbeRecorder, deadline: float) -> PlaybackTransport:
        # Defer live builder/factory construction until after output preflight.
        return _live_builder(clock, connect_timeout_seconds)(recorder, deadline)

    return run_probe(
        output_dir,
        transport_builder=builder,
        credential=credential,
        mode="live",
        offline_scenario=None,
        credential_source="env:DASHSCOPE_API_KEY",
        timeout_seconds=timeout_seconds,
        connect_timeout_seconds=connect_timeout_seconds,
        clock=clock,
        sleep=sleep,
        poll_interval_seconds=poll_interval_seconds,
    )


def _print_summary(report: Dict[str, object]) -> None:
    mode = report.get("mode", "?")
    scenario = report.get("offline_scenario")
    success = bool(report.get("success"))
    failure = report.get("failure") if isinstance(report.get("failure"), dict) else {}
    validation = report.get("validation") if isinstance(report.get("validation"), dict) else {}
    timing = report.get("timing") if isinstance(report.get("timing"), dict) else {}
    audio = report.get("audio") if isinstance(report.get("audio"), dict) else {}
    segments = audio.get("segments") if isinstance(audio.get("segments"), list) else []
    print(
        f"mode={mode}"
        + (f" scenario={scenario}" if scenario else "")
        + f" success={'true' if success else 'false'}"
    )
    if not success:
        print(
            "failure_stage={stage} error_code={error_code} engine_error_code={engine_code}".format(
                stage=failure.get("stage", "-"),
                error_code=failure.get("error_code", "-"),
                engine_code=failure.get("engine_error_code") or "-",
            )
        )
    print(
        "first_valid_pcm_ms={first} submit_to_first_pcm_ms={submit} wall_total_ms={wall}".format(
            first=timing.get("startup_to_first_valid_pcm_ms"),
            submit=timing.get("first_segment_submit_to_first_valid_pcm_ms"),
            wall=timing.get("wall_total_ms"),
        )
    )
    for item in segments:
        if not isinstance(item, dict):
            continue
        print(
            "segment={segment} frames={frames} duration_ms={duration} "
            "rms={rms} peak_lsb={peak} silence_ratio={silence} clipping_ratio={clip}".format(
                segment=item.get("segment"),
                frames=item.get("frames"),
                duration=item.get("duration_ms"),
                rms=item.get("rms_normalized"),
                peak=item.get("peak_lsb"),
                silence=item.get("silence_ratio"),
                clip=item.get("clipping_ratio"),
            )
        )
    validation_text = "passed" if validation.get("passed") else "failed"
    errors = validation.get("errors", [])
    error_text = ",".join(str(item) for item in errors[:6]) or "none"
    report_shown = PROBE_REPORT_NAME if report.get("report_written") else "none"
    print(
        "wav={wav} report={report} validation={validation} errors={errors}".format(
            wav=audio.get("wav_file") or "none",
            report=report_shown,
            validation=validation_text,
            errors=error_text,
        )
    )


class _SafeArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that never echoes arbitrary argv values on errors."""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        sys.stderr.write("probe_cli_error=invalid_arguments\n")
        raise SystemExit(2)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _SafeArgumentParser(
        description=(
            "V04 silent TTS probe (default offline; explicit --live uses "
            "DASHSCOPE_API_KEY from the environment and fixed DashScope config)"
        )
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="explicit output directory for tts_probe.wav / tts_probe_report.json",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--live",
        action="store_true",
        help="explicitly enable real network run (reads DASHSCOPE_API_KEY env)",
    )
    mode_group.add_argument(
        "--offline",
        action="store_true",
        help="offline deterministic simulation (default when --live is absent)",
    )
    parser.add_argument(
        "--scenario",
        default="normal",
        choices=OFFLINE_SCENARIOS,
        help="offline-only deterministic scenario (default: normal)",
    )
    parser.add_argument(
        "--timeout-seconds",
        type=float,
        default=45.0,
        help="real wall-clock total deadline in seconds (default: 45)",
    )
    parser.add_argument(
        "--connect-timeout-seconds",
        type=float,
        default=10.0,
        help="live WebSocket connect timeout bounded by total deadline (default: 10)",
    )
    args = parser.parse_args(argv)
    if not isinstance(args.output_dir, str) or not args.output_dir.strip():
        parser.error("--output-dir must be a non-empty explicit path")
    if not math.isfinite(args.timeout_seconds) or args.timeout_seconds <= 0:
        parser.error("--timeout-seconds must be a positive finite number")
    if not math.isfinite(args.connect_timeout_seconds) or args.connect_timeout_seconds <= 0:
        parser.error("--connect-timeout-seconds must be a positive finite number")
    if args.live and args.scenario != "normal":
        parser.error("--scenario is offline-only and cannot be combined with --live")
    try:
        if args.live:
            # Environment credential read is intentionally confined to this
            # explicit --live branch. The value is injected only into the
            # adapter call below and is never stored/logged/reported.
            credential = os.environ.get("DASHSCOPE_API_KEY")
            report = run_live_probe(
                args.output_dir,
                credential=credential,
                timeout_seconds=args.timeout_seconds,
                connect_timeout_seconds=args.connect_timeout_seconds,
            )
        else:
            report = run_offline_probe(
                args.output_dir,
                scenario=args.scenario,
                timeout_seconds=args.timeout_seconds,
            )
    except Exception as exc:
        print(
            f"probe_error=output_or_internal_failure exception_type={_exception_type_name(exc)}"
        )
        return 2
    _print_summary(report)
    return 0 if report.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
