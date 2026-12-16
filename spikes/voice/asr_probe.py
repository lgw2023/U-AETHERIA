"""V05 streaming ASR validation probe: V04 WAV -> 24k->16k -> V03 AsrSession -> DashScope ASR.

Default offline mode never reads environment credentials and never opens a
network connection. Only explicit --live reads DASHSCOPE_API_KEY in the CLI
branch and injects it once via AsrSession.open_utterance(..., transport_credential=...).
The adapter endpoint/model/sample-rate/language are fixed (Beijing DashScope
qwen3-asr-flash-realtime, 16 kHz mono PCM16LE, manual turn_detection=None) and
never auto-switch/retry.

Live upload is restricted to the two known V04 synthetic sample SHA256 entries
using fixed literal verification with no custom allowlist parameter on public
online entry points; the input file is read once with a bounded single read,
hashed, and the same bytes are decoded as WAV before any transport builder or
network call. Offline mode can run directly with a deterministic built-in
synthetic WAV (no --input-wav required) or test a supplied synthetic WAV without
the live allowlist.

The report records sanitized protocol observations, monotonic timings (real
wall clock), connection primary-failure classification (structured HTTP status
and safe categories, no cascaded errors for unreached stages), cleanup
distinction between never-connected and connected-but-not-cleaned, audio
conversion/transport counts, unique terminal state, and the allowed known-sample
final transcript vs reference normalization/edit-distance/CER comparison only
for bounded known-sample Chinese vocabulary; suspicious/credential/identifier/
overlong transcript content is redacted to "[redacted]" while numeric metrics
remain. Link success is separate from text match. No dialogue routing,
credentials, input paths, raw packets, raw exceptions, server error text/IDs,
or partial texts are recorded.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import struct
import sys
import time
import unicodedata
from dataclasses import dataclass
from collections import deque
from typing import Callable, Deque, Dict, List, Optional, Sequence, Tuple
import wave

from dashscope_asr import (
    DASHSCOPE_ASR_INPUT_AUDIO_FORMAT,
    DASHSCOPE_ASR_LANGUAGE,
    DASHSCOPE_ASR_MODEL,
    DASHSCOPE_ASR_REALTIME_URL,
    DASHSCOPE_ASR_SAMPLE_RATE,
    DASHSCOPE_ASR_SERVICE,
    DashScopeAsrRealtimeTransport,
)
from probe_io import (
    OutputPathError,
    OutputReservation,
    SafeArgumentParser,
    atomic_write_json_exclusive,
    prepare_output_dir,
)
from streaming_asr import (
    AsrConfig,
    AsrDiagnostics,
    AsrRequest,
    AsrResult,
    AsrSession,
    AsrTransportEvent,
    StreamingAsrTransport,
)
from synthetic import tone_pcm
from voice_engine import PcmFormat
from ws_client import StdlibWebSocket, WebSocketClosedError

PROBE_REPORT_NAME = "asr_probe_report.json"
PROBE_LOCK_NAME = ".asr_probe.lock"
PROBE_TURN_ID = "v05-asr-probe"
PROBE_UTTERANCE_ID = 0
REFERENCE_TEXT = "你好，今天阳光很好。我们出发吧。"

_FIXED_LIVE_SAMPLE_SHA256 = (
    "38e3d7f9bfa3a3001fa5cfeb379e0cf82da7139cb9b42e37fe5ce8728526c888",
    "421e037a2f7a2565f40299cdfcb9152a873cc15ad141948d055878e56dc57a10",
)
ALLOWED_LIVE_SAMPLE_SHA256 = frozenset(_FIXED_LIVE_SAMPLE_SHA256)
MAX_INPUT_WAV_BYTES = 4 * 1024 * 1024
INPUT_SAMPLE_RATE = 24000
ASR_SAMPLE_RATE = 16000
ASR_CHUNK_MS = 40
PROBE_PCM_FORMAT = PcmFormat(sample_rate=ASR_SAMPLE_RATE)
FIXED_ENDPOINT = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
)
FIXED_MODEL = "qwen3-asr-flash-realtime"
FIXED_SERVICE = "dashscope-cn-beijing"
FIXED_LANGUAGE = "zh"
FIXED_INPUT_FORMAT = "pcm"
LOWPASS_CUTOFF_HZ = 7000.0
RESAMPLER_TAPS_PER_SIDE = 16
OFFLINE_SCENARIOS = (
    "normal",
    "text_mismatch",
    "partial_only",
    "empty_final",
    "no_finish",
    "timeout",
    "error",
    "disconnect",
    "late_events",
    "precommit_partial",
)
_OFFLINE_CREDENTIAL = "offline-synthetic-credential-not-a-secret"
_OFFLINE_SENTINEL_ID = "OFFLINE_ASR_IDENTIFIER_SENTINEL"
_OFFLINE_SENTINEL_MESSAGE = "OFFLINE_ASR_PRIVATE_ERROR_MESSAGE_SENTINEL"
_OFFLINE_SENTINEL_CODE = "OFFLINE_ASR_ERROR_CODE_SENTINEL"

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SAFE_FIELD_RE = _SAFE_TOKEN_RE
_SAFE_CONNECTION_CODE_RE = re.compile(
    r"^(?:http_[1-5][0-9]{2}|authentication_failed|forbidden|rate_limited|"
    r"http_error|handshake_failed|tls_error|connection_error|connection_timeout)$"
)
_SAFE_CONNECTION_CATEGORIES = frozenset(
    {
        "authentication_failed",
        "forbidden",
        "rate_limited",
        "http_error",
        "handshake_failed",
        "tls_error",
        "connection_error",
        "connection_timeout",
    }
)


def _normalize_connection_fields(
    code: object, category: object, http_status: object
) -> Tuple[str, str, Optional[int]]:
    safe_code = (
        code
        if isinstance(code, str) and _SAFE_CONNECTION_CODE_RE.fullmatch(code)
        else "connection_error"
    )
    if isinstance(category, str) and category in _SAFE_CONNECTION_CATEGORIES:
        safe_category = category
    elif safe_code.startswith("http_"):
        status_digits = safe_code[5:]
        if status_digits == "401":
            safe_category = "authentication_failed"
        elif status_digits == "403":
            safe_category = "forbidden"
        elif status_digits == "429":
            safe_category = "rate_limited"
        else:
            safe_category = "http_error"
    elif safe_code in _SAFE_CONNECTION_CATEGORIES:
        safe_category = safe_code
    else:
        safe_category = "connection_error"
    safe_status = (
        http_status
        if isinstance(http_status, int)
        and not isinstance(http_status, bool)
        and 100 <= http_status <= 599
        else None
    )
    return safe_code, safe_category, safe_status

_PROBE_SERVER_EVENT_NAMES = frozenset(
    {
        "session.created",
        "session.updated",
        "session.finished",
        "input_audio_buffer.committed",
        "conversation.item.created",
        "conversation.item.added",
        "conversation.item.input_audio_transcription.text",
        "conversation.item.input_audio_transcription.completed",
        "conversation.item.input_audio_transcription.failed",
        "error",
        "<unexpected>",
    }
)
_PROBE_CLIENT_EVENT_NAMES = frozenset(
    {
        "session.update",
        "input_audio_buffer.append",
        "input_audio_buffer.commit",
        "session.finish",
    }
)
_SAFE_ERROR_CODES = frozenset(
    {
        "asr_failed",
        "asr_timeout",
        "audio_buffer_limit_exceeded",
        "audio_sent_after_end",
        "cancelled",
        "cleanup_failed",
        "completed_before_commit",
        "config_mismatch",
        "connection_closed",
        "connection_error",
        "connection_timeout",
        "credential_invalid",
        "credential_missing",
        "duplicate_committed",
        "duplicate_completed",
        "duplicate_session_created",
        "duplicate_session_updated",
        "empty_audio",
        "format_mismatch",
        "input_empty",
        "input_format_invalid",
        "input_length_invalid",
        "input_missing",
        "input_not_allowed",
        "input_too_large",
        "input_unreadable",
        "input_wav_invalid",
        "invalid_json",
        "language_mismatch",
        "missing_completed_transcript",
        "model_mismatch",
        "output_busy",
        "output_conflict",
        "output_path_invalid",
        "output_write_failed",
        "overload",
        "preview_after_completed",
        "preview_before_commit",
        "probe_exception",
        "protocol_error",
        "sample_rate_mismatch",
        "server_error",
        "session_closed",
        "handshake_failed",
        "tls_error",
        "http_error",
        "authentication_failed",
        "forbidden",
        "rate_limited",
        "session_finished_before_completed",
        "session_finished_before_finish",
        "session_updated_before_update",
        "transcription_config_mismatch",
        "transcription_failed",
        "transport_error",
        "turn_detection_mismatch",
        "unexpected_server_event",
        "upstream_or_unknown",
        "validation_failed",
        "wall_timeout",
        "websocket_receive_failed",
        "websocket_send_failed",
    }
)
_SAFE_REASON_CODES = _SAFE_ERROR_CODES | frozenset(
    {"completed", "failed", "superseded", "other"}
)


class InputWavError(ValueError):
    """Safe input rejection with a fixed non-sensitive error code."""

    _CODES = frozenset(
        {
            "input_unreadable",
            "input_too_large",
            "input_wav_invalid",
            "input_format_invalid",
            "input_length_invalid",
            "input_not_allowed",
            "input_missing",
        }
    )

    def __init__(self, code: str) -> None:
        self.code = code if code in self._CODES else "input_wav_invalid"
        super().__init__(self.code)


@dataclass(frozen=True)
class InputData:
    source: str
    approved_known_sample: Optional[bool]
    input_info: Dict[str, object]
    converted_info: Dict[str, object]
    pcm16: bytes


def _is_strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _safe_label(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return value if _SAFE_TOKEN_RE.fullmatch(value) else "other"


def _safe_reason(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    return value if value in _SAFE_REASON_CODES else "upstream_or_unknown"


def _error_code_category(code: object) -> Optional[str]:
    if not isinstance(code, str) or not code:
        return None
    return code if code in _SAFE_ERROR_CODES else "upstream_or_unknown"


def _round_ms(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 3)


# ---------------------------------------------------------------------- input / conversion


def build_builtin_wav_bytes() -> bytes:
    """Deterministic 24 kHz mono PCM16LE synthetic WAV for offline runs."""

    pcm = tone_pcm(
        240, freq_hz=440.0, amplitude=0.35, sample_rate=INPUT_SAMPLE_RATE
    )
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(1)
        wav_file.setsampwidth(2)
        wav_file.setframerate(INPUT_SAMPLE_RATE)
        wav_file.writeframes(pcm)
    return buffer.getvalue()


def read_bounded_input_bytes(
    path: str | os.PathLike[str], *, max_bytes: int = MAX_INPUT_WAV_BYTES
) -> bytes:
    """Read the input once with a hard upper bound (at most max_bytes+1 read)."""

    try:
        with open(path, "rb") as handle:
            data = handle.read(max_bytes + 1)
    except OSError:
        raise InputWavError("input_unreadable") from None
    if len(data) > max_bytes:
        raise InputWavError("input_too_large")
    if not data:
        raise InputWavError("input_wav_invalid")
    return data


def decode_wav_24k_bytes(data: bytes) -> Tuple[bytes, Dict[str, object]]:
    """Decode bounded WAV bytes as 24 kHz mono PCM16LE and validate length."""

    raw = bytes(data)
    if not raw:
        raise InputWavError("input_wav_invalid")
    try:
        with wave.open(io.BytesIO(raw), "rb") as wav_file:
            channels = wav_file.getnchannels()
            width = wav_file.getsampwidth()
            rate = wav_file.getframerate()
            comptype = wav_file.getcomptype()
            declared_frames = wav_file.getnframes()
            if comptype != "NONE":
                raise InputWavError("input_format_invalid")
            if channels != 1 or width != 2 or rate != INPUT_SAMPLE_RATE:
                raise InputWavError("input_format_invalid")
            if declared_frames <= 0 or declared_frames * 2 > len(raw):
                raise InputWavError("input_wav_invalid")
            pcm = wav_file.readframes(declared_frames)
    except InputWavError:
        raise
    except (wave.Error, EOFError, OSError, ValueError):
        raise InputWavError("input_wav_invalid") from None
    if len(pcm) != declared_frames * 2:
        raise InputWavError("input_wav_invalid")
    if declared_frames % 3 != 0:
        raise InputWavError("input_length_invalid")
    info = {
        "sample_rate": INPUT_SAMPLE_RATE,
        "channels": 1,
        "sample_width": 2,
        "encoding": "PCM16LE",
        "frames": declared_frames,
        "duration_ms": round(declared_frames * 1000.0 / INPUT_SAMPLE_RATE, 3),
        "bytes": len(pcm),
    }
    return pcm, info


def _resample_coefficients(
    cutoff_hz: float, taps_per_side: int, input_sample_rate: int
) -> Dict[float, List[float]]:
    fc = float(cutoff_hz) / float(input_sample_rate)
    phases: Dict[float, List[float]] = {}
    for frac in (0.0, 0.5):
        values: List[float] = []
        for k in range(-taps_per_side, taps_per_side + 1):
            tau = k - frac
            if abs(tau) >= taps_per_side:
                values.append(0.0)
                continue
            if tau == 0.0:
                ideal = 2.0 * fc
            else:
                ideal = math.sin(2.0 * math.pi * fc * tau) / (math.pi * tau)
            window = 0.5 * (1.0 + math.cos(math.pi * tau / taps_per_side))
            values.append(ideal * window)
        total = sum(values)
        if total == 0.0:
            raise ValueError("invalid lowpass coefficients")
        phases[frac] = [value / total for value in values]
    return phases


def resample_24k_to_16k(
    pcm24: bytes,
    *,
    cutoff_hz: float = LOWPASS_CUTOFF_HZ,
    taps_per_side: int = RESAMPLER_TAPS_PER_SIDE,
) -> bytes:
    """Anti-aliasing lowpass + exact 2/3 polyphase resample 24k -> 16k PCM16LE.

    Input length must contain whole PCM16LE samples and a multiple of 3 frames
    so output frames are exactly input_frames*2/3 (duration preserved).
    """

    if not isinstance(pcm24, (bytes, bytearray, memoryview)):
        raise TypeError("pcm24 must be bytes-like")
    raw = bytes(pcm24)
    if len(raw) % 2 != 0:
        raise InputWavError("input_length_invalid")
    frames = len(raw) // 2
    if frames == 0 or frames % 3 != 0:
        raise InputWavError("input_length_invalid")
    if (
        not isinstance(taps_per_side, int)
        or isinstance(taps_per_side, bool)
        or taps_per_side <= 0
    ):
        raise ValueError("taps_per_side must be a positive integer")
    if not isinstance(cutoff_hz, (int, float)) or isinstance(cutoff_hz, bool):
        raise ValueError("cutoff_hz must be positive and below output Nyquist")
    cutoff = float(cutoff_hz)
    if not math.isfinite(cutoff) or cutoff <= 0.0 or cutoff >= ASR_SAMPLE_RATE / 2.0:
        raise ValueError("cutoff_hz must be below output Nyquist 8000 Hz")
    samples = struct.unpack("<%dh" % frames, raw)
    phases = _resample_coefficients(cutoff, taps_per_side, INPUT_SAMPLE_RATE)
    out_frames = (frames // 3) * 2
    out = bytearray()
    for n in range(out_frames):
        frac = 0.5 if n % 2 else 0.0
        m = (3 * n) // 2
        if n % 2:
            m = (3 * n - 1) // 2
        coefficients = phases[frac]
        total = 0.0
        for index, coefficient in enumerate(coefficients):
            if coefficient == 0.0:
                continue
            source_index = m + index - taps_per_side
            if 0 <= source_index < frames:
                total += samples[source_index] * coefficient
        value = int(round(total))
        if value > 32767:
            value = 32767
        elif value < -32768:
            value = -32768
        out.extend(struct.pack("<h", value))
    return bytes(out)


def _verify_live_input_bytes(data: bytes) -> None:
    """Strict live allowlist: fixed literal hashes, no override parameter."""

    digest = hashlib.sha256(data).hexdigest()
    if digest not in (
        "38e3d7f9bfa3a3001fa5cfeb379e0cf82da7139cb9b42e37fe5ce8728526c888",
        "421e037a2f7a2565f40299cdfcb9152a873cc15ad141948d055878e56dc57a10",
    ):
        raise InputWavError("input_not_allowed")


def load_input_wav(
    input_wav: Optional[str | os.PathLike[str]],
    *,
    mode: str,
    max_bytes: int = MAX_INPUT_WAV_BYTES,
) -> InputData:
    if mode not in ("offline", "live"):
        raise ValueError("mode must be offline or live")
    if not isinstance(max_bytes, int) or isinstance(max_bytes, bool) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if input_wav is None:
        if mode == "live":
            raise InputWavError("input_missing")
        data = build_builtin_wav_bytes()
        source = "builtin_synthetic"
        approved: Optional[bool] = None
    else:
        data = read_bounded_input_bytes(input_wav, max_bytes=max_bytes)
        source = "explicit_wav"
        if mode == "live":
            _verify_live_input_bytes(data)
            approved = True
        else:
            approved = None
    pcm24, input_info = decode_wav_24k_bytes(data)
    pcm16 = resample_24k_to_16k(pcm24)
    expected_frames = (len(pcm24) // 2) * 2 // 3
    actual_frames = len(pcm16) // 2
    if actual_frames != expected_frames or len(pcm16) != expected_frames * 2:
        raise InputWavError("input_length_invalid")
    converted_info: Dict[str, object] = {
        "sample_rate": ASR_SAMPLE_RATE,
        "channels": 1,
        "sample_width": 2,
        "encoding": "PCM16LE",
        "frames": actual_frames,
        "duration_ms": round(actual_frames * 1000.0 / ASR_SAMPLE_RATE, 3),
        "bytes": len(pcm16),
        "expected_frames": expected_frames,
        "length_matches": True,
    }
    return InputData(
        source=source,
        approved_known_sample=approved,
        input_info=input_info,
        converted_info=converted_info,
        pcm16=pcm16,
    )


# ---------------------------------------------------------------------- text comparison


def normalize_text(text: str) -> str:
    """NFKC + casefold, ignore whitespace and Unicode punctuation/separators/controls."""

    if not isinstance(text, str):
        raise TypeError("text must be a string")
    normalized = unicodedata.normalize("NFKC", text)
    out: List[str] = []
    for char in normalized:
        if char.isspace():
            continue
        category = unicodedata.category(char)
        if category.startswith(("P", "Z", "C")):
            continue
        out.append(char.casefold())
    return "".join(out)


def char_edit_distance(left: str, right: str) -> int:
    """Unicode code-point Levenshtein distance (O(min(n,m)) memory)."""

    if left == right:
        return 0
    if len(left) < len(right):
        left, right = right, left
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, 1):
        current = [i]
        for j, right_char in enumerate(right, 1):
            cost = 0 if left_char == right_char else 1
            current.append(
                min(
                    previous[j] + 1,
                    current[j - 1] + 1,
                    previous[j - 1] + cost,
                )
            )
        previous = current
    return previous[-1]


def compare_transcript(
    final_text: str, reference_text: str = REFERENCE_TEXT
) -> Dict[str, object]:
    normalized_final = normalize_text(final_text)
    normalized_reference = normalize_text(reference_text)
    distance = char_edit_distance(normalized_final, normalized_reference)
    ref_len = len(normalized_reference)
    if ref_len > 0:
        cer = distance / ref_len
    else:
        cer = 0.0 if not normalized_final else 1.0
    return {
        "reference_text": reference_text,
        "final_transcript": final_text,
        "normalized_reference": normalized_reference,
        "normalized_final": normalized_final,
        "normalization": (
            "Unicode NFKC + casefold; ignore whitespace and Unicode "
            "punctuation/separator/control characters (P*/Z*/C*)"
        ),
        "edit_distance": distance,
        "reference_length": ref_len,
        "final_length": len(normalized_final),
        "cer": round(cer, 6),
        "exact_match": distance == 0 and normalized_final == normalized_reference,
        "comparable": bool(ref_len > 0),
    }


_REDACTED_TRANSCRIPT = "[redacted]"
_MAX_REPORT_TRANSCRIPT_CHARS = 32
_MAX_REPORT_NORMALIZED_CHARS = len(normalize_text(REFERENCE_TEXT))
_KNOWN_SAMPLE_VOCAB = frozenset(normalize_text(REFERENCE_TEXT))


def _safe_report_transcript(text: object) -> Tuple[bool, Optional[str]]:
    """Only bounded Chinese text from the known synthetic sample vocabulary is
    echoable in reports; credentials/identifiers/overlong/other text is redacted."""

    if not isinstance(text, str):
        return False, "non_string_transcript"
    if len(text) > _MAX_REPORT_TRANSCRIPT_CHARS:
        return False, "transcript_too_long"
    normalized = normalize_text(text)
    for ch in normalized:
        if ch not in _KNOWN_SAMPLE_VOCAB:
            return False, "unapproved_transcript_content"
    if len(normalized) > _MAX_REPORT_NORMALIZED_CHARS:
        return False, "transcript_too_long"
    for ch in text:
        if ch in _KNOWN_SAMPLE_VOCAB or ch.isspace():
            continue
        if unicodedata.category(ch).startswith("P"):
            continue
        normalized_ch = normalize_text(ch)
        if len(normalized_ch) == 1 and normalized_ch in _KNOWN_SAMPLE_VOCAB:
            continue
        return False, "unapproved_transcript_content"
    return True, None


def build_report_text_comparison(final_text: str) -> Dict[str, object]:
    comparison = compare_transcript(final_text, REFERENCE_TEXT)
    safe, reason = _safe_report_transcript(final_text)
    comparison["transcript_redacted"] = not safe
    comparison["redaction_reason"] = reason
    if not safe:
        comparison["final_transcript"] = _REDACTED_TRANSCRIPT
        comparison["normalized_final"] = _REDACTED_TRANSCRIPT
    return comparison


def _failure_record(
    *,
    stage: str,
    error_code: str,
    engine_error_code: Optional[str] = None,
    category: Optional[str] = None,
    http_status: Optional[int] = None,
    exception_type: Optional[str] = None,
) -> Dict[str, object]:
    return {
        "stage": stage,
        "error_code": error_code,
        "category": category,
        "http_status": http_status,
        "engine_error_code": engine_error_code,
        "exception_type": exception_type,
    }


# ---------------------------------------------------------------------- observation / wrapper


class ProbeRecorder:
    def __init__(self, clock: Callable[[], float], start_wall: float) -> None:
        self.clock = clock
        self.start_wall = start_wall
        self.phase = "idle"
        self.connection_attempted = False
        self.connection_establishment_ms: Optional[float] = None
        self.connection_failed = False
        self.connection_error_type: Optional[str] = None
        self.connection_failure_code: Optional[str] = None
        self.connection_failure_category: Optional[str] = None
        self.connection_failure_http_status: Optional[int] = None
        self.cleanup_error_codes: List[str] = []
        self.transport_open_calls = 0
        self.transport_send_calls = 0
        self.transport_send_bytes = 0
        self.transport_end_calls = 0
        self.transport_end_wall_ms: Optional[float] = None
        self.transport_poll_calls = 0
        self.transport_poll_calls_during_send = 0
        self.transport_cancel_calls = 0
        self.transport_cancel_code: Optional[str] = None
        self.transport_close_calls = 0
        self.handshake = {
            "websocket_connected": False,
            "session_created": False,
            "session_updated": False,
            "commit_sent": False,
            "session_finish_sent": False,
            "session_finished": False,
            "websocket_closed": False,
        }
        self.handshake_times_ms: Dict[str, float] = {}
        self.server_event_order: List[str] = []
        self.server_event_counts: Dict[str, int] = {}
        self.server_event_facts_first_seen: Dict[str, Dict[str, object]] = {}
        self.server_event_first_times_ms: Dict[str, float] = {}
        self.client_event_order: List[str] = []
        self.client_event_counts: Dict[str, int] = {}
        self.protocol_abort_code: Optional[str] = None
        self.protocol_cancel_code: Optional[str] = None
        self.partial_count = 0
        self.first_partial_dispatch_wall_ms: Optional[float] = None
        self.terminal_results: List[AsrResult] = []
        self.completed_final_count = 0
        self.failed_count = 0
        self.final_dispatch_wall_ms: Optional[float] = None
        self.terminal_dispatch_wall_ms: Optional[float] = None

    def now_rel_ms(self) -> float:
        return (self.clock() - self.start_wall) * 1000.0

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
            now = self.now_rel_ms()
            if name not in self.server_event_first_times_ms:
                self.server_event_first_times_ms[name] = now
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
        if kind == "connection_error":
            safe_code, safe_category, safe_status = _normalize_connection_fields(
                event.get("code"), event.get("category"), event.get("http_status")
            )
            if self.connection_failure_code is None:
                self.connection_failure_code = safe_code
                self.connection_failure_category = safe_category
                self.connection_failure_http_status = safe_status
            return
        if kind == "cleanup_error":
            code = event.get("code")
            safe_code = (
                code
                if isinstance(code, str) and _SAFE_TOKEN_RE.fullmatch(code)
                else "other"
            )
            self.cleanup_error_codes.append(safe_code)
            return
        if kind == "abort":
            code = event.get("code")
            if self.protocol_abort_code is None:
                self.protocol_abort_code = (
                    code
                    if isinstance(code, str) and _SAFE_TOKEN_RE.fullmatch(code)
                    else "other"
                )
            return
        if kind == "cancel":
            reason = event.get("reason")
            if self.protocol_cancel_code is None:
                self.protocol_cancel_code = (
                    reason
                    if isinstance(reason, str) and _SAFE_TOKEN_RE.fullmatch(reason)
                    else "other"
                )
            return

    def record_open(
        self, elapsed_ms: float, *, failed: bool, error_type: Optional[str]
    ) -> None:
        self.connection_attempted = True
        self.transport_open_calls += 1
        self.connection_establishment_ms = elapsed_ms
        self.connection_failed = failed
        self.connection_error_type = error_type if failed else None
        if failed and self.connection_failure_code is None:
            self.record_connection_failure("connection_error", "connection_error", None)

    def record_connection_failure(
        self, code: str, category: str, http_status: Optional[int]
    ) -> None:
        safe_code, safe_category, safe_status = _normalize_connection_fields(
            code, category, http_status
        )
        if self.connection_failure_code is None:
            self.connection_failure_code = safe_code
            self.connection_failure_category = safe_category
            self.connection_failure_http_status = safe_status

    def record_cleanup_error(self, code: str) -> None:
        safe_code = (
            code if isinstance(code, str) and _SAFE_TOKEN_RE.fullmatch(code) else "other"
        )
        self.cleanup_error_codes.append(safe_code)

    def record_send_audio(self, nbytes: int) -> None:
        self.transport_send_calls += 1
        self.transport_send_bytes += max(0, int(nbytes))

    def record_end_audio(self) -> None:
        self.transport_end_calls += 1
        self.transport_end_wall_ms = self.now_rel_ms()

    def record_poll(self) -> None:
        self.transport_poll_calls += 1
        if self.phase == "send":
            self.transport_poll_calls_during_send += 1

    def record_cancel(self, reason: str) -> None:
        self.transport_cancel_calls += 1
        if self.transport_cancel_code is None:
            self.transport_cancel_code = _safe_label(reason) or "other"

    def record_close(self) -> None:
        self.transport_close_calls += 1

    def record_result(self, result: AsrResult) -> None:
        now = self.now_rel_ms()
        if result.state == "partial" and not result.terminal:
            self.partial_count += 1
            if self.first_partial_dispatch_wall_ms is None:
                self.first_partial_dispatch_wall_ms = now
            return
        if result.terminal:
            self.terminal_results.append(result)
            self.terminal_dispatch_wall_ms = now
            if result.state == "completed" and result.is_final:
                self.completed_final_count += 1
                self.final_dispatch_wall_ms = now
            elif result.state == "failed":
                self.failed_count += 1


class ObservingAsrTransport(StreamingAsrTransport):
    """Thin delegation wrapper; records timings/counts, not a second adapter."""

    def __init__(self, inner: StreamingAsrTransport, recorder: ProbeRecorder) -> None:
        self.inner = inner
        self._recorder = recorder
        self.accepts_call_credential = bool(
            getattr(inner, "accepts_call_credential", False)
        )

    def open(
        self,
        request: AsrRequest,
        emit: Callable[[AsrTransportEvent], None],
        *,
        credential: Optional[str] = None,
    ) -> None:
        started = self._recorder.clock()
        self._recorder.connection_attempted = True
        try:
            if credential is not None:
                self.inner.open(request, emit, credential=credential)
            else:
                self.inner.open(request, emit)
        except Exception as exc:
            elapsed = (self._recorder.clock() - started) * 1000.0
            self._recorder.record_open(elapsed, failed=True, error_type=None)
            raise
        elapsed = (self._recorder.clock() - started) * 1000.0
        self._recorder.record_open(elapsed, failed=False, error_type=None)

    def send_audio(self, recognition_generation: int, pcm: bytes) -> None:
        self._recorder.record_send_audio(
            len(pcm) if isinstance(pcm, (bytes, bytearray, memoryview)) else 0
        )
        self.inner.send_audio(recognition_generation, pcm)

    def end_audio(self, recognition_generation: int) -> None:
        self._recorder.record_end_audio()
        self.inner.end_audio(recognition_generation)

    def poll(self) -> None:
        self._recorder.record_poll()
        self.inner.poll()

    def cancel(self, recognition_generation: int, reason: str) -> None:
        self._recorder.record_cancel(reason)
        self.inner.cancel(recognition_generation, reason)

    def close(self) -> None:
        self._recorder.record_close()
        try:
            self.inner.close()
        except Exception:
            self._recorder.record_cleanup_error("transport_close_failed")


class ProbeTimeoutError(RuntimeError):
    pass


class ProbeConfigError(RuntimeError):
    pass


def _validate_fixed_config(transport: object) -> None:
    if not isinstance(transport, DashScopeAsrRealtimeTransport):
        raise ProbeConfigError("transport must be DashScopeAsrRealtimeTransport")
    if (
        DASHSCOPE_ASR_SERVICE != FIXED_SERVICE
        or DASHSCOPE_ASR_MODEL != FIXED_MODEL
        or DASHSCOPE_ASR_REALTIME_URL != FIXED_ENDPOINT
        or DASHSCOPE_ASR_SAMPLE_RATE != ASR_SAMPLE_RATE
        or DASHSCOPE_ASR_LANGUAGE != FIXED_LANGUAGE
        or DASHSCOPE_ASR_INPUT_AUDIO_FORMAT != FIXED_INPUT_FORMAT
    ):
        raise ProbeConfigError("DashScope ASR fixed constants changed")
    if (
        transport.model != FIXED_MODEL
        or transport.endpoint != FIXED_ENDPOINT
        or transport.service != FIXED_SERVICE
        or transport.sample_rate != ASR_SAMPLE_RATE
        or transport.language != FIXED_LANGUAGE
        or transport.enabled is not True
    ):
        raise ProbeConfigError("transport configuration is not the fixed enabled ASR config")
    if (
        PROBE_PCM_FORMAT.sample_rate != ASR_SAMPLE_RATE
        or PROBE_PCM_FORMAT.channels != 1
        or PROBE_PCM_FORMAT.sample_width != 2
        or PROBE_PCM_FORMAT.frame_size != 2
    ):
        raise ProbeConfigError("probe PCM format must be 16 kHz mono PCM16LE")


# ---------------------------------------------------------------------- offline fake server


class _OfflineAsrWebSocket:
    """Deterministic offline server double for the existing ASR adapter."""

    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self.incoming: Deque[str] = deque()
        self.closed = False
        self.peer_closed = False
        self.close_calls: List[Tuple[int, str]] = []
        self.sent_events: List[Dict[str, object]] = []
        self.sent_types: List[str] = []
        self.append_pcm = bytearray()
        self.commit_count = 0
        self.finish_count = 0
        self._precommit_preview_sent = False
        self._event_counter = 0
        self.push(
            {
                "event_id": f"{_OFFLINE_SENTINEL_ID}_evt_created",
                "type": "session.created",
                "session": {
                    "id": _OFFLINE_SENTINEL_ID,
                    "object": "realtime.session",
                    "model": FIXED_MODEL,
                    "input_audio_format": FIXED_INPUT_FORMAT,
                    "sample_rate": ASR_SAMPLE_RATE,
                    "turn_detection": None,
                    "input_audio_transcription": {"language": FIXED_LANGUAGE},
                },
            }
        )

    def push(self, item: object) -> None:
        if isinstance(item, str):
            self.incoming.append(item)
        else:
            self.incoming.append(
                json.dumps(item, ensure_ascii=False, separators=(",", ":"))
            )

    def _next_event_id(self) -> str:
        self._event_counter += 1
        return f"{_OFFLINE_SENTINEL_ID}_evt_{self._event_counter}"

    def _push_session_updated(self) -> None:
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "session.updated",
                "session": {
                    "id": _OFFLINE_SENTINEL_ID,
                    "object": "realtime.session",
                    "model": FIXED_MODEL,
                    "input_audio_format": FIXED_INPUT_FORMAT,
                    "sample_rate": ASR_SAMPLE_RATE,
                    "turn_detection": None,
                    "input_audio_transcription": {"language": FIXED_LANGUAGE},
                },
            }
        )

    def _item_id(self) -> str:
        return f"{_OFFLINE_SENTINEL_ID}_item"

    def _push_committed(self) -> None:
        item_id = self._item_id()
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "input_audio_buffer.committed",
                "item_id": item_id,
            }
        )
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "conversation.item.created",
                "item": {
                    "id": item_id,
                    "object": "realtime.item",
                    "type": "message",
                },
            }
        )

    def _push_preview(self, text: str, stash: str) -> None:
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "conversation.item.input_audio_transcription.text",
                "item_id": self._item_id(),
                "content_index": 0,
                "text": text,
                "stash": stash,
            }
        )

    def _push_previews(self) -> None:
        self._push_preview("你好，", "今天")
        self._push_preview("你好，今天", "阳光很好。")
        self._push_preview("你好，今天阳光很好。", "我们出发吧。")

    def _push_completed(self, transcript: str) -> None:
        self.push(
            {
                "event_id": self._next_event_id(),
                "type": "conversation.item.input_audio_transcription.completed",
                "item_id": self._item_id(),
                "content_index": 0,
                "transcript": transcript,
            }
        )

    def send_text(self, text: str) -> None:
        if self.closed:
            raise RuntimeError("offline websocket closed")
        try:
            payload = json.loads(text)
        except Exception:
            raise RuntimeError("invalid client payload") from None
        if not isinstance(payload, dict):
            raise RuntimeError("invalid client payload")
        self.sent_events.append(payload)
        etype = payload.get("type")
        if isinstance(etype, str):
            self.sent_types.append(etype)
        if etype == "session.update":
            self._push_session_updated()
        elif etype == "input_audio_buffer.append":
            audio = payload.get("audio")
            if not isinstance(audio, str):
                raise RuntimeError("invalid append payload")
            try:
                chunk = base64.b64decode(audio, validate=True)
            except Exception:
                raise RuntimeError("invalid base64 audio") from None
            self.append_pcm.extend(chunk)
            if self.scenario == "precommit_partial" and not self._precommit_preview_sent:
                self._precommit_preview_sent = True
                self._push_preview("你好", "")
        elif etype == "input_audio_buffer.commit":
            self.commit_count += 1
            self._queue_commit_scenario()
        elif etype == "session.finish":
            self.finish_count += 1
            if self.scenario in (
                "normal",
                "text_mismatch",
                "partial_only",
                "empty_final",
                "precommit_partial",
            ):
                self.push(
                    {
                        "event_id": self._next_event_id(),
                        "type": "session.finished",
                    }
                )
        else:
            raise RuntimeError("unexpected client event")

    def _queue_commit_scenario(self) -> None:
        scenario = self.scenario
        self._push_committed()
        if scenario in ("normal", "precommit_partial"):
            self._push_previews()
            self._push_completed(REFERENCE_TEXT)
            return
        if scenario == "text_mismatch":
            self._push_previews()
            self._push_completed("你好，今天阳光很好")
            return
        if scenario == "partial_only":
            self._push_previews()
            return
        if scenario == "empty_final":
            self._push_completed("   ")
            return
        if scenario == "no_finish":
            self._push_previews()
            self._push_completed(REFERENCE_TEXT)
            return
        if scenario == "timeout":
            self._push_preview("你好，", "今天")
            return
        if scenario == "error":
            self.push(
                {
                    "event_id": f"{_OFFLINE_SENTINEL_ID}_evt_error",
                    "type": "error",
                    "error": {
                        "code": _OFFLINE_SENTINEL_CODE,
                        "message": _OFFLINE_SENTINEL_MESSAGE,
                    },
                }
            )
            return
        if scenario == "disconnect":
            self._push_preview("你好，", "今天")
            self.peer_closed = True
            return
        if scenario == "late_events":
            self._push_previews()
            self._push_completed(REFERENCE_TEXT)
            self._push_preview("你好，今天阳光很好。", "我们出发吧。")
            return
        raise RuntimeError("unknown offline scenario")

    def recv_text(self, timeout: float = 0.0) -> Optional[str]:
        if self.incoming:
            return self.incoming.popleft()
        if self.peer_closed:
            raise WebSocketClosedError("offline peer closed")
        return None

    def close(self, code: int = 1000, reason: str = "") -> None:
        self.close_calls.append((code, reason))
        self.closed = True


class _OfflineAsrFactory:
    def __init__(self, scenario: str) -> None:
        self.scenario = scenario
        self.calls = 0
        self.websocket: Optional[_OfflineAsrWebSocket] = None

    def __call__(self, url: str, headers: Dict[str, str]) -> object:
        self.calls += 1
        if self.calls > 1:
            raise AssertionError("offline factory must be called once")
        self.websocket = _OfflineAsrWebSocket(self.scenario)
        return self.websocket


def _offline_builder(scenario: str) -> Callable[[ProbeRecorder, float], StreamingAsrTransport]:
    def build(recorder: ProbeRecorder, deadline: float) -> StreamingAsrTransport:
        factory = _OfflineAsrFactory(scenario)
        return DashScopeAsrRealtimeTransport(
            enabled=True,
            websocket_factory=factory,
            observer=recorder.observe_protocol,
        )

    return build


def _live_builder(
    clock: Callable[[], float], connect_timeout_seconds: float
) -> Callable[[ProbeRecorder, float], StreamingAsrTransport]:
    def build(recorder: ProbeRecorder, deadline: float) -> StreamingAsrTransport:
        def factory(url: str, headers: Dict[str, str]) -> object:
            remaining = deadline - clock()
            if remaining <= 0:
                raise TimeoutError("probe deadline expired before connect")
            timeout = max(0.05, min(float(connect_timeout_seconds), remaining))
            return StdlibWebSocket.connect(url, headers, timeout=timeout)

        return DashScopeAsrRealtimeTransport(
            enabled=True,
            websocket_factory=factory,
            observer=recorder.observe_protocol,
        )

    return build


# ---------------------------------------------------------------------- report building / validation


def _empty_connection_report() -> Dict[str, object]:
    return {
        "attempted": False,
        "established": False,
        "never_connected": False,
        "failed": False,
        "error_code": None,
        "category": None,
        "http_status": None,
        "websocket_cleanup_required": False,
        "websocket_closed": False,
        "cleanup_ok": True,
    }


def _build_connection_report(
    recorder: ProbeRecorder, cleanup: Dict[str, object]
) -> Dict[str, object]:
    attempted = bool(recorder.connection_attempted)
    established = bool(recorder.handshake.get("websocket_connected"))
    cleanup_errors = int(cleanup.get("cleanup_errors", 0))
    if not attempted:
        cleanup_ok = cleanup_errors == 0
    elif established:
        cleanup_ok = bool(
            cleanup.get("session_closed")
            and cleanup.get("transport_close_called")
            and cleanup.get("websocket_closed")
            and cleanup_errors == 0
        )
    else:
        cleanup_ok = bool(
            cleanup.get("session_closed")
            and cleanup.get("transport_close_called")
            and cleanup_errors == 0
        )
    return {
        "attempted": attempted,
        "established": established,
        "never_connected": bool(attempted and not established),
        "failed": bool(
            recorder.connection_failure_code is not None or recorder.connection_failed
        ),
        "error_code": recorder.connection_failure_code,
        "category": recorder.connection_failure_category,
        "http_status": recorder.connection_failure_http_status,
        "websocket_cleanup_required": established,
        "websocket_closed": bool(recorder.handshake.get("websocket_closed")),
        "cleanup_ok": cleanup_ok,
    }


def _build_protocol_report(recorder: ProbeRecorder) -> Dict[str, object]:
    return {
        "handshake": dict(recorder.handshake),
        "connection_error": {
            "code": recorder.connection_failure_code,
            "category": recorder.connection_failure_category,
            "http_status": recorder.connection_failure_http_status,
        },
        "handshake_times_ms": {
            state: _round_ms(value)
            for state, value in recorder.handshake_times_ms.items()
        },
        "server_event_order": list(recorder.server_event_order),
        "server_event_counts": dict(recorder.server_event_counts),
        "server_event_facts_first_seen": recorder.server_event_facts_first_seen,
        "server_event_first_times_ms": {
            name: _round_ms(value)
            for name, value in recorder.server_event_first_times_ms.items()
        },
        "client_event_order": list(recorder.client_event_order),
        "client_event_counts": dict(recorder.client_event_counts),
        "abort_code": recorder.protocol_abort_code,
        "cancel_code": recorder.protocol_cancel_code,
    }


def _build_timing_report(
    recorder: ProbeRecorder,
    *,
    flow_times: Dict[str, Optional[float]],
    start_wall: float,
    clock: Callable[[], float],
    timeout_seconds: float,
    connection_establishment_ms: Optional[float],
    open_turn_total_ms: Optional[float],
) -> Dict[str, object]:
    first_partial_server = recorder.server_event_first_times_ms.get(
        "conversation.item.input_audio_transcription.text"
    )
    first_partial_dispatch = recorder.first_partial_dispatch_wall_ms
    completed_server = recorder.server_event_first_times_ms.get(
        "conversation.item.input_audio_transcription.completed"
    )
    finished_server = recorder.server_event_first_times_ms.get("session.finished")
    final_dispatch = recorder.final_dispatch_wall_ms
    last_chunk = flow_times.get("last_chunk_submit_wall_ms")
    commit_call = flow_times.get("commit_call_wall_ms")
    first_chunk = flow_times.get("first_chunk_submit_wall_ms")
    total_ms = _round_ms((clock() - start_wall) * 1000.0)
    return {
        "wall_clock": "time.monotonic (real wall clock, ms relative to probe start unless noted)",
        "connection_establishment_ms": _round_ms(connection_establishment_ms),
        "open_call_total_ms": _round_ms(open_turn_total_ms),
        "first_chunk_submit_wall_ms": _round_ms(first_chunk),
        "last_chunk_submit_wall_ms": _round_ms(last_chunk),
        "commit_call_wall_ms": _round_ms(commit_call),
        "first_partial_server_event_wall_ms": _round_ms(first_partial_server),
        "first_partial_local_dispatch_wall_ms": _round_ms(first_partial_dispatch),
        "completed_server_event_wall_ms": _round_ms(completed_server),
        "session_finished_server_event_wall_ms": _round_ms(finished_server),
        "final_result_local_dispatch_wall_ms": _round_ms(final_dispatch),
        "startup_to_first_partial_server_event_ms": _round_ms(first_partial_server),
        "startup_to_first_partial_dispatch_ms": _round_ms(first_partial_dispatch),
        "first_partial_dispatch_delay_ms": (
            _round_ms(first_partial_dispatch - first_partial_server)
            if first_partial_dispatch is not None and first_partial_server is not None
            else None
        ),
        "send_pacing_span_ms": (
            _round_ms(last_chunk - first_chunk)
            if last_chunk is not None and first_chunk is not None
            else None
        ),
        "last_chunk_submit_to_completed_server_event_ms": (
            _round_ms(completed_server - last_chunk)
            if completed_server is not None and last_chunk is not None
            else None
        ),
        "last_chunk_submit_to_final_dispatch_ms": (
            _round_ms(final_dispatch - last_chunk)
            if final_dispatch is not None and last_chunk is not None
            else None
        ),
        "commit_call_to_final_dispatch_ms": (
            _round_ms(final_dispatch - commit_call)
            if final_dispatch is not None and commit_call is not None
            else None
        ),
        "session_finished_event_to_final_dispatch_ms": (
            _round_ms(final_dispatch - finished_server)
            if final_dispatch is not None and finished_server is not None
            else None
        ),
        "wall_total_ms": total_ms,
        "wall_timeout_seconds": timeout_seconds,
        "metric_definitions": {
            "connection_establishment_ms": "ObservingAsrTransport.open duration = WebSocket connect + adapter open setup, wall clock",
            "open_call_total_ms": "AsrSession.open_utterance call duration including transport.open and queue admission",
            "first_partial_server_event_wall_ms": "monotonic time when adapter poll observed the first server transcription.text event",
            "first_partial_local_dispatch_wall_ms": "monotonic time when AsrSession delivered the corresponding partial result callback locally",
            "completed_server_event_wall_ms": "monotonic time when adapter poll observed transcription.completed (final text stored; callback deferred)",
            "session_finished_server_event_wall_ms": "monotonic time when adapter poll observed session.finished and closed the socket",
            "final_result_local_dispatch_wall_ms": "monotonic time when AsrSession delivered the unique completed final result after session.finished",
            "last_chunk_submit_wall_ms": "monotonic time when the final PCM chunk was submitted to AsrSession.send_audio_chunk",
            "commit_call_wall_ms": "monotonic time when AsrSession.end_utterance_audio was called (commit + session.finish sent)",
            "note": "Server event times are local monotonic observation times during adapter.poll, not server-side timestamps; local dispatch can occur later.",
        },
    }


def _safe_terminal_brief(result: AsrResult) -> Dict[str, object]:
    return {
        "state": result.state if isinstance(result.state, str) else "other",
        "terminal": bool(result.terminal),
        "is_final": bool(result.is_final),
        "reason": _safe_reason(result.reason),
        "error_code": _error_code_category(result.error_code),
        "start_sample": result.start_sample if _is_strict_int(result.start_sample) else None,
        "end_sample": result.end_sample if _is_strict_int(result.end_sample) else None,
        "start_ms": round(result.start_ms, 3) if isinstance(result.start_ms, (int, float)) else None,
        "end_ms": round(result.end_ms, 3) if isinstance(result.end_ms, (int, float)) else None,
    }


def _build_results_report(recorder: ProbeRecorder, diagnostics: Optional[AsrDiagnostics]) -> Dict[str, object]:
    terminal_brief = [_safe_terminal_brief(r) for r in recorder.terminal_results]
    return {
        "partial_count": recorder.partial_count,
        "completed_final_count": recorder.completed_final_count,
        "failed_result_count": recorder.failed_count,
        "terminal_result_count": len(recorder.terminal_results),
        "terminal_states": [b["state"] for b in terminal_brief],
        "unique_terminal": len(terminal_brief) == 1,
        "terminal_results": terminal_brief,
        "diagnostics": {
            "closed": bool(diagnostics.closed) if diagnostics is not None else False,
            "pending_utterances": diagnostics.pending_utterances if diagnostics is not None else 0,
            "active_generation_count": len(diagnostics.active_generations) if diagnostics is not None else 0,
            "results_emitted": diagnostics.results_emitted if diagnostics is not None else 0,
            "terminal_results": diagnostics.terminal_results if diagnostics is not None else 0,
            "dropped_events": diagnostics.dropped_events if diagnostics is not None else 0,
            "callback_errors": diagnostics.callback_errors if diagnostics is not None else 0,
        },
    }


def validate_probe_evidence(
    *,
    failure: Optional[Dict[str, object]],
    input_data: Optional[InputData],
    probe_attempted: bool,
    recorder: ProbeRecorder,
    flow: Dict[str, object],
    audio_transport: Dict[str, object],
    results_report: Dict[str, object],
    protocol: Dict[str, object],
    diagnostics: Optional[AsrDiagnostics],
    cleanup: Dict[str, object],
    connection: Dict[str, object],
    text_comparison: Optional[Dict[str, object]],
) -> Tuple[List[str], List[str]]:
    errors: List[str] = []
    warnings: List[str] = []
    if not probe_attempted:
        if failure is not None:
            errors.append(str(failure.get("error_code", "probe_exception")))
        elif input_data is None:
            errors.append("input_missing")
        return errors, warnings

    cleanup_errors_found: List[str] = []
    if not cleanup.get("session_closed"):
        cleanup_errors_found.append("cleanup_session_not_closed")
    if not cleanup.get("transport_close_called"):
        cleanup_errors_found.append("cleanup_transport_not_closed")
    if bool(connection.get("established")) and not cleanup.get("websocket_closed"):
        cleanup_errors_found.append("cleanup_websocket_not_closed")
    if int(cleanup.get("cleanup_errors", 0)) != 0:
        cleanup_errors_found.append("cleanup_error")

    # A failure before later stages were reached reports the primary cause only
    # (plus real cleanup issues); never synthesize cascade errors for stages
    # that were never attempted.
    if failure is not None:
        errors.append(str(failure.get("error_code", "probe_exception")))
        for code in cleanup_errors_found:
            if code not in errors:
                errors.append(code)
        return errors, warnings

    # Input / conversion evidence.
    if input_data is None:
        errors.append("input_missing")
    else:
        if input_data.input_info.get("frames", 0) <= 0:
            errors.append("input_frames_empty")
        if input_data.input_info.get("sample_rate") != INPUT_SAMPLE_RATE:
            errors.append("input_rate_not_24k")
        if (
            input_data.input_info.get("frames", 0) % 3 != 0
            or not input_data.converted_info.get("length_matches")
            or input_data.converted_info.get("frames")
            != int(input_data.input_info.get("frames", 0)) * 2 // 3
        ):
            errors.append("input_length_mismatch")
        if input_data.converted_info.get("sample_rate") != ASR_SAMPLE_RATE:
            errors.append("converted_rate_not_16k")
        if input_data.converted_info.get("bytes") != len(input_data.pcm16):
            errors.append("converted_bytes_mismatch")

    # Audio transport framing / send evidence.
    if not flow.get("open_called"):
        errors.append("asr_open_not_called")
    if recorder.transport_open_calls != 1:
        errors.append("open_call_count_not_one")
    if not flow.get("all_chunks_sent"):
        errors.append("audio_chunks_incomplete")
    planned_chunks = int(flow.get("planned_chunks", 0))
    sent_chunks = int(flow.get("chunks_sent", 0))
    if planned_chunks <= 0 or sent_chunks != planned_chunks:
        errors.append("audio_chunk_count_mismatch")
    if input_data is not None:
        if int(audio_transport.get("sent_bytes", 0)) != len(input_data.pcm16):
            errors.append("sent_audio_bytes_mismatch")
        if int(audio_transport.get("sent_frames", 0)) != input_data.converted_info.get("frames"):
            errors.append("sent_audio_frames_mismatch")
    if int(audio_transport.get("transport_send_audio_bytes", 0)) != int(
        audio_transport.get("sent_bytes", 0)
    ):
        errors.append("transport_send_audio_bytes_mismatch")
    if int(audio_transport.get("poll_calls_during_send", 0)) <= 0:
        errors.append("no_poll_during_audio_send")
    if not flow.get("commit_called") or not flow.get("end_audio_returned"):
        errors.append("end_audio_not_called_once")

    # Unique terminal result and final text.
    terminal_results = recorder.terminal_results
    if len(terminal_results) != 1:
        errors.append("terminal_result_not_unique")
    else:
        terminal = terminal_results[0]
        if terminal.state != "completed" or not terminal.terminal or not terminal.is_final:
            errors.append("terminal_result_not_completed")
        else:
            if not isinstance(terminal.text, str) or not normalize_text(terminal.text):
                errors.append("final_transcript_blank")
        if terminal.error_code is not None:
            errors.append("terminal_result_has_error_code")
    if recorder.completed_final_count != 1:
        errors.append("final_result_count_not_one")
    if recorder.failed_count != 0:
        errors.append("failed_result_observed")
    if diagnostics is not None:
        if not diagnostics.closed:
            errors.append("asr_session_not_closed")
        if diagnostics.pending_utterances != 0:
            errors.append("asr_pending_not_empty")
        if diagnostics.active_generations:
            errors.append("asr_active_generation_remains")
        if diagnostics.callback_errors != 0:
            errors.append("asr_callback_errors")
        if diagnostics.dropped_events != 0:
            warnings.append("asr_session_dropped_events")

    # Protocol handshake / message counts / ordering.
    handshake = protocol.get("handshake")
    if not isinstance(handshake, dict):
        errors.append("protocol_handshake_missing")
    else:
        for state in (
            "websocket_connected",
            "session_created",
            "session_updated",
            "commit_sent",
            "session_finish_sent",
            "session_finished",
            "websocket_closed",
        ):
            if not handshake.get(state):
                errors.append(f"handshake_{state}_missing")
    client_counts = protocol.get("client_event_counts")
    if not isinstance(client_counts, dict):
        errors.append("protocol_client_events_missing")
    else:
        if client_counts.get("session.update") != 1:
            errors.append("protocol_session_update_count_not_one")
        if client_counts.get("input_audio_buffer.commit") != 1:
            errors.append("protocol_commit_count_not_one")
        if client_counts.get("session.finish") != 1:
            errors.append("protocol_finish_count_not_one")
        if client_counts.get("input_audio_buffer.append") != sent_chunks:
            errors.append("protocol_append_count_mismatch")
    server_counts = protocol.get("server_event_counts")
    if not isinstance(server_counts, dict):
        errors.append("protocol_server_events_missing")
    else:
        if server_counts.get("session.created") != 1:
            errors.append("protocol_session_created_count_not_one")
        if server_counts.get("session.updated") != 1:
            errors.append("protocol_session_updated_count_not_one")
        if server_counts.get("conversation.item.input_audio_transcription.completed") != 1:
            errors.append("protocol_completed_count_not_one")
        if server_counts.get("session.finished") != 1:
            errors.append("protocol_session_finished_count_not_one")
        if server_counts.get("error", 0) != 0:
            errors.append("protocol_error_event_observed")
        if server_counts.get("<unexpected>", 0) != 0:
            errors.append("protocol_unexpected_event_observed")
    order = protocol.get("server_event_order")
    if isinstance(order, list):
        if (
            "conversation.item.input_audio_transcription.completed" in order
            and "session.finished" in order
        ):
            completed_index = order.index(
                "conversation.item.input_audio_transcription.completed"
            )
            finished_index = order.index("session.finished")
            if completed_index > finished_index:
                errors.append("protocol_finished_before_completed")
    if protocol.get("abort_code") is not None:
        errors.append("protocol_abort_observed")
    if protocol.get("cancel_code") is not None:
        errors.append("protocol_cancel_observed")

    # Final dispatch must follow the observed server end event.
    finished_time = recorder.server_event_first_times_ms.get("session.finished")
    final_time = recorder.final_dispatch_wall_ms
    if finished_time is not None and final_time is not None and final_time < finished_time:
        errors.append("final_dispatch_before_session_finished")
    if (
        recorder.first_partial_dispatch_wall_ms is not None
        and recorder.server_event_first_times_ms.get(
            "conversation.item.input_audio_transcription.text"
        )
        is not None
        and recorder.first_partial_dispatch_wall_ms
        < recorder.server_event_first_times_ms[
            "conversation.item.input_audio_transcription.text"
        ]
    ):
        errors.append("partial_dispatch_before_server_event")

    # Cleanup, only requiring WebSocket closure when a connection existed.
    for code in cleanup_errors_found:
        if code not in errors:
            errors.append(code)

    # Separate link success from text match.
    if text_comparison is not None:
        if text_comparison.get("transcript_redacted"):
            warnings.append("transcript_redacted")
        if not text_comparison.get("exact_match"):
            warnings.append("transcript_mismatch")
    return errors, warnings


# ---------------------------------------------------------------------- probe core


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
    return {
        "schema": "u-aetheria-v05-asr-probe/v1",
        "mode": mode,
        "offline_scenario": offline_scenario if mode == "offline" else None,
        "success": False,
        "link_success": False,
        "input": None,
        "config": _config_report(credential_source, timeout_seconds),
        "flow": _default_flow(),
        "timing": {
            "wall_clock": "time.monotonic (real wall clock, ms)",
            "wall_total_ms": _round_ms((clock() - start_wall) * 1000.0),
            "wall_timeout_seconds": float(timeout_seconds),
        },
        "connection": _empty_connection_report(),
        "protocol": _empty_protocol_report(),
        "audio_transport": _default_audio_transport(None, None),
        "results": _empty_results_report(),
        "text_match": None,
        "text_comparison": None,
        "validation": {
            "link_passed": False,
            "text_match": None,
            "errors": [error_code],
            "warnings": [],
        },
        "failure": _failure_record(stage="output", error_code=error_code),
        "cleanup": {
            "session_closed": False,
            "transport_close_called": False,
            "websocket_closed": False,
            "cleanup_errors": 0,
        },
        "report_written": False,
    }


def _config_report(credential_source: str, timeout_seconds: float) -> Dict[str, object]:
    return {
        "service": FIXED_SERVICE,
        "model": FIXED_MODEL,
        "endpoint": FIXED_ENDPOINT,
        "sample_rate": ASR_SAMPLE_RATE,
        "language": FIXED_LANGUAGE,
        "input_audio_format": FIXED_INPUT_FORMAT,
        "turn_detection": None,
        "mode": "manual",
        "automatic_retries": 0,
        "single_active_recognition": True,
        "max_active_recognitions": 1,
        "max_pending_utterances": 0,
        "engine_virtual_timeouts": "disabled; real wall-clock deadline",
        "wall_timeout_seconds": float(timeout_seconds),
        "credential_source": credential_source,
        "credential_value_recorded": False,
        "resampler": {
            "input_sample_rate": INPUT_SAMPLE_RATE,
            "output_sample_rate": ASR_SAMPLE_RATE,
            "ratio": "2/3",
            "lowpass_cutoff_hz": LOWPASS_CUTOFF_HZ,
            "window": "Hann",
            "taps_per_side": RESAMPLER_TAPS_PER_SIDE,
            "length_validation": "input_frames % 3 == 0; output_frames == input_frames * 2 / 3",
        },
        "reference_text_provided_to_asr": False,
    }


def _default_flow() -> Dict[str, object]:
    return {
        "open_called": False,
        "planned_chunks": 0,
        "chunks_sent": 0,
        "all_chunks_sent": False,
        "commit_called": False,
        "end_audio_returned": False,
        "poll_calls_during_send": 0,
        "automatic_retries": 0,
    }


def _empty_protocol_report() -> Dict[str, object]:
    return {
        "connection_error": {
            "code": None,
            "category": None,
            "http_status": None,
        },
        "handshake": {
            "websocket_connected": False,
            "session_created": False,
            "session_updated": False,
            "commit_sent": False,
            "session_finish_sent": False,
            "session_finished": False,
            "websocket_closed": False,
        },
        "handshake_times_ms": {},
        "server_event_order": [],
        "server_event_counts": {},
        "server_event_facts_first_seen": {},
        "server_event_first_times_ms": {},
        "client_event_order": [],
        "client_event_counts": {},
        "abort_code": None,
        "cancel_code": None,
    }


def _default_audio_transport(
    input_data: Optional[InputData], sent_bytes: Optional[int]
) -> Dict[str, object]:
    planned = 0
    if input_data is not None:
        planned = (len(input_data.pcm16) + (ASR_CHUNK_MS * ASR_SAMPLE_RATE // 1000 * 2) - 1) // (
            ASR_CHUNK_MS * ASR_SAMPLE_RATE // 1000 * 2
        )
    return {
        "clock": "time.monotonic (real wall clock pacing)",
        "chunk_ms": ASR_CHUNK_MS,
        "pacing": "send one chunk per chunk_ms wall schedule; poll while sending",
        "planned_chunks": planned,
        "sent_chunks": 0,
        "planned_frames": input_data.converted_info.get("frames") if input_data else 0,
        "sent_frames": 0,
        "sent_bytes": sent_bytes or 0,
        "transport_send_audio_calls": 0,
        "transport_send_audio_bytes": 0,
        "poll_calls_during_send": 0,
        "poll_calls_total": 0,
        "bytes_match": False,
    }


def _empty_results_report() -> Dict[str, object]:
    return {
        "partial_count": 0,
        "completed_final_count": 0,
        "failed_result_count": 0,
        "terminal_result_count": 0,
        "terminal_states": [],
        "unique_terminal": False,
        "terminal_results": [],
        "diagnostics": {
            "closed": False,
            "pending_utterances": 0,
            "active_generation_count": 0,
            "results_emitted": 0,
            "terminal_results": 0,
            "dropped_events": 0,
            "callback_errors": 0,
        },
    }


def run_probe(
    output_dir: str | os.PathLike[str],
    *,
    input_wav: Optional[str | os.PathLike[str]],
    mode: str,
    offline_scenario: Optional[str],
    credential_source: str,
    transport_builder: Callable[[ProbeRecorder, float], StreamingAsrTransport],
    credential: Optional[str],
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
        reservation = prepare_output_dir(
            output_path,
            protected_names=(PROBE_REPORT_NAME,),
            lock_name=PROBE_LOCK_NAME,
        )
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
            input_wav=input_wav,
            mode=mode,
            offline_scenario=offline_scenario,
            credential_source=credential_source,
            transport_builder=transport_builder,
            credential=credential,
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
    input_wav: Optional[str | os.PathLike[str]],
    mode: str,
    offline_scenario: Optional[str],
    credential_source: str,
    transport_builder: Callable[[ProbeRecorder, float], StreamingAsrTransport],
    credential: Optional[str],
    timeout_seconds: float,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
    poll_interval_seconds: float,
) -> Dict[str, object]:
    recorder = ProbeRecorder(clock, start_wall)
    input_data: Optional[InputData] = None
    transport: Optional[StreamingAsrTransport] = None
    wrapped: Optional[ObservingAsrTransport] = None
    session: Optional[AsrSession] = None
    failure: Optional[Dict[str, object]] = None
    probe_attempted = False
    stage = "input"
    cleanup_errors = 0
    flow: Dict[str, object] = _default_flow()
    flow_times: Dict[str, Optional[float]] = {
        "first_chunk_submit_wall_ms": None,
        "last_chunk_submit_wall_ms": None,
        "commit_call_wall_ms": None,
    }
    open_call_total_ms: Optional[float] = None
    sent_bytes = 0
    sent_frames = 0
    input_source = (
        "builtin_synthetic"
        if input_wav is None and mode == "offline"
        else ("explicit_wav" if input_wav is not None else "missing")
    )
    generation: Optional[int] = None

    def infer_stage(default_stage: str) -> str:
        if not recorder.handshake["websocket_connected"]:
            return "connect"
        if not recorder.handshake["session_updated"]:
            return "handshake"
        return default_stage

    def terminal_failure(default_stage: str, terminal: Optional[AsrResult]) -> Dict[str, object]:
        if recorder.connection_failure_code is not None:
            return _failure_record(
                stage="connect",
                error_code=recorder.connection_failure_code,
                category=recorder.connection_failure_category,
                http_status=recorder.connection_failure_http_status,
            )
        return _failure_record(
            stage=infer_stage(default_stage),
            error_code="engine_failed",
            engine_error_code=(
                _error_code_category(terminal.error_code) if terminal is not None else None
            )
            or "transport_error",
        )

    try:
        # 1. Input is read/hashed/decoded/converted before any transport/network.
        stage = "input"
        try:
            input_data = load_input_wav(input_wav, mode=mode)
        except InputWavError as exc:
            failure = _failure_record(stage="input", error_code=exc.code)

        # 2. Credential precheck (never read inside this function or adapter).
        if failure is None:
            stage = "credential"
            if (
                not isinstance(credential, str)
                or not credential.strip()
            ):
                failure = _failure_record(
                    stage="credential", error_code="credential_missing"
                )
            elif any(ch in credential for ch in "\r\n"):
                failure = _failure_record(
                    stage="credential", error_code="credential_invalid"
                )

        # 3. Build fixed adapter, validate configuration before opening network.
        if failure is None:
            stage = "config"
            transport = transport_builder(recorder, deadline)
            _validate_fixed_config(transport)
            wrapped = ObservingAsrTransport(transport, recorder)
            session = AsrSession(
                wrapped,
                PROBE_PCM_FORMAT,
                config=AsrConfig(
                    audio_chunk_ms=ASR_CHUNK_MS,
                    final_timeout_ms=None,
                    max_active_recognitions=1,
                    max_pending_utterances=0,
                ),
                on_result=recorder.record_result,
            )

        if failure is None and input_data is not None and session is not None:
            probe_attempted = True
            pcm16 = input_data.pcm16
            total_frames = len(pcm16) // 2
            chunk_bytes = (ASR_SAMPLE_RATE * ASR_CHUNK_MS // 1000) * 2
            chunks = [
                pcm16[offset : offset + chunk_bytes]
                for offset in range(0, len(pcm16), chunk_bytes)
            ]
            flow["planned_chunks"] = len(chunks)
            stage = "open"
            recorder.phase = "handshake"
            open_start = clock()
            try:
                generation = session.open_utterance(
                    turn_id=PROBE_TURN_ID,
                    utterance_id=PROBE_UTTERANCE_ID,
                    start_sample=0,
                    transport_credential=credential,
                )
                flow["open_called"] = True
            finally:
                open_call_total_ms = (clock() - open_start) * 1000.0

            if recorder.terminal_results and failure is None:
                failure = terminal_failure("open", recorder.terminal_results[0])

            # 4. Wait for session.updated before paced audio send.
            if failure is None and generation is not None:
                stage = "handshake"
                while not recorder.handshake["session_updated"]:
                    if clock() >= deadline:
                        raise ProbeTimeoutError("wall deadline")
                    if recorder.terminal_results:
                        break
                    session.poll_results()
                    if recorder.terminal_results:
                        break
                    if recorder.handshake["session_updated"]:
                        break
                    remaining = min(
                        float(poll_interval_seconds),
                        max(0.0, deadline - clock()),
                    )
                    if remaining > 0 and poll_interval_seconds > 0:
                        sleep(remaining)
                if recorder.terminal_results:
                    failure = terminal_failure("handshake", recorder.terminal_results[0])
                elif not recorder.handshake["session_updated"]:
                    raise ProbeTimeoutError("wall deadline before session.updated")

            # 5. Pace chunks in real wall time and poll while sending.
            if failure is None and generation is not None:
                stage = "send"
                recorder.phase = "send"
                send_start = clock()
                next_due = send_start
                for index, chunk in enumerate(chunks):
                    while True:
                        if clock() >= deadline:
                            raise ProbeTimeoutError("wall deadline during send")
                        if recorder.terminal_results:
                            break
                        now = clock()
                        if now >= next_due:
                            break
                        session.poll_results()
                        if recorder.terminal_results:
                            break
                        wait = min(
                            float(poll_interval_seconds),
                            max(0.0, next_due - clock()),
                            max(0.0, deadline - clock()),
                        )
                        if wait > 0 and poll_interval_seconds > 0:
                            sleep(wait)
                    if recorder.terminal_results:
                        break
                    if clock() >= deadline:
                        raise ProbeTimeoutError("wall deadline during send")
                    submit_wall = clock()
                    try:
                        accepted = session.send_audio_chunk(generation, chunk)
                    except Exception:
                        accepted = False
                    if accepted:
                        if flow_times["first_chunk_submit_wall_ms"] is None:
                            flow_times["first_chunk_submit_wall_ms"] = (
                                (submit_wall - start_wall) * 1000.0
                            )
                        flow_times["last_chunk_submit_wall_ms"] = (
                            (submit_wall - start_wall) * 1000.0
                        )
                        sent_bytes += len(chunk)
                        sent_frames += len(chunk) // 2
                        flow["chunks_sent"] = int(flow["chunks_sent"]) + 1
                    flow["poll_calls_during_send"] = (
                        recorder.transport_poll_calls_during_send
                    )
                    if not accepted:
                        break
                    # Poll immediately after each chunk as part of send phase.
                    session.poll_results()
                    if recorder.terminal_results:
                        break
                    next_due = send_start + (index + 1) * (ASR_CHUNK_MS / 1000.0)
                flow["poll_calls_during_send"] = (
                    recorder.transport_poll_calls_during_send
                )
                if recorder.terminal_results:
                    failure = terminal_failure("send", recorder.terminal_results[0])
                elif int(flow["chunks_sent"]) == len(chunks):
                    flow["all_chunks_sent"] = True

            # 6. Explicit commit + finish once; wait for unique final until deadline.
            if failure is None and generation is not None and flow["all_chunks_sent"]:
                stage = "end_audio"
                recorder.phase = "finalize"
                commit_wall = clock()
                flow_times["commit_call_wall_ms"] = (
                    (commit_wall - start_wall) * 1000.0
                )
                flow["commit_called"] = True
                try:
                    flow["end_audio_returned"] = bool(
                        session.end_utterance_audio(generation, end_sample=total_frames)
                    )
                except Exception:
                    flow["end_audio_returned"] = False
                if recorder.terminal_results:
                    failure = terminal_failure("finalize", recorder.terminal_results[0])
                elif not flow["end_audio_returned"] and not recorder.terminal_results:
                    raise ProbeTimeoutError("end_audio did not return successfully")

            if failure is None and probe_attempted:
                stage = "finalize"
                recorder.phase = "finalize"
                while not recorder.terminal_results:
                    if clock() >= deadline:
                        raise ProbeTimeoutError("wall deadline waiting for final")
                    session.poll_results()
                    if recorder.terminal_results:
                        break
                    remaining = min(
                        float(poll_interval_seconds),
                        max(0.0, deadline - clock()),
                    )
                    if remaining > 0 and poll_interval_seconds > 0:
                        sleep(remaining)
                if recorder.terminal_results:
                    terminal = recorder.terminal_results[0]
                    if not (terminal.state == "completed" and terminal.is_final):
                        failure = terminal_failure("finalize", terminal)
                elif failure is None:
                    raise ProbeTimeoutError("wall deadline waiting for final")
    except ProbeConfigError:
        failure = _failure_record(stage="config", error_code="config_mismatch")
    except ProbeTimeoutError:
        failure = _failure_record(
            stage=infer_stage(stage),
            error_code="wall_timeout",
            engine_error_code=(
                _error_code_category(recorder.terminal_results[0].error_code)
                if recorder.terminal_results
                else None
            ),
        )
    except Exception:
        failure = _failure_record(
            stage=infer_stage(stage),
            error_code="probe_exception",
            engine_error_code=(
                _error_code_category(recorder.terminal_results[0].error_code)
                if recorder.terminal_results
                else None
            ),
        )
    finally:
        recorder.phase = "cleanup"
        if session is not None:
            try:
                session.close()
            except Exception:
                cleanup_errors += 1
        elif wrapped is not None:
            try:
                wrapped.close()
            except Exception:
                cleanup_errors += 1
        elif transport is not None:
            try:
                transport.close()
                recorder.record_close()
            except Exception:
                cleanup_errors += 1

    diagnostics: Optional[AsrDiagnostics] = (
        session.diagnostics() if session is not None else None
    )
    cleanup_report = {
        "session_closed": bool(session.closed) if session is not None else False,
        "transport_close_called": recorder.transport_close_calls > 0,
        "websocket_closed": bool(recorder.handshake["websocket_closed"]),
        "cleanup_errors": cleanup_errors + len(recorder.cleanup_error_codes),
    }
    connection_report = _build_connection_report(recorder, cleanup_report)
    if failure is None and (
        int(cleanup_report["cleanup_errors"]) > 0
        or not bool(connection_report.get("cleanup_ok"))
    ):
        failure = _failure_record(stage="cleanup", error_code="cleanup_failed")
    protocol_report = _build_protocol_report(recorder)
    audio_transport = _default_audio_transport(input_data, sent_bytes)
    audio_transport.update(
        {
            "planned_chunks": int(flow["planned_chunks"]),
            "sent_chunks": int(flow["chunks_sent"]),
            "planned_frames": (
                input_data.converted_info.get("frames") if input_data else 0
            ),
            "sent_frames": sent_frames,
            "sent_bytes": sent_bytes,
            "transport_send_audio_calls": recorder.transport_send_calls,
            "transport_send_audio_bytes": recorder.transport_send_bytes,
            "poll_calls_during_send": recorder.transport_poll_calls_during_send,
            "poll_calls_total": recorder.transport_poll_calls,
            "bytes_match": bool(
                input_data is not None
                and sent_bytes == len(input_data.pcm16)
                and recorder.transport_send_bytes == sent_bytes
            ),
        }
    )
    flow["poll_calls_during_send"] = recorder.transport_poll_calls_during_send
    results_report = _build_results_report(recorder, diagnostics)
    timing_report = _build_timing_report(
        recorder,
        flow_times=flow_times,
        start_wall=start_wall,
        clock=clock,
        timeout_seconds=timeout_seconds,
        connection_establishment_ms=recorder.connection_establishment_ms,
        open_turn_total_ms=open_call_total_ms,
    )

    # Text comparison only from a unique completed final result; partial texts
    # are never stored in the report.
    text_comparison: Optional[Dict[str, object]] = None
    completed_terminal: Optional[AsrResult] = None
    for result in recorder.terminal_results:
        if result.state == "completed" and result.is_final:
            completed_terminal = result
            break
    if completed_terminal is not None and isinstance(completed_terminal.text, str):
        text_comparison = build_report_text_comparison(completed_terminal.text)

    validation_errors, warnings = validate_probe_evidence(
        failure=failure,
        input_data=input_data,
        probe_attempted=probe_attempted,
        recorder=recorder,
        flow=flow,
        audio_transport=audio_transport,
        results_report=results_report,
        protocol=protocol_report,
        diagnostics=diagnostics,
        cleanup=cleanup_report,
        connection=connection_report,
        text_comparison=text_comparison,
    )
    success = failure is None and not validation_errors
    if failure is None and validation_errors:
        failure = _failure_record(stage="validation", error_code="validation_failed")
    text_match = (
        bool(text_comparison["exact_match"]) if text_comparison is not None else None
    )
    if input_data is not None:
        input_report: Optional[Dict[str, object]] = {
            "source": input_data.source,
            "approved_known_sample": input_data.approved_known_sample,
            "allowlist_required": mode == "live",
            "wav": dict(input_data.input_info),
            "converted": dict(input_data.converted_info),
        }
    else:
        input_report = {
            "source": input_source,
            "approved_known_sample": None,
            "allowlist_required": mode == "live",
            "error_code": failure.get("error_code") if failure and failure.get("stage") == "input" else None,
        }

    report: Dict[str, object] = {
        "schema": "u-aetheria-v05-asr-probe/v1",
        "mode": mode,
        "offline_scenario": offline_scenario if mode == "offline" else None,
        "success": bool(success),
        "link_success": bool(success),
        "input": input_report,
        "config": _config_report(credential_source, timeout_seconds),
        "flow": flow,
        "timing": timing_report,
        "connection": connection_report,
        "protocol": protocol_report,
        "audio_transport": audio_transport,
        "results": results_report,
        "text_match": text_match,
        "text_comparison": text_comparison,
        "validation": {
            "link_passed": bool(success),
            "text_match": text_match,
            "errors": list(validation_errors),
            "warnings": list(warnings),
        },
        "failure": failure if not success else None,
        "cleanup": cleanup_report,
        "report_written": True,
    }

    report_path = output_path / PROBE_REPORT_NAME
    try:
        identity = atomic_write_json_exclusive(report_path, report)
        reservation.track_created(report_path, identity)
    except Exception as exc:
        report["report_written"] = False
        error_code = (
            exc.code if isinstance(exc, OutputPathError) else "output_write_failed"
        )
        report["success"] = False
        report["link_success"] = False
        report["text_match"] = None
        report["failure"] = _failure_record(
            stage="output", error_code=error_code
        )
        if isinstance(report.get("validation"), dict):
            report["validation"]["link_passed"] = False
            if "report_write_failed" not in report["validation"]["errors"]:
                report["validation"]["errors"].append("report_write_failed")
        return report
    return report


def run_offline_probe(
    output_dir: str | os.PathLike[str],
    *,
    input_wav: Optional[str | os.PathLike[str]] = None,
    scenario: str = "normal",
    timeout_seconds: float = 30.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval_seconds: float = 0.005,
) -> Dict[str, object]:
    if scenario not in OFFLINE_SCENARIOS:
        raise ValueError("unknown offline scenario")

    def builder(recorder: ProbeRecorder, deadline: float) -> StreamingAsrTransport:
        return _offline_builder(scenario)(recorder, deadline)

    return run_probe(
        output_dir,
        input_wav=input_wav,
        mode="offline",
        offline_scenario=scenario,
        credential_source="offline_synthetic",
        transport_builder=builder,
        credential=_OFFLINE_CREDENTIAL,
        timeout_seconds=timeout_seconds,
        connect_timeout_seconds=float(min(10.0, max(0.1, timeout_seconds))),
        clock=clock,
        sleep=sleep,
        poll_interval_seconds=poll_interval_seconds,
    )


def run_live_probe(
    output_dir: str | os.PathLike[str],
    *,
    input_wav: Optional[str | os.PathLike[str]] = None,
    credential: Optional[str] = None,
    timeout_seconds: float = 45.0,
    connect_timeout_seconds: float = 10.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    poll_interval_seconds: float = 0.005,
) -> Dict[str, object]:
    def builder(recorder: ProbeRecorder, deadline: float) -> StreamingAsrTransport:
        return _live_builder(clock, connect_timeout_seconds)(recorder, deadline)

    return run_probe(
        output_dir,
        input_wav=input_wav,
        mode="live",
        offline_scenario=None,
        credential_source="env:DASHSCOPE_API_KEY",
        transport_builder=builder,
        credential=credential,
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
    validation = (
        report.get("validation") if isinstance(report.get("validation"), dict) else {}
    )
    timing = report.get("timing") if isinstance(report.get("timing"), dict) else {}
    audio_transport = (
        report.get("audio_transport")
        if isinstance(report.get("audio_transport"), dict)
        else {}
    )
    text_comparison = (
        report.get("text_comparison")
        if isinstance(report.get("text_comparison"), dict)
        else None
    )
    print(
        f"mode={mode}"
        + (f" scenario={scenario}" if scenario else "")
        + f" success={'true' if success else 'false'} "
        f"text_match={report.get('text_match')} "
        f"cer={text_comparison.get('cer') if text_comparison else None}"
    )
    if not success:
        failure_line = (
            "failure_stage={stage} error_code={error_code} "
            "engine_error_code={engine_code}".format(
                stage=failure.get("stage", "-"),
                error_code=failure.get("error_code", "-"),
                engine_code=failure.get("engine_error_code") or "-",
            )
        )
        if failure.get("category"):
            failure_line += f" category={failure.get('category')}"
        if failure.get("http_status") is not None:
            failure_line += f" http_status={failure.get('http_status')}"
        print(failure_line)
    print(
        "connection_ms={connection} first_partial_server_ms={partial_s} "
        "first_partial_dispatch_ms={partial_d} last_chunk_to_final_ms={final} "
        "commit_to_final_ms={commit_final} wall_total_ms={wall}".format(
            connection=timing.get("connection_establishment_ms"),
            partial_s=timing.get("first_partial_server_event_wall_ms"),
            partial_d=timing.get("first_partial_local_dispatch_wall_ms"),
            final=timing.get("last_chunk_submit_to_final_dispatch_ms"),
            commit_final=timing.get("commit_call_to_final_dispatch_ms"),
            wall=timing.get("wall_total_ms"),
        )
    )
    print(
        "chunks={chunks}/{planned} sent_frames={frames} sent_bytes={bytes} "
        "partials={partials} finals={finals} terminal_states={states}".format(
            chunks=audio_transport.get("sent_chunks"),
            planned=audio_transport.get("planned_chunks"),
            frames=audio_transport.get("sent_frames"),
            bytes=audio_transport.get("sent_bytes"),
            partials=(report.get("results") or {}).get("partial_count"),
            finals=(report.get("results") or {}).get("completed_final_count"),
            states=(report.get("results") or {}).get("terminal_states"),
        )
    )
    validation_text = "passed" if validation.get("link_passed") else "failed"
    errors = validation.get("errors", [])
    error_text = ",".join(str(item) for item in errors[:6]) or "none"
    report_shown = (
        PROBE_REPORT_NAME if report.get("report_written") else "none"
    )
    print(
        "report={report} validation={validation} errors={errors}".format(
            report=report_shown,
            validation=validation_text,
            errors=error_text,
        )
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = SafeArgumentParser(
        description=(
            "V05 streaming ASR validation probe (default offline; explicit --live "
            "uses DASHSCOPE_API_KEY from the environment and fixed Beijing "
            "qwen3-asr-flash-realtime config; only two allowlisted V04 synthetic "
            "WAVs are accepted live)"
        )
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="explicit output directory for asr_probe_report.json",
    )
    parser.add_argument(
        "--input-wav",
        default=None,
        help="V04 24 kHz mono PCM16LE WAV input (required for --live; optional offline; offline default uses built-in synthetic WAV)",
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
        default=30.0,
        help="real wall-clock total deadline in seconds (default: 30)",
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
    if (
        not math.isfinite(args.connect_timeout_seconds)
        or args.connect_timeout_seconds <= 0
    ):
        parser.error("--connect-timeout-seconds must be a positive finite number")
    if args.live and args.scenario != "normal":
        parser.error("--scenario is offline-only and cannot be combined with --live")
    if args.live and (not isinstance(args.input_wav, str) or not args.input_wav.strip()):
        parser.error("--live requires --input-wav")
    try:
        if args.live:
            # Environment credential read is intentionally confined to this
            # explicit --live branch and injected via transport_credential.
            credential = os.environ.get("DASHSCOPE_API_KEY")
            report = run_live_probe(
                args.output_dir,
                input_wav=args.input_wav,
                credential=credential,
                timeout_seconds=args.timeout_seconds,
                connect_timeout_seconds=args.connect_timeout_seconds,
            )
        else:
            report = run_offline_probe(
                args.output_dir,
                input_wav=args.input_wav,
                scenario=args.scenario,
                timeout_seconds=args.timeout_seconds,
            )
    except Exception:
        print("probe_error=output_or_internal_failure")
        return 2
    _print_summary(report)
    return 0 if report.get("success") else 1


if __name__ == "__main__":
    sys.exit(main())
