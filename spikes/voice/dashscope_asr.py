"""Optional, explicitly-enabled DashScope Qwen-ASR-Realtime WebSocket adapter.

Fixed service/model/endpoint for V05 (BeiJing domain already accepted by V04):
  * endpoint: wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime
  * model:    qwen3-asr-flash-realtime
  * region:   cn-beijing
  * input:    16 kHz mono PCM16LE, Base64 in input_audio_buffer.append
  * manual mode: turn_detection=None, input_audio_transcription.language="zh"

Default is disabled (enabled=False): open() fails before any factory or network
call. Credentials are injected only into open(..., credential=...) and are used
for the Authorization header; they are never stored on the adapter, in requests,
receipts, observer events, logs, or error strings. Automated tests inject a
fake WebSocket factory; the live stdlib WSS/TLS path is not exercised offline.
V04's independent live run on 2026-12-16 exercised the shared StdlibWebSocket
transport once. On 2026-12-16 two V05 live attempts against the same Beijing
endpoint both failed during connection/handshake (independent CLI handshake
check confirmed HTTP 401 InvalidApiKey), with zero audio uploaded; real V05
CER/latency remain unverified. Failed handshakes are mapped in the observer to
only safe structured fields (code/category/http_status; raw exception text,
server bodies, headers, and URLs are never exposed).

Single active recognition: an adapter instance owns at most one WebSocket
recognition session at a time. When paired with V03 AsrSession, configure
``AsrConfig(max_active_recognitions=1, ...)`` (pending queue may still be
bounded via max_pending_utterances); a second concurrent open is rejected as
``a DashScope ASR recognition is already active``.

Manual-mode preview safety: transcription.text events received after
session.updated (even before the client commit) are emitted only as temporary
partial results; only a unique completed transcript followed by
session.finished can produce the final callback (after the socket closes).
completed before commit is rejected as "completed_before_commit"; blank
transcripts are not promoted to success by the probe (final_transcript_blank).

Protocol behavior: wait for session.created -> send session.update -> wait for
session.updated -> send queued audio appends -> on end_audio send commit once
and session.finish once -> accept preview text (text+stash, not accumulated),
unique completed transcript, and session.finished. The final callback is
emitted only after session.finished has been observed and the socket closed.
"""

from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass, field
import json
import re
from typing import Callable, Deque, Dict, Optional

from streaming_asr import (
    AsrRequest,
    AsrTransportEvent,
    StreamingAsrTransport,
)
from ws_client import (
    StdlibWebSocket,
    WebSocketClosedError,
    WebSocketConnectionError,
    WebSocketHandshakeError,
)

DASHSCOPE_ASR_SERVICE = "dashscope-cn-beijing"
DASHSCOPE_ASR_MODEL = "qwen3-asr-flash-realtime"
DASHSCOPE_ASR_REALTIME_URL = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-asr-flash-realtime"
)
DASHSCOPE_ASR_SAMPLE_RATE = 16000
DASHSCOPE_ASR_LANGUAGE = "zh"
DASHSCOPE_ASR_INPUT_AUDIO_FORMAT = "pcm"
_MAX_MESSAGES_PER_POLL = 256

WebSocketFactory = Callable[[str, Dict[str, str]], object]
ProtocolObserver = Callable[[Dict[str, object]], None]

_SAFE_ERROR_CODE_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")

_OBSERVER_SERVER_EVENTS = frozenset(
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
    }
)
_OBSERVER_CLIENT_EVENTS = frozenset(
    {
        "session.update",
        "input_audio_buffer.append",
        "input_audio_buffer.commit",
        "session.finish",
    }
)
_OBSERVER_ABORT_CODES = frozenset(
    {
        "audio_buffer_limit_exceeded",
        "audio_sent_after_end",
        "completed_before_commit",
        "connection_closed",
        "duplicate_committed",
        "duplicate_completed",
        "duplicate_session_created",
        "duplicate_session_updated",
        "empty_audio",
        "format_mismatch",
        "invalid_json",
        "language_mismatch",
        "missing_completed_transcript",
        "model_mismatch",
        "preview_after_completed",
        "preview_before_commit",
        "protocol_error",
        "sample_rate_mismatch",
        "server_error",
        "session_finished_before_finish",
        "session_finished_before_completed",
        "session_updated_before_update",
        "transcription_config_mismatch",
        "transcription_failed",
        "turn_detection_mismatch",
        "unexpected_server_event",
        "websocket_receive_failed",
        "websocket_send_failed",
    }
)


