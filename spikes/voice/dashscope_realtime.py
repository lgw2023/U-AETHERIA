"""Optional, explicitly-enabled DashScope Qwen-TTS-Realtime WebSocket adapter.

Fixed service/model/voice for V01:
  * endpoint: wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime
  * model:    qwen3-tts-flash-realtime
  * voice:    Momo (official Qwen3-TTS realtime voice parameter)
  * region:   cn-beijing

The compatible-mode HTTPS base (https://dashscope.aliyuncs.com/compatible-mode/v1)
is NOT used for realtime WebSocket synthesis.

Default is disabled (enabled=False): start() fails before any factory or network
call. Credentials are injected only into start(..., credential=...), used for
the Authorization header, and never stored on the adapter, in requests,
receipts, logs, or error strings. Automated tests inject a fake WebSocket
factory and do not open sockets. V04's independent live run on 2026-12-16
macOS arm64 exercised the live stdlib WSS path once (sanitized summary in
README.md); this is a single sample, not a stability/performance guarantee.

Protocol reference (checked 2026-07, official Alibaba Cloud docs):
  * https://help.aliyun.com/zh/model-studio/interactive-process-of-qwen-tts-realtime-synthesis
  * https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-client-events
  * https://help.aliyun.com/zh/model-studio/qwen-tts-realtime-server-events
  * https://help.aliyun.com/zh/model-studio/qwen-tts-voice-list
"""

from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass, field
import json
import re
from typing import Callable, Deque, Dict, Optional, Set

from voice_engine import PlaybackTransport, SegmentSpec, SynthesisRequest, TransportEvent
from ws_client import StdlibWebSocket, WebSocketClosedError

DASHSCOPE_SERVICE = "dashscope-cn-beijing"
DASHSCOPE_MODEL = "qwen3-tts-flash-realtime"
DASHSCOPE_VOICE = "Momo"
DASHSCOPE_REALTIME_URL = (
    "wss://dashscope.aliyuncs.com/api-ws/v1/realtime?model=qwen3-tts-flash-realtime"
)
DASHSCOPE_COMPATIBLE_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
_SUPPORTED_SAMPLE_RATES = frozenset({8000, 16000, 24000, 48000})
_MAX_MESSAGES_PER_POLL = 256
_IGNORED_SERVER_EVENTS = frozenset(
    {
        "input_text_buffer.committed",
        "input_text_buffer.cleared",
    }
)
_STRUCTURAL_RESPONSE_EVENTS = frozenset(
    {
        "response.content_part.added",
        "response.content_part.done",
        "response.output_item.added",
        "response.output_item.done",
    }
)
_SAFE_ERROR_CODE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_SAFE_RESPONSE_STATUSES = frozenset({"failed", "incomplete", "cancelled"})
WebSocketFactory = Callable[[str, Dict[str, str]], object]
ProtocolObserver = Callable[[Dict[str, object]], None]

_OBSERVER_SERVER_EVENTS = frozenset(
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
    }
)
_OBSERVER_CLIENT_EVENTS = frozenset(
    {
        "session.update",
        "input_text_buffer.append",
        "input_text_buffer.commit",
        "session.finish",
    }
)
_OBSERVER_SAFE_STATUSES = frozenset(
    {"in_progress", "completed", "failed", "incomplete", "cancelled"}
)
_OBSERVER_ABORT_CODES = frozenset(
    {
        "connection_closed",
        "duplicate_session_created",
        "duplicate_session_updated",
        "error",
        "format_mismatch",
        "invalid_audio_chunk",
        "invalid_json",
        "invalid_state",
        "model_mismatch",
        "mode_mismatch",
        "no_active_segment",
        "protocol_error",
        "response_cancelled",
        "response_failed",
        "response_incomplete",
        "response_not_completed",
        "sample_rate_mismatch",
        "server_error",
        "unexpected_server_event",
        "voice_mismatch",
        "websocket_receive_failed",
        "websocket_send_failed",
    }
)
_SAFE_ERROR_CODE_TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def _observer_enum(value: object, allowed: frozenset[str]) -> str:
    if isinstance(value, str) and value in allowed:
        return value
    return "other" if value is not None else "absent"