def _observer_enum(value: object, allowed: frozenset[str]) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    return "other" if value is not None else "absent"


def _observer_server_facts(
    event_type: str, payload: dict, sample_rate: int
) -> Dict[str, object]:
    """Only whitelisted field-presence booleans and safe enums; no raw values."""

    fields: Dict[str, bool] = {"event_id_present": "event_id" in payload}
    enums: Dict[str, object] = {}
    if event_type in ("session.created", "session.updated"):
        info = payload.get("session")
        fields["session_present"] = isinstance(info, dict)
        session = info if isinstance(info, dict) else {}
        for name in (
            "id",
            "model",
            "input_audio_format",
            "sample_rate",
            "turn_detection",
            "input_audio_transcription",
            "modalities",
        ):
            fields[f"session_{name}_present"] = name in session
        enums["session_model_matches_fixed"] = session.get("model") == DASHSCOPE_ASR_MODEL
        enums["session_input_format_is_pcm"] = (
            session.get("input_audio_format") == DASHSCOPE_ASR_INPUT_AUDIO_FORMAT
        )
        enums["session_sample_rate_matches"] = (
            session.get("sample_rate") == sample_rate
        )
        enums["session_turn_detection_is_null"] = (
            "turn_detection" in session and session.get("turn_detection") is None
        )
        transcription = session.get("input_audio_transcription")
        fields["session_transcription_is_dict"] = isinstance(transcription, dict)
        trans = transcription if isinstance(transcription, dict) else {}
        fields["session_language_present"] = "language" in trans
        enums["session_language_is_zh"] = trans.get("language") == DASHSCOPE_ASR_LANGUAGE
    elif event_type == "input_audio_buffer.committed":
        fields["item_id_present"] = "item_id" in payload
        enums["item_id_is_str"] = isinstance(payload.get("item_id"), str)
    elif event_type in ("conversation.item.created", "conversation.item.added"):
        fields["item_present"] = isinstance(payload.get("item"), dict)
        item = payload.get("item") if isinstance(payload.get("item"), dict) else {}
        fields["item_id_present"] = "id" in item or "item_id" in payload
        item_id = item.get("id", payload.get("item_id"))
        enums["item_id_is_str"] = isinstance(item_id, str)
    elif event_type == "conversation.item.input_audio_transcription.text":
        fields["text_present"] = "text" in payload
        fields["stash_present"] = "stash" in payload
        fields["item_id_present"] = "item_id" in payload
        fields["content_index_present"] = "content_index" in payload
        text = payload.get("text")
        stash = payload.get("stash")
        enums["text_is_str"] = isinstance(text, str)
        enums["stash_is_str"] = isinstance(stash, str)
        enums["preview_nonempty"] = (
            isinstance(text, str) and bool(text)
        ) or (isinstance(stash, str) and bool(stash))
    elif event_type == "conversation.item.input_audio_transcription.completed":
        fields["transcript_present"] = "transcript" in payload
        fields["item_id_present"] = "item_id" in payload
        fields["content_index_present"] = "content_index" in payload
        transcript = payload.get("transcript")
        enums["transcript_is_str"] = isinstance(transcript, str)
        enums["transcript_nonempty"] = isinstance(transcript, str) and bool(transcript.strip())
    elif event_type == "session.finished":
        fields["event_id_present"] = "event_id" in payload
    elif event_type in ("error", "conversation.item.input_audio_transcription.failed"):
        error = payload.get("error")
        fields["error_present"] = isinstance(error, dict)
        err = error if isinstance(error, dict) else payload
        fields["error_code_present"] = "code" in err
        fields["error_message_present"] = "message" in err
        code = err.get("code")
        enums["error_code_is_str"] = isinstance(code, str)
        enums["error_code_is_safe_token"] = (
            isinstance(code, str)
            and _SAFE_ERROR_CODE_RE.fullmatch(code.strip()) is not None
        )
        enums["error_message_is_str"] = isinstance(err.get("message"), str)
    else:
        fields["unexpected_type_present"] = "type" in payload
    return {"fields": fields, "enums": enums}