def _observer_server_facts(
    event_type: str, payload: dict, sample_rate: int
) -> Dict[str, object]:
    """Return only whitelisted field-presence booleans and safe enums.

    Never copies raw IDs, text, base64 payloads, error messages, or any other
    upstream string/value into observer notifications.
    """

    fields: Dict[str, bool] = {"event_id_present": "event_id" in payload}
    enums: Dict[str, object] = {}
    if event_type in ("session.created", "session.updated"):
        info = payload.get("session")
        fields["session_present"] = isinstance(info, dict)
        session = info if isinstance(info, dict) else {}
        for name in ("id", "model", "voice", "mode", "response_format", "sample_rate"):
            fields[f"session_{name}_present"] = name in session
        enums["session_model_matches_fixed"] = session.get("model") == DASHSCOPE_MODEL
        enums["session_voice_matches_fixed"] = session.get("voice") == DASHSCOPE_VOICE
        enums["session_mode_is_commit"] = session.get("mode") == "commit"
        enums["session_format_is_pcm"] = session.get("response_format") == "pcm"
        enums["session_sample_rate_matches"] = session.get("sample_rate") == sample_rate
    elif event_type == "response.created":
        response = payload.get("response")
        fields["response_present"] = isinstance(response, dict)
        resp = response if isinstance(response, dict) else {}
        for name in ("id", "voice", "status", "output"):
            fields[f"response_{name}_present"] = name in resp
        enums["response_status"] = _observer_enum(
            resp.get("status"), _OBSERVER_SAFE_STATUSES
        )
        enums["response_voice_matches_fixed"] = resp.get("voice") == DASHSCOPE_VOICE
        enums["response_id_is_nonempty_str"] = (
            isinstance(resp.get("id"), str) and bool(resp.get("id"))
        )
    elif event_type == "response.audio.delta":
        fields["response_id_present"] = "response_id" in payload
        fields["delta_present"] = "delta" in payload
        enums["response_id_is_str"] = isinstance(payload.get("response_id"), str)
        enums["delta_is_str"] = isinstance(payload.get("delta"), str)
    elif event_type == "response.audio.done":
        fields["response_id_present"] = "response_id" in payload
        enums["response_id_is_str"] = isinstance(payload.get("response_id"), str)
    elif event_type == "response.done":
        fields["response_present"] = isinstance(payload.get("response"), dict)
        fields["response_id_present"] = "response_id" in payload
        response = payload.get("response")
        resp = response if isinstance(response, dict) else {}
        for name in ("id", "status", "voice", "output", "usage"):
            fields[f"response_{name}_present"] = name in resp
        enums["response_status"] = _observer_enum(
            resp.get("status"), _OBSERVER_SAFE_STATUSES
        )
        enums["response_voice_matches_fixed"] = resp.get("voice") == DASHSCOPE_VOICE
        enums["response_id_is_nonempty_str"] = (
            isinstance(resp.get("id"), str) and bool(resp.get("id"))
        )
        enums["top_response_id_matches_type"] = (
            payload.get("response_id") is None
            or isinstance(payload.get("response_id"), str)
        )
    elif event_type in _STRUCTURAL_RESPONSE_EVENTS:
        fields["response_id_present"] = "response_id" in payload
        enums["response_id_is_str"] = isinstance(payload.get("response_id"), str)
        fields["part_present"] = isinstance(payload.get("part"), dict)
        fields["item_present"] = isinstance(payload.get("item"), dict)
    elif event_type in ("input_text_buffer.committed", "input_text_buffer.cleared"):
        fields["event_id_present"] = "event_id" in payload
    elif event_type == "session.finished":
        fields["event_id_present"] = "event_id" in payload
    elif event_type == "error":
        error = payload.get("error")
        fields["error_present"] = isinstance(error, dict)
        err = error if isinstance(error, dict) else {}
        fields["error_code_present"] = "code" in err
        fields["error_message_present"] = "message" in err
        code = err.get("code")
        enums["error_code_is_str"] = isinstance(code, str)
        enums["error_code_is_safe_token"] = (
            isinstance(code, str)
            and _SAFE_ERROR_CODE_TOKEN.fullmatch(code.strip()) is not None
        )
        enums["error_message_is_str"] = isinstance(err.get("message"), str)
    else:
        fields["unexpected_type_present"] = "type" in payload
    return {"fields": fields, "enums": enums}


class DashScopeTransportError(RuntimeError):
    """Adapter error that never embeds credential material."""


class TransportDisabledError(DashScopeTransportError):
    """Raised when the real adapter is used without explicit enabled=True."""


class CredentialRequiredError(DashScopeTransportError):
    """Raised when no call-time credential was supplied."""


@dataclass
class _ActiveSession:
    request: SynthesisRequest
    emit: Callable[[TransportEvent], None]
    ws: object
    event_counter: int = 0
    session_created: bool = False
    session_updated: bool = False
    pending: Deque["SegmentSpec"] = field(default_factory=deque)
    sealed: bool = True
    next_append_seq: int = 0
    segment_count: int = 0
    segment_ids: Set[str] = field(default_factory=set)
    active_seq: Optional[int] = None
    response_id: Optional[str] = None
    audio_done: bool = False
    finish_sent: bool = False
    session_finished: bool = False
    segment_ends_emitted: int = 0
    ws_closed: bool = False
    closed: bool = False
    failed: bool = False


def _default_websocket_factory(url: str, headers: Dict[str, str]) -> object:
    return StdlibWebSocket.connect(url, headers)


class DashScopeRealtimeTransport(PlaybackTransport):
    """DashScope qwen3-tts-flash-realtime / Momo adapter (default disabled)."""

    def __init__(
        self,
        *,
        enabled: bool = False,
        websocket_factory: Optional[WebSocketFactory] = None,
        observer: Optional[ProtocolObserver] = None,
    ) -> None:
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a bool")
        if observer is not None and not callable(observer):
            raise TypeError("observer must be callable or None")
        self._enabled = enabled
        self._websocket_factory: WebSocketFactory = (
            websocket_factory or _default_websocket_factory
        )
        self._observer = observer
        self._active: Optional[_ActiveSession] = None
        self._closed = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def model(self) -> str:
        return DASHSCOPE_MODEL

    @property
    def voice(self) -> str:
        return DASHSCOPE_VOICE

    @property
    def endpoint(self) -> str:
        return DASHSCOPE_REALTIME_URL

    def __repr__(self) -> str:
        return (
            f"DashScopeRealtimeTransport(enabled={self._enabled!r}, "
            f"service={DASHSCOPE_SERVICE!r}, model={DASHSCOPE_MODEL!r}, "
            f"voice={DASHSCOPE_VOICE!r}, endpoint={DASHSCOPE_REALTIME_URL!r})"
        )

    def _notify_observer(self, event: Dict[str, object]) -> None:
        if self._observer is None:
            return
        try:
            self._observer(event)
        except Exception:
            # Diagnostics must never affect synthesis or leak through errors.
            pass

    # ------------------------------------------------------------------ transport API
    def start(
        self,
        request: SynthesisRequest,
        emit: Callable[[TransportEvent], None],
        *,
        credential: Optional[str] = None,
    ) -> None:
        if self._closed:
            raise DashScopeTransportError("DashScope transport is closed")
        if not self._enabled:
            raise TransportDisabledError(
                "DashScope realtime transport is disabled; construct with enabled=True explicitly"
            )
        if self._active is not None:
            raise DashScopeTransportError("a DashScope turn is already active")
        if not isinstance(request, SynthesisRequest):
            raise DashScopeTransportError("request must be a SynthesisRequest")
        fmt = request.pcm_format
        if (
            fmt.sample_rate not in _SUPPORTED_SAMPLE_RATES
            or fmt.channels != 1
            or fmt.sample_width != 2
        ):
            raise DashScopeTransportError(
                "unsupported PCM format: need mono PCM16 at 8000/16000/24000/48000 Hz"
            )
        if not request.segments and not request.incremental:
            raise DashScopeTransportError("request has no segments")
        if (
            not isinstance(credential, str)
            or not credential.strip()
            or any(ch in credential for ch in "\r\n")
        ):
            raise CredentialRequiredError(
                "credential must be supplied at call time via start(..., credential=...)"
            )
        token = credential.strip()
        headers = {
            "Authorization": f"Bearer {token}",
            "User-Agent": "U-AETHERIA-V01-Voice/0.1",
        }
        try:
            ws = self._websocket_factory(DASHSCOPE_REALTIME_URL, headers)
        except Exception as exc:
            # Never include exception text here: a factory could echo headers.
            raise DashScopeTransportError(
                f"WebSocket connection failed: {type(exc).__name__}"
            ) from None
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
            raise DashScopeTransportError(
                "websocket factory returned an object without send_text/recv_text/close"
            )
        initial = tuple(request.segments)
        segment_ids = {
            (segment.segment_id if segment.segment_id is not None else f"seg-{segment.seq}")
            for segment in initial
        }
        self._active = _ActiveSession(
            request=request,
            emit=emit,
            ws=ws,
            pending=deque(initial),
            sealed=not request.incremental,
            next_append_seq=len(initial),
            segment_count=len(initial),
            segment_ids=segment_ids,
        )
        self._notify_observer({"kind": "handshake", "state": "websocket_connected"})

    @property
    def supports_incremental(self) -> bool:
        return True

    def append_segment(self, playback_id: int, segment: SegmentSpec) -> None:
        session = self._active
        if session is None or session.request.playback_id != playback_id:
            raise DashScopeTransportError("no matching active DashScope turn")
        if session.closed or session.failed:
            raise DashScopeTransportError("DashScope session is closed or failed")
        if session.sealed:
            raise DashScopeTransportError("input already ended")
        if not isinstance(segment, SegmentSpec):
            raise DashScopeTransportError("segment must be a SegmentSpec")
        if segment.seq != session.next_append_seq:
            raise DashScopeTransportError(
                "segments must be appended in contiguous seq order"
            )
        if not isinstance(segment.text, str) or not segment.text:
            raise DashScopeTransportError("segment text must be a non-empty string")
        segment_id = (
            segment.segment_id if segment.segment_id is not None else f"seg-{segment.seq}"
        )
        if not isinstance(segment_id, str) or not segment_id:
            raise DashScopeTransportError("segment_id must be a non-empty string")
        if segment_id in session.segment_ids:
            raise DashScopeTransportError("duplicate segment_id")
        normalized = SegmentSpec(segment.seq, segment.text, segment_id)
        session.pending.append(normalized)
        session.segment_ids.add(segment_id)
        session.segment_count += 1
        session.next_append_seq += 1
        self._maybe_advance(session)

    def end_input(self, playback_id: int) -> None:
        session = self._active
        if session is None or session.request.playback_id != playback_id:
            raise DashScopeTransportError("no matching active DashScope turn")
        if session.closed or session.failed:
            raise DashScopeTransportError("DashScope session is closed or failed")
        if session.sealed:
            return
        session.sealed = True
        self._maybe_advance(session)

    def poll(self) -> None:
        if self._closed:
            return
        session = self._active
        if session is None or session.failed or session.closed:
            return
        for _ in range(_MAX_MESSAGES_PER_POLL):
            if self._active is not session or session.failed or session.closed:
                return
            if session.ws_closed:
                return
            try:
                raw = session.ws.recv_text(timeout=0.0)
            except WebSocketClosedError:
                if (
                    session.finish_sent
                    and session.segment_ends_emitted >= session.segment_count
                ):
                    # Input was sealed, finish was sent, and every appended
                    # segment end was already emitted; a peer close now is not
                    # a playback failure (engine may still be draining).
                    session.ws_closed = True
                    return
                self._abort_session(
                    session,
                    "connection_closed",
                    "WebSocket closed before all audio segments ended",
                )
                return
            except Exception as exc:
                self._abort_session(
                    session, "websocket_receive_failed", type(exc).__name__
                )
                return
            if raw is None:
                return
            if not isinstance(raw, str):
                self._abort_session(
                    session, "protocol_error", "server message is not text"
                )
                return
            try:
                payload = json.loads(raw)
            except (ValueError, TypeError):
                self._abort_session(
                    session, "invalid_json", "server message is not valid JSON"
                )
                return
            if not isinstance(payload, dict) or not isinstance(payload.get("type"), str):
                self._abort_session(
                    session, "protocol_error", "server event is missing a string type"
                )
                return
            self._handle_server_event(session, payload)
            if self._active is not session or session.failed or session.closed:
                return

    def stop(self, playback_id: int, reason: str) -> None:
        session = self._active
        if session is None or session.request.playback_id != playback_id:
            return
        self._active = None
        self._close_ws(session, 1000, self._stop_reason(reason))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        session = self._active
        self._active = None
        if session is not None:
            self._close_ws(session, 1001, "engine_closed")

    # ------------------------------------------------------------------ protocol handling
    def _handle_server_event(self, session: _ActiveSession, payload: dict) -> None:
        event_type = payload["type"]
        self._notify_observer(
            {
                "kind": "server_event",
                "name": event_type if event_type in _OBSERVER_SERVER_EVENTS else "<unexpected>",
                "facts": _observer_server_facts(
                    event_type, payload, session.request.pcm_format.sample_rate
                ),
            }
        )
        if event_type == "session.created":
            if session.session_created:
                self._abort_session(session, "protocol_error", "duplicate session.created")
                return
            info = payload.get("session")
            if not isinstance(info, dict):
                self._abort_session(session, "protocol_error", "session.created missing session")
                return
            if info.get("model") != DASHSCOPE_MODEL:
                self._abort_session(
                    session,
                    "model_mismatch",
                    "server session model does not match the fixed model",
                )
                return
            session.session_created = True
            self._notify_observer({"kind": "handshake", "state": "session_created"})
            update = {
                "event_id": self._next_event_id(session),
                "type": "session.update",
                "session": {
                    "voice": DASHSCOPE_VOICE,
                    "mode": "commit",
                    "response_format": "pcm",
                    "sample_rate": session.request.pcm_format.sample_rate,
                },
            }
            self._send(session, update)
            return

        if event_type == "session.updated":
            if not session.session_created or session.session_updated:
                self._abort_session(session, "protocol_error", "unexpected session.updated")
                return
            info = payload.get("session")
            if not isinstance(info, dict):
                self._abort_session(session, "protocol_error", "session.updated missing session")
                return
            if info.get("model") != DASHSCOPE_MODEL:
                self._abort_session(
                    session,
                    "model_mismatch",
                    "server session model does not match the fixed model",
                )
                return
            if info.get("voice") != DASHSCOPE_VOICE:
                self._abort_session(
                    session,
                    "voice_mismatch",
                    "server session voice does not match the fixed voice",
                )
                return
            if info.get("mode") != "commit":
                self._abort_session(
                    session,
                    "mode_mismatch",
                    "server session mode is not commit",
                )
                return
            if info.get("response_format") != "pcm":
                self._abort_session(
                    session,
                    "format_mismatch",
                    "server response_format is not pcm",
                )
                return
            if info.get("sample_rate") != session.request.pcm_format.sample_rate:
                self._abort_session(
                    session,
                    "sample_rate_mismatch",
                    "server sample_rate does not match requested PCM format",
                )
                return
            session.session_updated = True
            self._notify_observer({"kind": "handshake", "state": "session_updated"})
            self._maybe_advance(session)
            return

        if event_type in _IGNORED_SERVER_EVENTS:
            return

        if event_type in _STRUCTURAL_RESPONSE_EVENTS:
            self._require_active_response_id(session, payload, event_type)
            return

        if event_type == "response.created":
            if not session.session_updated or session.active_seq is None:
                self._abort_session(session, "protocol_error", "unexpected response.created")
                return
            if session.response_id is not None:
                self._abort_session(session, "protocol_error", "duplicate response.created")
                return
            response = payload.get("response")
            if not isinstance(response, dict):
                self._abort_session(session, "protocol_error", "response.created missing response")
                return
            if "voice" in response and response.get("voice") != DASHSCOPE_VOICE:
                self._abort_session(
                    session,
                    "voice_mismatch",
                    "server response voice does not match the fixed voice",
                )
                return
            response_id = response.get("id")
            if not isinstance(response_id, str) or not response_id:
                self._abort_session(session, "protocol_error", "response.created missing id")
                return
            session.response_id = response_id
            session.audio_done = False
            return

        if event_type == "response.audio.delta":
            if not self._require_active_response_id(session, payload, event_type):
                return
            if session.audio_done:
                self._abort_session(
                    session,
                    "protocol_error",
                    "response.audio.delta arrived after response.audio.done",
                )
                return
            delta = payload.get("delta")
            if not isinstance(delta, str):
                self._abort_session(session, "protocol_error", "audio delta is not base64 text")
                return
            try:
                pcm = base64.b64decode(delta.encode("ascii"), validate=True)
            except Exception:
                self._abort_session(
                    session, "invalid_audio_chunk", "response.audio.delta is not valid base64"
                )
                return
            self._emit(
                session,
                TransportEvent(
                    type="audio",
                    playback_id=session.request.playback_id,
                    seq=session.active_seq,
                    pcm=pcm,
                ),
            )
            return

        if event_type == "response.audio.done":
            if not self._require_active_response_id(session, payload, event_type):
                return
            if session.audio_done:
                self._abort_session(
                    session, "protocol_error", "duplicate response.audio.done"
                )
                return
            session.audio_done = True
            return

        if event_type == "response.done":
            if session.response_id is None or session.active_seq is None:
                self._abort_session(session, "protocol_error", "unexpected response.done")
                return
            response = payload.get("response")
            if not isinstance(response, dict):
                self._abort_session(session, "protocol_error", "response.done missing response")
                return
            response_id = response.get("id")
            if not isinstance(response_id, str) or not response_id:
                self._abort_session(session, "protocol_error", "response.done missing response id")
                return
            if response_id != session.response_id:
                self._abort_session(session, "protocol_error", "response.done id mismatch")
                return
            if payload.get("response_id") not in (None, session.response_id):
                self._abort_session(session, "protocol_error", "response.done response_id mismatch")
                return
            if "voice" in response and response.get("voice") != DASHSCOPE_VOICE:
                self._abort_session(
                    session,
                    "voice_mismatch",
                    "server response voice does not match the fixed voice",
                )
                return
            status = response.get("status")
            if status != "completed":
                if status in _SAFE_RESPONSE_STATUSES:
                    code = f"response_{status}"
                else:
                    code = "response_not_completed"
                self._abort_session(
                    session,
                    code,
                    "server response status was not completed",
                )
                return
            if not session.audio_done:
                self._abort_session(
                    session,
                    "protocol_error",
                    "response.done before response.audio.done",
                )
                return
            self._complete_segment(session)
            return

        if event_type == "session.finished":
            if not session.finish_sent:
                self._abort_session(
                    session, "protocol_error", "session.finished before session.finish"
                )
                return
            session.session_finished = True
            self._notify_observer({"kind": "handshake", "state": "session_finished"})
            self._close_ws(session, 1000, "finished")
            return

        if event_type == "error":
            error = payload.get("error")
            if not isinstance(error, dict):
                error = {}
            code = self._safe_error_code(error.get("code"))
            # Never propagate upstream error.message into transport events,
            # receipts, or diagnostics; it may contain private prompt or
            # credential material. Only a normalized error code is retained.
            self._abort_session(session, code, "")
            return

        self._abort_session(
            session,
            "unexpected_server_event",
            "unsupported server event type",
        )

    def _require_active_response_id(
        self, session: _ActiveSession, payload: dict, event_type: str
    ) -> bool:
        if session.response_id is None or session.active_seq is None:
            self._abort_session(
                session, "protocol_error", f"{event_type} without an active response"
            )
            return False
        response_id = payload.get("response_id")
        if (
            not isinstance(response_id, str)
            or not response_id
            or response_id != session.response_id
        ):
            self._abort_session(
                session,
                "protocol_error",
                f"{event_type} missing or mismatched response_id",
            )
            return False
        return True

    @staticmethod
    def _safe_error_code(value: object) -> str:
        if isinstance(value, str):
            candidate = value.strip()
            if _SAFE_ERROR_CODE.fullmatch(candidate):
                return candidate
        return "server_error"

    def _maybe_advance(self, session: _ActiveSession) -> None:
        """Send the next queued segment or session.finish when due.

        Invariants:
        * At most one segment response is in flight (serial commit).
        * Appends before session.updated or during an active response stay
          queued in FIFO order and are sent exactly once when idle.
        * session.finish is sent at most once, only when input is sealed and
          no active response or queued segment remains.
        """

        if self._active is not session or session.failed or session.closed:
            return
        if session.finish_sent or not session.session_updated:
            return
        if session.active_seq is not None:
            return
        if session.pending:
            segment = session.pending.popleft()
            append_event = {
                "event_id": self._next_event_id(session),
                "type": "input_text_buffer.append",
                "text": segment.text,
            }
            if not self._send(session, append_event):
                return
            commit_event = {
                "event_id": self._next_event_id(session),
                "type": "input_text_buffer.commit",
            }
            if not self._send(session, commit_event):
                return
            if self._active is not session or session.failed or session.closed:
                return
            session.active_seq = segment.seq
            session.response_id = None
            session.audio_done = False
            return
        if session.sealed:
            if not self._send(
                session,
                {
                    "event_id": self._next_event_id(session),
                    "type": "session.finish",
                },
            ):
                return
            session.finish_sent = True

    def _complete_segment(self, session: _ActiveSession) -> None:
        seq = session.active_seq
        if seq is None:
            self._abort_session(session, "protocol_error", "no active segment to complete")
            return
        session.active_seq = None
        session.response_id = None
        session.audio_done = False
        session.segment_ends_emitted += 1
        finish_due = session.sealed and len(session.pending) == 0
        if finish_due and not session.finish_sent:
            # Send finish before emitting end: an engine listener/consumer may
            # complete and stop the transport synchronously when end arrives.
            if not self._send(
                session,
                {
                    "event_id": self._next_event_id(session),
                    "type": "session.finish",
                },
            ):
                return
            session.finish_sent = True
        self._emit(
            session,
            TransportEvent(
                type="end", playback_id=session.request.playback_id, seq=seq
            ),
        )
        if self._active is session and not session.failed and not session.closed:
            self._maybe_advance(session)

    def _send(self, session: _ActiveSession, payload: dict) -> bool:
        if session.closed or session.failed or self._active is not session:
            return False
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        try:
            session.ws.send_text(raw)
        except Exception as exc:
            self._abort_session(
                session, "websocket_send_failed", type(exc).__name__
            )
            return False
        payload_type = payload.get("type")
        if isinstance(payload_type, str) and payload_type in _OBSERVER_CLIENT_EVENTS:
            self._notify_observer({"kind": "client_event", "name": payload_type})
            if payload_type == "session.finish":
                self._notify_observer({"kind": "handshake", "state": "finish_sent"})
        return True

    def _emit(self, session: _ActiveSession, event: TransportEvent) -> None:
        try:
            session.emit(event)
        except Exception:
            session.failed = True
            if self._active is session:
                self._active = None
            self._close_ws(session, 1011, "listener_error")

    def _abort_session(self, session: _ActiveSession, code: str, message: str) -> None:
        if session.failed:
            return
        session.failed = True
        self._notify_observer(
            {
                "kind": "abort",
                "code": code if code in _OBSERVER_ABORT_CODES else "other",
            }
        )
        self._emit(
            session,
            TransportEvent(
                type="error",
                playback_id=session.request.playback_id,
                code=code[:120],
                message=message[:300],
            ),
        )
        # If the listener/engine did not call stop() synchronously, release the
        # socket ourselves so a failed session never leaks.
        if self._active is session:
            self._active = None
            self._close_ws(session, 1011, "error")

    def _next_event_id(self, session: _ActiveSession) -> str:
        session.event_counter += 1
        return f"evt_{session.request.playback_id}_{session.event_counter}"

    def _close_ws(self, session: _ActiveSession, code: int, reason: str) -> None:
        if session.closed:
            return
        session.closed = True
        try:
            session.ws.close(code, reason[:123])
        except Exception:
            pass
        self._notify_observer({"kind": "handshake", "state": "websocket_closed"})

    @staticmethod
    def _stop_reason(reason: str) -> str:
        if not isinstance(reason, str) or not reason:
            return "stopped"
        return reason[:123]