class DashScopeAsrError(RuntimeError):
    """ASR adapter error that never embeds credential or upstream text."""


class AsrTransportDisabledError(DashScopeAsrError):
    """Raised when the ASR adapter is constructed without enabled=True."""


class AsrCredentialRequiredError(DashScopeAsrError):
    """Raised when no valid call-time credential is supplied to open()."""


class DashScopeAsrConnectError(DashScopeAsrError):
    """Sanitized connection/handshake failure with safe structured fields."""

    def __init__(self, code: str, category: str, http_status: Optional[int]) -> None:
        self.error_code = code
        self.category = category
        self.http_status = http_status
        super().__init__(f"WebSocket connection failed ({code})")


@dataclass
class _AsrActiveSession:
    request: AsrRequest
    emit: Callable[[AsrTransportEvent], None]
    ws: object
    event_counter: int = 0
    next_sequence: int = 0
    session_created: bool = False
    update_sent: bool = False
    session_updated: bool = False
    pending_audio: Deque[bytes] = field(default_factory=deque)
    pending_audio_bytes: int = 0
    audio_chunks_sent: int = 0
    audio_bytes_sent: int = 0
    ended: bool = False
    commit_sent: bool = False
    finish_sent: bool = False
    committed_received: bool = False
    item_created_received: bool = False
    preview_count: int = 0
    completed_received: bool = False
    completed_transcript: Optional[str] = None
    session_finished: bool = False
    ws_closed: bool = False
    failed: bool = False
    cancelled: bool = False


def _default_websocket_factory(url: str, headers: Dict[str, str]) -> object:
    return StdlibWebSocket.connect(url, headers)


class DashScopeAsrRealtimeTransport(StreamingAsrTransport):
    """DashScope qwen3-asr-flash-realtime adapter (default disabled)."""

    accepts_call_credential = True

    def __init__(
        self,
        *,
        enabled: bool = False,
        websocket_factory: Optional[WebSocketFactory] = None,
        observer: Optional[ProtocolObserver] = None,
        max_buffered_audio_bytes: int = 4 * 1024 * 1024,
    ) -> None:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a bool")
        if observer is not None and not callable(observer):
            raise TypeError("observer must be callable or None")
        if (
            not isinstance(max_buffered_audio_bytes, int)
            or isinstance(max_buffered_audio_bytes, bool)
            or max_buffered_audio_bytes <= 0
        ):
            raise ValueError("max_buffered_audio_bytes must be a positive integer")
        self._enabled = enabled
        self._websocket_factory: WebSocketFactory = (
            websocket_factory or _default_websocket_factory
        )
        self._observer = observer
        self._max_buffered_audio_bytes = max_buffered_audio_bytes
        self._active: Optional[_AsrActiveSession] = None
        self._closed = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def service(self) -> str:
        return DASHSCOPE_ASR_SERVICE

    @property
    def model(self) -> str:
        return DASHSCOPE_ASR_MODEL

    @property
    def endpoint(self) -> str:
        return DASHSCOPE_ASR_REALTIME_URL

    @property
    def sample_rate(self) -> int:
        return DASHSCOPE_ASR_SAMPLE_RATE

    @property
    def language(self) -> str:
        return DASHSCOPE_ASR_LANGUAGE

    def __repr__(self) -> str:
        return (
            f"DashScopeAsrRealtimeTransport(enabled={self._enabled!r}, "
            f"service={DASHSCOPE_ASR_SERVICE!r}, model={DASHSCOPE_ASR_MODEL!r}, "
            f"endpoint={DASHSCOPE_ASR_REALTIME_URL!r}, "
            f"sample_rate={DASHSCOPE_ASR_SAMPLE_RATE!r})"
        )

    def _notify_observer(self, event: Dict[str, object]) -> None:
        if self._observer is None:
            return
        try:
            self._observer(event)
        except Exception:
            # Diagnostics must never affect recognition or leak via errors.
            pass

    # ------------------------------------------------------------------ transport API
    def open(
        self,
        request: AsrRequest,
        emit: Callable[[AsrTransportEvent], None],
        *,
        credential: Optional[str] = None,
    ) -> None:
        if self._closed:
            raise DashScopeAsrError("DashScope ASR transport is closed")
        if not self._enabled:
            raise AsrTransportDisabledError(
                "DashScope ASR transport is disabled; construct with enabled=True explicitly"
            )
        if self._active is not None:
            raise DashScopeAsrError("a DashScope ASR recognition is already active")
        if not isinstance(request, AsrRequest):
            raise DashScopeAsrError("request must be an AsrRequest")
        if not callable(emit):
            raise DashScopeAsrError("emit must be callable")
        fmt = request.pcm_format
        if (
            fmt.sample_rate != DASHSCOPE_ASR_SAMPLE_RATE
            or fmt.channels != 1
            or fmt.sample_width != 2
        ):
            raise DashScopeAsrError(
                "unsupported PCM format: need 16 kHz mono PCM16LE"
            )
        if (
            not isinstance(credential, str)
            or not credential.strip()
            or any(ch in credential for ch in "\r\n")
        ):
            raise AsrCredentialRequiredError(
                "credential must be supplied at call time via open(..., credential=...)"
            )
        token = credential.strip()
        headers = {
            "Authorization": f"Bearer {token}",
            "User-Agent": "U-AETHERIA-V05-ASR/0.1",
        }
        try:
            ws = self._websocket_factory(DASHSCOPE_ASR_REALTIME_URL, headers)
        except Exception as exc:
            # Never include raw exception text/type or headers. Only a legal
            # structured handshake status or fixed category is propagated.
            code, category, http_status = self._classify_connect_exception(exc)
            self._notify_observer(
                {
                    "kind": "connection_error",
                    "code": code,
                    "category": category,
                    "http_status": http_status,
                }
            )
            raise DashScopeAsrConnectError(code, category, http_status) from None
        finally:
            headers = {}
            token = ""
        if not all(
            callable(getattr(ws, method, None))
            for method in ("send_text", "recv_text", "close")
        ):
            try:
                ws.close(1002, "invalid_websocket")
            except Exception:
                pass
            raise DashScopeAsrError(
                "websocket factory returned an object without send_text/recv_text/close"
            )
        session = _AsrActiveSession(request=request, emit=emit, ws=ws)
        self._active = session
        self._notify_observer({"kind": "handshake", "state": "websocket_connected"})

    def send_audio(self, recognition_generation: int, pcm: bytes) -> None:
        session = self._active
        if (
            session is None
            or session.request.recognition_generation != recognition_generation
        ):
            raise DashScopeAsrError("no matching active ASR recognition")
        if session.failed or session.cancelled:
            raise DashScopeAsrError("ASR recognition is no longer active")
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise DashScopeAsrError("pcm must be bytes-like")
        data = bytes(pcm)
        if not data:
            return
        if len(data) % session.request.pcm_format.frame_size != 0:
            raise DashScopeAsrError("PCM chunk must contain whole PCM16LE samples")
        if session.ended:
            self._abort_session(session, "audio_sent_after_end", "")
            raise DashScopeAsrError("audio sent after end_audio")
        if session.pending_audio_bytes + len(data) > self._max_buffered_audio_bytes:
            self._abort_session(session, "audio_buffer_limit_exceeded", "")
            raise DashScopeAsrError("ASR buffered audio limit exceeded")
        session.pending_audio.append(data)
        session.pending_audio_bytes += len(data)
        self._flush_pending(session)
        if session.failed or session.cancelled:
            raise DashScopeAsrError("websocket send failed")

    def end_audio(self, recognition_generation: int) -> None:
        session = self._active
        if (
            session is None
            or session.request.recognition_generation != recognition_generation
        ):
            raise DashScopeAsrError("no matching active ASR recognition")
        if session.failed or session.cancelled:
            raise DashScopeAsrError("ASR recognition is no longer active")
        if session.ended:
            return
        if session.audio_bytes_sent + session.pending_audio_bytes <= 0:
            self._abort_session(session, "empty_audio", "")
            raise DashScopeAsrError("cannot end ASR audio without any audio data")
        session.ended = True
        self._flush_pending(session)
        if session.failed or session.cancelled:
            raise DashScopeAsrError("websocket send failed")

    def poll(self) -> None:
        if self._closed:
            return
        session = self._active
        if session is None or session.failed or session.cancelled:
            return
        for _ in range(_MAX_MESSAGES_PER_POLL):
            if (
                self._active is not session
                or session.failed
                or session.cancelled
                or session.ws_closed
            ):
                return
            try:
                raw = session.ws.recv_text(timeout=0.0)
            except WebSocketClosedError:
                if session.session_finished or session.ws_closed:
                    return
                self._abort_session(session, "connection_closed", "")
                return
            except Exception as exc:
                self._abort_session(
                    session, "websocket_receive_failed", type(exc).__name__
                )
                return
            if raw is None:
                return
            if not isinstance(raw, str):
                self._abort_session(session, "protocol_error", "")
                return
            try:
                payload = json.loads(raw)
            except (ValueError, TypeError):
                self._abort_session(session, "invalid_json", "")
                return
            if not isinstance(payload, dict) or not isinstance(
                payload.get("type"), str
            ):
                self._abort_session(session, "protocol_error", "")
                return
            self._handle_server_event(session, payload)
            if (
                self._active is not session
                or session.failed
                or session.cancelled
                or session.ws_closed
            ):
                return

    def cancel(self, recognition_generation: int, reason: str) -> None:
        session = self._active
        if (
            session is None
            or session.request.recognition_generation != recognition_generation
        ):
            return
        if session.failed or session.cancelled:
            return
        session.cancelled = True
        self._active = None
        safe_reason = (
            reason
            if isinstance(reason, str) and _SAFE_ERROR_CODE_RE.fullmatch(reason)
            else "cancelled"
        )
        self._notify_observer({"kind": "cancel", "reason": safe_reason})
        self._close_ws(session, 1000, safe_reason)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        session = self._active
        self._active = None
        if session is not None:
            session.failed = True
            self._close_ws(session, 1000, "closed")

    # ------------------------------------------------------------------ protocol helpers
    def _next_event_id(self, session: _AsrActiveSession) -> str:
        session.event_counter += 1
        return f"evt_asr_{session.request.recognition_generation}_{session.event_counter}"

    def _next_sequence(self, session: _AsrActiveSession) -> int:
        session.next_sequence += 1
        return session.next_sequence

    def _send_json(self, session: _AsrActiveSession, payload: dict) -> bool:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        try:
            session.ws.send_text(raw)
        except Exception as exc:
            self._abort_session(
                session, "websocket_send_failed", type(exc).__name__
            )
            return False
        ptype = payload.get("type")
        if isinstance(ptype, str) and ptype in _OBSERVER_CLIENT_EVENTS:
            self._notify_observer({"kind": "client_event", "name": ptype})
        return True

    def _flush_pending(self, session: _AsrActiveSession) -> None:
        if (
            session.failed
            or session.cancelled
            or self._active is not session
            or not session.session_updated
        ):
            return
        while session.pending_audio:
            if session.failed or session.cancelled or self._active is not session:
                return
            chunk = session.pending_audio.popleft()
            session.pending_audio_bytes -= len(chunk)
            payload = {
                "event_id": self._next_event_id(session),
                "type": "input_audio_buffer.append",
                "audio": base64.b64encode(chunk).decode("ascii"),
            }
            if not self._send_json(session, payload):
                return
            session.audio_chunks_sent += 1
            session.audio_bytes_sent += len(chunk)
        if session.failed or session.cancelled or self._active is not session:
            return
        if session.ended and not session.commit_sent:
            if not self._send_json(
                session,
                {
                    "event_id": self._next_event_id(session),
                    "type": "input_audio_buffer.commit",
                },
            ):
                return
            session.commit_sent = True
            self._notify_observer({"kind": "handshake", "state": "commit_sent"})
        if session.failed or session.cancelled or self._active is not session:
            return
        if session.ended and session.commit_sent and not session.finish_sent:
            if not self._send_json(
                session,
                {
                    "event_id": self._next_event_id(session),
                    "type": "session.finish",
                },
            ):
                return
            session.finish_sent = True
            self._notify_observer(
                {"kind": "handshake", "state": "session_finish_sent"}
            )

    def _validate_session_values(
        self,
        session: _AsrActiveSession,
        payload: dict,
        *,
        strict_config: bool,
    ) -> None:
        info = payload.get("session")
        if not isinstance(info, dict):
            return
        model = info.get("model")
        if model is not None and model != DASHSCOPE_ASR_MODEL:
            self._abort_session(session, "model_mismatch", "")
            return
        if not strict_config:
            # session.created may report server defaults before our
            # session.update (e.g. turn_detection/language); only the fixed
            # model identity is checked here. Strict config matching is
            # enforced on session.updated. Missing optional fields are tolerated.
            return
        if "input_audio_format" in info and info.get("input_audio_format") != DASHSCOPE_ASR_INPUT_AUDIO_FORMAT:
            self._abort_session(session, "format_mismatch", "")
            return
        if "sample_rate" in info and info.get("sample_rate") != DASHSCOPE_ASR_SAMPLE_RATE:
            self._abort_session(session, "sample_rate_mismatch", "")
            return
        if "turn_detection" in info and info.get("turn_detection") is not None:
            self._abort_session(session, "turn_detection_mismatch", "")
            return
        if "input_audio_transcription" in info:
            transcription = info.get("input_audio_transcription")
            if not isinstance(transcription, dict):
                self._abort_session(session, "transcription_config_mismatch", "")
                return
            if (
                "language" in transcription
                and transcription.get("language") != DASHSCOPE_ASR_LANGUAGE
            ):
                self._abort_session(session, "language_mismatch", "")
                return

    def _handle_server_event(
        self, session: _AsrActiveSession, payload: dict
    ) -> None:
        event_type = payload["type"]
        self._notify_observer(
            {
                "kind": "server_event",
                "name": event_type
                if event_type in _OBSERVER_SERVER_EVENTS
                else "<unexpected>",
                "facts": _observer_server_facts(
                    event_type, payload, session.request.pcm_format.sample_rate
                ),
            }
        )
        if event_type == "session.created":
            if session.session_created:
                self._abort_session(session, "duplicate_session_created", "")
                return
            if session.session_updated:
                self._abort_session(session, "protocol_error", "")
                return
            self._validate_session_values(session, payload, strict_config=False)
            if session.failed:
                return
            session.session_created = True
            self._notify_observer({"kind": "handshake", "state": "session_created"})
            if not self._send_json(
                session,
                {
                    "event_id": self._next_event_id(session),
                    "type": "session.update",
                    "session": {
                        "input_audio_format": DASHSCOPE_ASR_INPUT_AUDIO_FORMAT,
                        "sample_rate": DASHSCOPE_ASR_SAMPLE_RATE,
                        "input_audio_transcription": {
                            "language": DASHSCOPE_ASR_LANGUAGE
                        },
                        "turn_detection": None,
                    },
                },
            ):
                return
            session.update_sent = True
            return
        if event_type == "session.updated":
            if not session.session_created or not session.update_sent:
                self._abort_session(session, "session_updated_before_update", "")
                return
            if session.session_updated:
                self._abort_session(session, "duplicate_session_updated", "")
                return
            self._validate_session_values(session, payload, strict_config=True)
            if session.failed:
                return
            session.session_updated = True
            self._notify_observer({"kind": "handshake", "state": "session_updated"})
            self._flush_pending(session)
            return
        if not session.session_updated:
            self._abort_session(session, "protocol_error", "")
            return
        if event_type == "input_audio_buffer.committed":
            if session.committed_received:
                self._abort_session(session, "duplicate_committed", "")
                return
            if not session.commit_sent:
                self._abort_session(session, "protocol_error", "")
                return
            session.committed_received = True
            return
        if event_type in ("conversation.item.created", "conversation.item.added"):
            session.item_created_received = True
            return
        if event_type == "conversation.item.input_audio_transcription.text":
            # Manual mode may emit temporary text previews before commit; they
            # are forwarded only as partial results and never final.
            if session.completed_received:
                self._abort_session(session, "preview_after_completed", "")
                return
            if "text" not in payload and "stash" not in payload:
                self._abort_session(session, "protocol_error", "")
                return
            text_value = payload.get("text", "")
            stash_value = payload.get("stash", "")
            if not isinstance(text_value, str) or not isinstance(stash_value, str):
                self._abort_session(session, "protocol_error", "")
                return
            session.preview_count += 1
            preview = text_value + stash_value
            self._emit_event(session, "partial", text=preview)
            return
        if event_type == "conversation.item.input_audio_transcription.completed":
            if not session.commit_sent:
                self._abort_session(session, "completed_before_commit", "")
                return
            if session.completed_received:
                self._abort_session(session, "duplicate_completed", "")
                return
            transcript = payload.get("transcript")
            if not isinstance(transcript, str):
                self._abort_session(session, "protocol_error", "")
                return
            session.completed_received = True
            session.completed_transcript = transcript
            return
        if event_type == "conversation.item.input_audio_transcription.failed":
            code = self._extract_error_code(payload, "transcription_failed")
            self._abort_session(session, code, "")
            return
        if event_type == "error":
            code = self._extract_error_code(payload, "server_error")
            self._abort_session(session, code, "")
            return
        if event_type == "session.finished":
            if not session.finish_sent:
                self._abort_session(session, "session_finished_before_finish", "")
                return
            if not session.completed_received or session.completed_transcript is None:
                self._abort_session(session, "session_finished_before_completed", "")
                return
            if session.session_finished:
                self._abort_session(session, "protocol_error", "")
                return
            session.session_finished = True
            self._notify_observer({"kind": "handshake", "state": "session_finished"})
            self._close_ws(session, 1000, "finished")
            # Emit the unique final callback only after the server end event has
            # been observed and the socket is closed.
            self._emit_event(
                session, "final", text=session.completed_transcript
            )
            if self._active is session:
                self._active = None
            return
        self._abort_session(session, "unexpected_server_event", "")

    def _emit_event(
        self,
        session: _AsrActiveSession,
        event_type: str,
        *,
        text: str = "",
        code: Optional[str] = None,
    ) -> None:
        event = AsrTransportEvent(
            type=event_type,
            recognition_generation=session.request.recognition_generation,
            text=text,
            code=code,
            sequence=self._next_sequence(session),
        )
        try:
            session.emit(event)
        except Exception:
            if not session.failed:
                session.failed = True
                if self._active is session:
                    self._active = None
                self._close_ws(session, 1011, "listener_error")

    @staticmethod
    def _classify_connect_exception(exc: BaseException) -> tuple[str, str, Optional[int]]:
        raw_status = getattr(exc, "http_status", None)
        valid_status: Optional[int] = None
        if (
            isinstance(raw_status, int)
            and not isinstance(raw_status, bool)
            and 100 <= raw_status <= 599
        ):
            valid_status = raw_status
        if valid_status is not None:
            code = f"http_{valid_status}"
            if valid_status == 401:
                category = "authentication_failed"
            elif valid_status == 403:
                category = "forbidden"
            elif valid_status == 429:
                category = "rate_limited"
            else:
                category = "http_error"
            return code, category, valid_status
        if isinstance(exc, WebSocketHandshakeError):
            return "handshake_failed", "handshake_failed", None
        if isinstance(exc, WebSocketConnectionError):
            if getattr(exc, "kind", None) == "tls":
                return "tls_error", "tls_error", None
            return "connection_error", "connection_error", None
        if isinstance(exc, TimeoutError):
            return "connection_timeout", "connection_timeout", None
        return "connection_error", "connection_error", None

    @staticmethod
    def _safe_error_code(value: object, default: str = "server_error") -> str:
        if isinstance(value, str):
            candidate = value.strip()
            if _SAFE_ERROR_CODE_RE.fullmatch(candidate):
                return candidate
        return default

    def _extract_error_code(self, payload: dict, default: str) -> str:
        error = payload.get("error")
        if isinstance(error, dict) and "code" in error:
            return self._safe_error_code(error.get("code"), default)
        if "code" in payload:
            return self._safe_error_code(payload.get("code"), default)
        return default

    def _abort_session(
        self, session: _AsrActiveSession, code: str, message: str
    ) -> None:
        if session.failed or session.cancelled:
            return
        session.failed = True
        safe_code = self._safe_error_code(code, "server_error")
        self._notify_observer(
            {
                "kind": "abort",
                "code": safe_code if safe_code in _OBSERVER_ABORT_CODES else "other",
            }
        )
        if self._active is session:
            self._active = None
        self._close_ws(session, 1011, "error")
        self._emit_event(session, "error", code=safe_code)

    def _close_ws(self, session: _AsrActiveSession, code: int, reason: str) -> None:
        if session.ws_closed:
            return
        session.ws_closed = True
        try:
            session.ws.close(code, reason[:123])
        except Exception:
            self._notify_observer(
                {"kind": "cleanup_error", "code": "websocket_close_failed"}
            )
            return
        self._notify_observer({"kind": "handshake", "state": "websocket_closed"})
