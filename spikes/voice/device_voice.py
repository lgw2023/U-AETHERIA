"""V13 explicit audio-device lifecycle and fault-recovery wrapper for V12.

V13 does not implement a new audio engine: each device generation owns a
fresh :class:`buffered_voice.BufferedVoiceSession` (therefore V12 adaptive
clock, V11 buffer/clock adapter, V10 strict duplex rendering/reference/echo,
V09 pipeline/playback/lip/receipts, and V06 offline native backend are reused
unchanged), fresh caller-provided TTS/ASR transports, and fresh resources.
Transitions terminate the old generation with one terminal receipt, cancel
input/ASR/VAD, zero lip/reset, clear odd bytes/buffer/resampler/adaptive/
echo-reference/barge bindings, and close all old resources (including V06
helper subprocesses). New sessions always start from empty state; old audio
or text is never replayed.

Ownership is enforced by strong immutable tokens/handles carrying a
per-instance owner id and monotonic lifecycle generation. Stale/foreign PCM,
clock/control calls, system events, playback handles, and late callbacks
cannot affect a reconnected/new device session or another DeviceVoiceSession.
"""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
import itertools
import math
from typing import Callable, Deque, Dict, List, Mapping, Optional, Tuple

from buffered_voice import BufferedVoiceSession
from voice_engine import PcmFormat
from voice_session import VoiceSessionError, VoiceSessionEvent


DEVICE_DIAGNOSTICS_SCHEMA = "v13.device-voice.diagnostics.v1"
DEVICE_TRANSITION_SCHEMA = "v13.device-transition.v1"
SUPPORTED_INPUT_FORMAT = PcmFormat(sample_rate=16000)
SUPPORTED_OUTPUT_FORMAT = PcmFormat(sample_rate=24000)
_RESERVED_OPTIONS = frozenset({"asr_transport", "tts_transport", "on_event"})
_OWNER_IDS = itertools.count(1)
_SESSION_UIDS = itertools.count(1)
_HOST_PCM_OBSERVER_CLAIM = object()

_COUNTER_KEYS = (
    "starts",
    "stops",
    "route_switches",
    "reconnects",
    "interrupt_starts",
    "interrupt_ends",
    "device_lost_events",
    "stream_disconnected_events",
    "foreign_device_rejections",
    "out_of_order_events",
    "stale_event_generation_rejections",
    "recoveries",
    "format_changes",
    "format_rejections",
    "clock_regressions",
    "clock_jumps",
    "revokes",
    "closes",
    "duplicate_events",
    "stale_callback_rejections",
    "stale_token_rejections",
    "foreign_token_rejections",
    "invalid_token_rejections",
    "callback_reentrant_rejections",
    "stale_handle_rejections",
    "foreign_handle_rejections",
    "invalid_handle_rejections",
    "session_creations",
    "session_creation_failures",
    "session_closures",
    "partial_init_cleanup_closed",
    "cleanup_errors",
    "terminal_receipts_total",
    "turns_started",
    "turns_completed",
    "turns_interrupted",
    "turns_cancelled",
    "turns_failed",
    "completed_consumed_frames_total",
    "interrupted_consumed_frames_total",
    "cancelled_consumed_frames_total",
    "failed_consumed_frames_total",
    "lip_audio_events",
    "lip_reset_events",
    "events_total",
    "events_vad",
    "events_barge_in",
    "events_transcript",
    "events_segment_receipt",
    "events_turn_receipt",
    "events_lip",
    "events_error",
    "nonfatal_errors",
    "other_errors",
)

_METRIC_KEYS = (
    "pushes_total",
    "accepted_samples_pushed_total",
    "advance_calls_total",
    "advance_ms_total",
    "drain_calls_total",
    "drain_ms_total",
    "consumed_frames_total",
    "lip_audio_events_total",
    "lip_reset_events_total",
    "accepted_samples_cleaned_total",
    "retired_samples_cleaned_total",
    "dropped_queued_samples_cleaned_total",
    "dropped_incomplete_bytes_cleaned_total",
    "rendered_frames_cleaned_total",
    "mapped_output_samples_cleaned_total",
    "underrun_frames_cleaned_total",
    "rendered_24k_frames_cleaned_total",
    "reference_16k_frames_cleaned_total",
    "echo_processed_frames_cleaned_total",
)


class DeviceVoiceError(VoiceSessionError):
    """Stable V13 lifecycle/ownership error code (no raw payloads)."""

    def __init__(
        self,
        code: str,
        detail: Optional[str] = None,
        transition: Optional[Dict[str, object]] = None,
    ) -> None:
        self.code = code
        self.detail = detail
        self.transition = transition
        text = "V13 device voice error: %s" % code
        if detail:
            text += " (%s)" % detail
        RuntimeError.__init__(self, text)


@dataclass(frozen=True)
class DeviceToken:
    """Opaque process-internal capability token.

    Valid only as the original object issued by the owning DeviceVoiceSession
    in this process. Reconstructing equal dataclass fields (for example with
    ``dataclasses.replace``) does not create a valid token; ``to_dict()`` is
    descriptive only and cannot be used to reconstruct identity.
    """

    owner_id: int
    device_id: str
    session_id: str
    route_id: str
    generation: int
    state: str

    def to_dict(self) -> Dict[str, object]:
        return {
            "owner_id": self.owner_id,
            "device_id": self.device_id,
            "session_id": self.session_id,
            "route_id": self.route_id,
            "generation": self.generation,
            "state": self.state,
        }


@dataclass(frozen=True)
class DevicePlaybackHandle:
    """Opaque process-internal playback handle bound to its issued token.

    ``token`` must be the original current DeviceToken object and the handle
    itself must be the original object returned by ``start_text_turn``.
    ``to_dict()`` is descriptive/diagnostic only.
    """

    token: DeviceToken
    playback_id: int
    turn_id: str

    @property
    def generation(self) -> int:
        if isinstance(self.token, DeviceToken):
            return self.token.generation
        return -1

    def to_dict(self) -> Dict[str, object]:
        return {
            "token": (
                self.token.to_dict()
                if isinstance(self.token, DeviceToken)
                else None
            ),
            "playback_id": self.playback_id,
            "turn_id": self.turn_id,
        }


def _strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _safe_code(value: object, default: str = "session_error") -> str:
    if not isinstance(value, str) or not value or len(value) > 64:
        return default
    if not all(ch.isalnum() or ch == "_" for ch in value):
        return default
    return value


def _safe_text(value: object, limit: int = 96) -> Optional[str]:
    if value is None:
        return None
    text = str(value)
    if len(text) > limit:
        text = text[:limit]
    return text


def _safe_float(value: object, default: float = 0.0) -> float:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        number = float(value)
        if math.isfinite(number):
            return number
    return default


def _as_int(value: object, default: int = 0) -> int:
    if _strict_int(value):
        return int(value)
    return default


def _select(
    source: object, keys: Tuple[str, ...]
) -> Dict[str, object]:
    if not isinstance(source, Mapping):
        return {}
    return {key: source.get(key) for key in keys if key in source}


class DeviceVoiceSession:
    """Own one audio device lifecycle around fresh V12 BufferedVoiceSession gens.

    Public operational calls require the current :class:`DeviceToken` (or a
    :class:`DevicePlaybackHandle` for text/playback handshake). ``stop``,
    ``revoke``, and ``close`` are device-level lifecycle methods; all other
    data/clock/control/system-event calls are token-gated.
    """

    def __init__(
        self,
        *,
        device_id: str,
        tts_transport_factory: Callable[[], object],
        asr_transport_factory: Callable[[], object],
        session_id: Optional[str] = None,
        scope_id: Optional[str] = None,
        route_id: str = "default",
        session_options: Optional[Mapping[str, object]] = None,
        input_format: Optional[PcmFormat] = None,
        output_format: Optional[PcmFormat] = None,
        max_clock_jump_ms: int = 1000,
        max_transitions: int = 64,
        max_receipts: int = 64,
        max_recent_errors: int = 16,
    ) -> None:
        if not isinstance(device_id, str) or not device_id:
            raise ValueError("device_id must be a non-empty string")
        if not callable(tts_transport_factory) or not callable(
            asr_transport_factory
        ):
            raise TypeError("transport factories must be callable")
        self._device_id = device_id
        self._session_id = session_id if session_id is not None else device_id
        self._scope_id = (
            scope_id if scope_id is not None else self._session_id
        )
        for name, value in (
            ("session_id", self._session_id),
            ("scope_id", self._scope_id),
            ("route_id", route_id),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError("%s must be a non-empty string" % name)
        if not _strict_int(max_clock_jump_ms) or max_clock_jump_ms <= 0:
            raise ValueError("max_clock_jump_ms must be a positive integer")
        for name, value in (
            ("max_transitions", max_transitions),
            ("max_receipts", max_receipts),
            ("max_recent_errors", max_recent_errors),
        ):
            if not _strict_int(value) or value <= 0:
                raise ValueError("%s must be a positive integer" % name)
        self._tts_transport_factory = tts_transport_factory
        self._asr_transport_factory = asr_transport_factory
        self._max_clock_jump_ms = max_clock_jump_ms
        self._max_transitions = max_transitions
        self._max_receipts = max_receipts
        self._max_recent_errors = max_recent_errors
        self._route_id = route_id
        self._owner_id = next(_OWNER_IDS)

        self._input_format = self._resolve_format(
            input_format, SUPPORTED_INPUT_FORMAT, "input"
        )
        self._output_format = self._resolve_format(
            output_format, SUPPORTED_OUTPUT_FORMAT, "output"
        )
        if session_options is None:
            options: Dict[str, object] = {}
        elif isinstance(session_options, Mapping):
            options = dict(session_options)
        else:
            raise TypeError("session_options must be a mapping or None")
        for reserved in _RESERVED_OPTIONS:
            if reserved in options:
                raise ValueError(
                    "session_options cannot override %s" % reserved
                )
        for identity_key, identity_value in (
            ("session_id", self._session_id),
            ("scope_id", self._scope_id),
        ):
            if (
                identity_key in options
                and options[identity_key] != identity_value
            ):
                raise ValueError(
                    "session_options %s conflicts with DeviceVoiceSession"
                    % identity_key
                )
            options[identity_key] = identity_value
        observer = options.get("frame_observer")
        if observer is not None and not callable(observer):
            raise TypeError("frame_observer must be callable or None")
        voice_enabled = options.get("voice_enabled", False)
        if not isinstance(voice_enabled, bool):
            raise TypeError("voice_enabled must be a bool")
        self._voice_enabled = voice_enabled
        options["voice_enabled"] = self._voice_enabled
        stateful_keys: List[str] = []
        for key, value in options.items():
            if key == "frame_observer":
                continue
            if hasattr(value, "closed") and callable(
                getattr(value, "close", None)
            ):
                if bool(getattr(value, "closed", False)):
                    raise DeviceVoiceError(
                        "stateful_option_closed", key
                    )
                stateful_keys.append(key)
        self._stateful_option_keys = tuple(stateful_keys)
        self._used_stateful_option_keys: set[str] = set()
        self._session_options = options

        self._state = "initialized"
        self._generation = 0
        self._token: Optional[DeviceToken] = None
        self._failure_code: Optional[str] = None
        self._revoked = False
        self._closed = False
        self._device_clock_ms = 0
        self._last_supplied_clock_ms: Optional[int] = None
        self._last_event_seq: Optional[int] = None
        self._last_event_observed_ms: Optional[int] = None
        self._session: Optional[BufferedVoiceSession] = None
        self._active_session_uid: Optional[int] = None
        self._session_transports: Optional[Tuple[object, object]] = None
        self._text_handle: Optional[object] = None
        self._wrapper_handle: Optional[DevicePlaybackHandle] = None
        self._input_finished = False
        self._external_call_depth = 0
        self._interrupt_loss_code: Optional[str] = None
        self._terminating_uid: Optional[int] = None
        self._termination_events: Deque[VoiceSessionEvent] = deque(maxlen=256)
        self._termination_terminal_receipt: Optional[Dict[str, object]] = None
        self._last_session_cleanup: Optional[Dict[str, object]] = None
        self._last_transition: Optional[Dict[str, object]] = None
        self._terminal_receipts: Deque[Dict[str, object]] = deque(
            maxlen=max_receipts
        )
        self._transition_history: Deque[Dict[str, object]] = deque(
            maxlen=max_transitions
        )
        self._recent_errors: Deque[str] = deque(maxlen=max_recent_errors)
        self._counters: Dict[str, int] = {
            key: 0 for key in _COUNTER_KEYS
        }
        self._metrics: Dict[str, float] = {
            key: 0 for key in _METRIC_KEYS
        }
        self._metrics["lip_max_value"] = 0.0
        self._max_lip_value = 0.0
        self._rendered_pcm_observer: Optional[
            Callable[[Dict[str, object]], None]
        ] = None
        self._rendered_pcm_claim: Optional[object] = None

    # ------------------------------------------------------------------ validation / counters
    def _resolve_format(
        self, value: Optional[PcmFormat], expected: PcmFormat, label: str
    ) -> PcmFormat:
        if value is None:
            return expected
        if not isinstance(value, PcmFormat):
            raise TypeError("%s_format must be a PcmFormat" % label)
        if value != expected:
            raise DeviceVoiceError(
                "format_unsupported", "%s_format_not_supported" % label
            )
        return value

    def _bump(self, key: str, amount: int = 1) -> None:
        if key in self._counters:
            self._counters[key] += amount
        else:
            self._counters["other_errors"] += 1

    def _bump_error(self, key: str) -> None:
        self._metrics[key] = self._metrics.get(key, 0) + 1

    def _record_error_code(self, code: object) -> None:
        safe = _safe_code(code, "error")
        self._recent_errors.append(safe)

    def _guard_not_reentrant(self) -> None:
        if self._external_call_depth > 0:
            self._bump("callback_reentrant_rejections")
            raise DeviceVoiceError("callback_reentrant")

    def set_rendered_pcm_observer(
        self,
        observer: Optional[Callable[[Dict[str, object]], None]],
    ) -> None:
        """Explicit manual host install/clear of opt-in rendered PCM observer.

        V17 auto_pcm_output uses ``claim_rendered_pcm_observer`` for
        exclusive ownership. A host cannot silently overwrite/clear an
        active claim owned by another caller (and claim never overwrites a
        host-installed observer); ``release_rendered_pcm_observer`` only
        clears the exact claim returned to its owner.
        """

        if observer is not None and not callable(observer):
            raise TypeError(
                "rendered_pcm_observer must be callable or None"
            )
        self._guard_not_reentrant()
        if (
            self._rendered_pcm_claim is not None
            and self._rendered_pcm_claim is not _HOST_PCM_OBSERVER_CLAIM
        ):
            raise DeviceVoiceError(
                "pcm_observer_owned",
                "rendered_pcm_observer_claimed",
            )
        new_claim = (
            _HOST_PCM_OBSERVER_CLAIM if observer is not None else None
        )
        old_observer = self._rendered_pcm_observer
        old_claim = self._rendered_pcm_claim
        self._rendered_pcm_observer = observer
        self._rendered_pcm_claim = new_claim
        session = self._session
        if session is not None:
            try:
                self._call_external(
                    session.set_rendered_pcm_observer,
                    self._dispatch_rendered_pcm_observer
                    if observer is not None
                    else None,
                )
            except Exception:
                self._rendered_pcm_observer = old_observer
                self._rendered_pcm_claim = old_claim
                raise

    def claim_rendered_pcm_observer(
        self,
        observer: Callable[[Dict[str, object]], None],
    ) -> object:
        """Exclusively claim opt-in rendered PCM observer ownership.

        Fails with ``pcm_observer_owned`` if any observer (host or other
        claimant) is already installed; never silently replaces it. Returns
        an opaque claim required by ``release_rendered_pcm_observer``.
        """

        if not callable(observer):
            raise TypeError(
                "rendered_pcm_observer must be callable or None"
            )
        self._guard_not_reentrant()
        if self._rendered_pcm_observer is not None:
            raise DeviceVoiceError(
                "pcm_observer_owned",
                "rendered_pcm_observer_already_installed",
            )
        claim = object()
        self._rendered_pcm_observer = observer
        self._rendered_pcm_claim = claim
        session = self._session
        if session is not None:
            try:
                self._call_external(
                    session.set_rendered_pcm_observer,
                    self._dispatch_rendered_pcm_observer,
                )
            except Exception:
                self._rendered_pcm_observer = None
                self._rendered_pcm_claim = None
                raise
        return claim

    def release_rendered_pcm_observer(self, claim: object) -> bool:
        """Release only the exact claim owned by caller; foreign claims no-op."""

        self._guard_not_reentrant()
        if (
            claim is None
            or claim is _HOST_PCM_OBSERVER_CLAIM
            or claim is not self._rendered_pcm_claim
        ):
            return False
        self._rendered_pcm_observer = None
        self._rendered_pcm_claim = None
        session = self._session
        if session is not None:
            try:
                self._call_external(
                    session.set_rendered_pcm_observer, None
                )
            except Exception:
                pass
        return True

    def _dispatch_rendered_pcm_observer(
        self, metadata: Dict[str, object]
    ) -> None:
        observer = self._rendered_pcm_observer
        if observer is not None:
            self._call_external(observer, metadata)

    @contextmanager
    def _external_scope(self):
        """Mark wrapper-owned external code as read-only reentrant boundary."""

        self._external_call_depth += 1
        try:
            yield
        finally:
            self._external_call_depth -= 1

    def _call_external(self, func: Callable[..., object], *args: object, **kwargs: object) -> object:
        with self._external_scope():
            return func(*args, **kwargs)

    def _validate_event_envelope(
        self,
        operation: str,
        *,
        device_id: Optional[str],
        event_seq: Optional[int],
        observed_ms: Optional[int],
        lifecycle_generation: Optional[int] = None,
    ) -> None:
        if lifecycle_generation is not None:
            if (
                not _strict_int(lifecycle_generation)
                or lifecycle_generation < 0
            ):
                raise DeviceVoiceError("invalid_argument", operation)
            if lifecycle_generation != self._generation:
                self._bump("stale_event_generation_rejections")
                raise DeviceVoiceError(
                    "stale_generation", "event_generation"
                )
        if device_id is not None:
            if not isinstance(device_id, str) or not device_id:
                raise DeviceVoiceError("invalid_argument", operation)
            if device_id != self._device_id:
                self._bump("foreign_device_rejections")
                raise DeviceVoiceError("foreign_device", operation)
        if event_seq is not None:
            if not _strict_int(event_seq) or event_seq < 0:
                raise DeviceVoiceError("invalid_event_seq", operation)
            if self._last_event_seq is not None:
                if event_seq == self._last_event_seq:
                    self._bump("duplicate_events")
                    raise DeviceVoiceError("duplicate_event", operation)
                if event_seq < self._last_event_seq:
                    self._bump("out_of_order_events")
                    raise DeviceVoiceError("out_of_order_event", operation)
        if observed_ms is not None:
            if not _strict_int(observed_ms) or observed_ms < 0:
                raise DeviceVoiceError("invalid_observed_ms", operation)
            if (
                self._last_event_observed_ms is not None
                and observed_ms < self._last_event_observed_ms
            ):
                self._bump("out_of_order_events")
                raise DeviceVoiceError("out_of_order_event", operation)

    def _commit_event_envelope(
        self,
        event_seq: Optional[int],
        observed_ms: Optional[int],
    ) -> None:
        if event_seq is not None:
            self._last_event_seq = int(event_seq)
        if observed_ms is not None:
            self._last_event_observed_ms = int(observed_ms)

    @staticmethod
    def _validate_route_arg(
        route_id: Optional[str], *, required: bool = False
    ) -> None:
        if route_id is None:
            if required:
                raise ValueError("route_id must be a non-empty string")
            return
        if not isinstance(route_id, str) or not route_id:
            raise ValueError("route_id must be a non-empty string")

    def _requested_formats(
        self,
        input_format: Optional[PcmFormat],
        output_format: Optional[PcmFormat],
    ) -> Tuple[PcmFormat, PcmFormat]:
        self._validate_format_types(input_format, output_format)
        requested_input = (
            input_format if input_format is not None else self._input_format
        )
        requested_output = (
            output_format
            if output_format is not None
            else self._output_format
        )
        if requested_input != SUPPORTED_INPUT_FORMAT:
            raise DeviceVoiceError(
                "format_unsupported", "input_format_not_supported"
            )
        if requested_output != SUPPORTED_OUTPUT_FORMAT:
            raise DeviceVoiceError(
                "format_unsupported", "output_format_not_supported"
            )
        return requested_input, requested_output

    @staticmethod
    def _validate_format_types(
        input_format: Optional[PcmFormat],
        output_format: Optional[PcmFormat],
    ) -> None:
        if input_format is not None and not isinstance(
            input_format, PcmFormat
        ):
            raise TypeError("input_format must be a PcmFormat or None")
        if output_format is not None and not isinstance(
            output_format, PcmFormat
        ):
            raise TypeError("output_format must be a PcmFormat or None")

    def _reject_unsupported_format(
        self,
        operation: str,
        detail: str,
        event_seq: Optional[int],
        observed_ms: Optional[int],
    ) -> None:
        self._bump("format_rejections")
        if self._state == "running" and self._session is not None:
            self._commit_event_envelope(event_seq, observed_ms)
            receipt, cleanup = self._terminate_current_session(
                reason="format_unsupported", terminal_mode="interrupt"
            )
            self._failure_code = "format_unsupported"
            self._set_state_token("error")
            transition = self._record_transition(
                operation,
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="format_unsupported",
            )
            raise DeviceVoiceError(
                "format_unsupported", detail, transition
            ) from None
        transition = self._record_transition(
            operation,
            duplicate=False,
            terminal_receipt=None,
            cleanup=self._no_session_cleanup(),
            failure_code="format_unsupported",
        )
        raise DeviceVoiceError(
            "format_unsupported", detail, transition
        ) from None

    def _make_token(self, state: str) -> DeviceToken:
        return DeviceToken(
            owner_id=self._owner_id,
            device_id=self._device_id,
            session_id=self._session_id,
            route_id=self._route_id,
            generation=self._generation,
            state=state,
        )

    def _set_state_token(
        self, state: str, *, route_id: Optional[str] = None
    ) -> DeviceToken:
        if route_id is not None:
            self._route_id = route_id
        self._generation += 1
        self._state = state
        if state != "interrupted":
            self._interrupt_loss_code = None
        self._token = self._make_token(state)
        return self._token

    def _validate_token(
        self,
        token: object,
        allowed_states: Tuple[str, ...],
        operation: str,
    ) -> DeviceToken:
        self._guard_not_reentrant()
        if not isinstance(token, DeviceToken):
            self._bump("invalid_token_rejections")
            raise DeviceVoiceError("invalid_token", operation)
        if (
            token.owner_id != self._owner_id
            or token.device_id != self._device_id
            or token.session_id != self._session_id
        ):
            self._bump("foreign_token_rejections")
            raise DeviceVoiceError("foreign_token", operation)
        if self._state in ("closed", "revoked"):
            raise DeviceVoiceError(self._state, operation)
        if self._token is None or token is not self._token:
            self._bump("stale_token_rejections")
            raise DeviceVoiceError("stale_generation", operation)
        if self._state not in allowed_states:
            if self._state == "interrupted":
                raise DeviceVoiceError("device_interrupted", operation)
            if self._state in ("initialized", "stopped", "error"):
                raise DeviceVoiceError("device_not_running", operation)
            raise DeviceVoiceError("invalid_state", operation)
        return token

    def _validate_running_token(
        self, token: object, operation: str
    ) -> DeviceToken:
        return self._validate_token(token, ("running",), operation)

    def _validate_handle(
        self, handle: object, operation: str
    ) -> object:
        self._guard_not_reentrant()
        if not isinstance(handle, DevicePlaybackHandle):
            self._bump("invalid_handle_rejections")
            raise DeviceVoiceError("invalid_playback_handle", operation)
        token = handle.token
        if not isinstance(token, DeviceToken):
            self._bump("invalid_handle_rejections")
            raise DeviceVoiceError(
                "invalid_playback_handle", operation
            )
        if (
            token.owner_id != self._owner_id
            or token.device_id != self._device_id
            or token.session_id != self._session_id
        ):
            self._bump("foreign_handle_rejections")
            raise DeviceVoiceError("foreign_playback_handle", operation)
        if self._state in ("closed", "revoked"):
            raise DeviceVoiceError(self._state, operation)
        if (
            self._state != "running"
            or self._token is None
            or token is not self._token
            or self._wrapper_handle is None
            or handle is not self._wrapper_handle
            or self._session is None
        ):
            self._bump("stale_handle_rejections")
            raise DeviceVoiceError("stale_playback_handle", operation)
        session = self._session
        active = self._call_external(
            lambda: session.active_playback_handle
        )
        if (
            active is None
            or self._text_handle is None
            or active is not self._text_handle
            or handle.playback_id != active.playback_id
            or handle.turn_id != active.turn_id
        ):
            self._bump("stale_handle_rejections")
            raise DeviceVoiceError("stale_playback_handle", operation)
        return self._text_handle

    def _match_control_handle(
        self, handle: object, operation: str
    ) -> Optional[object]:
        """Exact-match optional delayed playback control handle.

        Invalid/foreign handles still raise ownership errors. A stale or
        non-current handle of the same device returns None so a delayed
        interrupt/cancel returns False without touching a newer turn.
        """

        self._guard_not_reentrant()
        if not isinstance(handle, DevicePlaybackHandle):
            self._bump("invalid_handle_rejections")
            raise DeviceVoiceError("invalid_playback_handle", operation)
        token = handle.token
        if not isinstance(token, DeviceToken):
            self._bump("invalid_handle_rejections")
            raise DeviceVoiceError(
                "invalid_playback_handle", operation
            )
        if (
            token.owner_id != self._owner_id
            or token.device_id != self._device_id
            or token.session_id != self._session_id
        ):
            self._bump("foreign_handle_rejections")
            raise DeviceVoiceError("foreign_playback_handle", operation)
        if (
            self._state != "running"
            or self._token is None
            or token is not self._token
            or self._wrapper_handle is None
            or handle is not self._wrapper_handle
            or self._session is None
        ):
            self._bump("stale_handle_rejections")
            return None
        session = self._session
        active = self._call_external(
            lambda: session.active_playback_handle
        )
        if (
            active is None
            or self._text_handle is None
            or active is not self._text_handle
            or handle.playback_id != active.playback_id
            or handle.turn_id != active.turn_id
        ):
            self._bump("stale_handle_rejections")
            return None
        return self._text_handle

    # ------------------------------------------------------------------ event callback / receipts
    def _receipt_from_event(self, event: VoiceSessionEvent) -> Optional[Dict[str, object]]:
        if getattr(event, "type", None) != "turn_receipt":
            return None
        if getattr(event, "terminal", None) is not True:
            return None
        return {
            "generation": self._generation,
            "playback_id": _as_int(getattr(event, "playback_id", None), 0),
            "turn_id": _safe_text(getattr(event, "turn_id", None)),
            "state": _safe_text(getattr(event, "state", None)),
            "terminal": True,
            "reason": _safe_text(getattr(event, "reason", None)),
            "consumed_frames": _as_int(
                getattr(event, "consumed_frames", 0), 0
            ),
            "position_ms": round(
                _safe_float(getattr(event, "position_ms", 0.0)), 3
            ),
            "error_code": _safe_text(
                getattr(event, "error_code", None)
            ),
        }

    def _record_event(
        self, event: VoiceSessionEvent, *, terminating: bool
    ) -> None:
        etype = getattr(event, "type", None)
        self._bump("events_total")
        type_key = {
            "vad": "events_vad",
            "barge_in": "events_barge_in",
            "transcript": "events_transcript",
            "segment_receipt": "events_segment_receipt",
            "turn_receipt": "events_turn_receipt",
            "lip": "events_lip",
            "error": "events_error",
        }.get(etype, "other_errors")
        self._bump(type_key)
        if etype == "lip":
            state = getattr(event, "state", None)
            if state == "audio":
                self._bump("lip_audio_events")
                self._metrics["lip_audio_events_total"] += 1
            elif state == "reset":
                self._bump("lip_reset_events")
                self._metrics["lip_reset_events_total"] += 1
            value = _safe_float(getattr(event, "lip_value", 0.0))
            if value > self._max_lip_value:
                self._max_lip_value = value
        elif etype == "error":
            self._record_error_code(getattr(event, "error_code", "error"))
        elif etype == "turn_receipt":
            receipt = self._receipt_from_event(event)
            if receipt is not None:
                self._terminal_receipts.append(dict(receipt))
                self._bump("terminal_receipts_total")
                state = str(receipt.get("state"))
                if state == "completed":
                    self._bump("turns_completed")
                elif state == "interrupted":
                    self._bump("turns_interrupted")
                elif state == "cancelled":
                    self._bump("turns_cancelled")
                elif state == "failed":
                    self._bump("turns_failed")
                consumed = _as_int(receipt.get("consumed_frames"), 0)
                self._metrics["consumed_frames_total"] += consumed
                consumed_key = {
                    "completed": "completed_consumed_frames_total",
                    "interrupted": "interrupted_consumed_frames_total",
                    "cancelled": "cancelled_consumed_frames_total",
                    "failed": "failed_consumed_frames_total",
                }.get(state)
                if consumed_key is not None:
                    self._bump(consumed_key, consumed)
                if terminating:
                    self._termination_terminal_receipt = dict(receipt)
                if self._wrapper_handle is not None and (
                    self._wrapper_handle.playback_id
                    == receipt.get("playback_id")
                    and self._wrapper_handle.turn_id
                    == receipt.get("turn_id")
                ):
                    self._text_handle = None
                    self._wrapper_handle = None

    def _on_internal_event(
        self,
        session_uid: int,
        generation: int,
        event: VoiceSessionEvent,
    ) -> None:
        with self._external_scope():
            if self._terminating_uid == session_uid:
                self._termination_events.append(event)
                self._record_event(event, terminating=True)
                return
            if (
                self._active_session_uid == session_uid
                and generation == self._generation
                and self._state in ("running", "interrupted")
                and not self._closed
            ):
                self._record_event(event, terminating=False)
                return
            self._bump("stale_callback_rejections")

    # ------------------------------------------------------------------ session construction / cleanup
    def _close_partial_resource(self, resource: object) -> bool:
        if resource is None:
            return False
        close = getattr(resource, "close", None)
        if not callable(close):
            return False
        try:
            self._call_external(close)
        except Exception:
            self._bump("cleanup_errors")
            return False
        if hasattr(resource, "closed") and not bool(
            getattr(resource, "closed", False)
        ):
            self._bump("cleanup_errors")
            return False
        self._bump("partial_init_cleanup_closed")
        return True

    def _map_init_exception(self, exc: BaseException) -> Tuple[str, Dict[str, object]]:
        raw_code = getattr(exc, "code", None)
        code = _safe_code(raw_code, "session_init_failed")
        cleanup = {
            "partial_init": True,
            "partial_cleanup_errors": 0,
        }
        return code, cleanup

    def _create_session(
        self,
        *,
        operation: str,
        route_id: Optional[str],
        input_format: Optional[PcmFormat],
        output_format: Optional[PcmFormat],
    ) -> DeviceToken:
        # Validate requested formats before touching old state/resources when
        # called for pure lifecycle creation; callers that must safely stop old
        # resources handle format rejection before calling this helper.
        self._resolve_format(
            input_format, self._input_format, "input"
        )
        self._resolve_format(
            output_format, self._output_format, "output"
        )
        if route_id is not None:
            self._route_id = route_id
        new_generation = self._generation + 1
        session_uid = next(_SESSION_UIDS)
        tts: object = None
        asr: object = None
        partial_closed = 0
        cleanup_errors_before = self._counters["cleanup_errors"]
        try:
            options = dict(self._session_options)
            options["voice_enabled"] = self._voice_enabled
            for key in self._stateful_option_keys:
                value = options.get(key)
                if hasattr(value, "closed") and bool(
                    getattr(value, "closed", False)
                ):
                    raise DeviceVoiceError(
                        "stateful_option_closed", key
                    )
                if key in self._used_stateful_option_keys:
                    raise DeviceVoiceError(
                        "stateful_option_reuse", key
                    )
            tts = self._call_external(self._tts_transport_factory)
            asr = self._call_external(self._asr_transport_factory)
            if tts is None or asr is None:
                raise RuntimeError("transport factory returned None")
            user_observer = options.get("frame_observer")
            if user_observer is not None:
                def wrapped_observer(
                    frame: bytes,
                    meta: Dict[str, object],
                    _user=user_observer,
                ) -> None:
                    self._call_external(_user, frame, meta)

                options["frame_observer"] = wrapped_observer
            options["on_event"] = (
                lambda event, uid=session_uid, gen=new_generation:
                self._on_internal_event(uid, gen, event)
            )
            for key in self._stateful_option_keys:
                self._used_stateful_option_keys.add(key)
            session = self._call_external(
                lambda: BufferedVoiceSession(
                    asr_transport=asr,
                    tts_transport=tts,
                    **options,
                )
            )
        except Exception as exc:
            for resource in (tts, asr):
                if resource is not None and self._close_partial_resource(
                    resource
                ):
                    partial_closed += 1
            self._bump("session_creation_failures")
            code, cleanup = self._map_init_exception(exc)
            partial_errors = (
                self._counters["cleanup_errors"] - cleanup_errors_before
            )
            cleanup.update(
                {
                    "partial_cleanup_errors": partial_errors,
                    "partial_resources_closed": partial_closed,
                    "session_closed": True,
                    "close_errors": partial_errors,
                    "cleanup_errors": partial_errors,
                    "cleanup_ok": partial_errors == 0,
                    "cleanup_failed": partial_errors > 0,
                    "no_active_session": True,
                }
            )
            self._failure_code = code
            token = self._set_state_token("error")
            transition = self._record_transition(
                operation,
                duplicate=False,
                terminal_receipt=None,
                cleanup=cleanup,
                failure_code=code,
            )
            raise DeviceVoiceError(code, operation, transition) from None
        if self._rendered_pcm_observer is not None:
            try:
                self._call_external(
                    session.set_rendered_pcm_observer,
                    self._dispatch_rendered_pcm_observer,
                )
            except Exception:
                for resource in (tts, asr):
                    self._close_partial_resource(resource)
                try:
                    session.close()
                except Exception:
                    pass
                raise
        self._session = session
        self._active_session_uid = session_uid
        self._session_transports = (tts, asr)
        self._text_handle = None
        self._wrapper_handle = None
        self._device_clock_ms = 0
        self._last_supplied_clock_ms = None
        self._input_finished = False
        self._failure_code = None
        self._bump("session_creations")
        token = self._set_state_token("running")
        return token

    def _extract_cleanup(
        self,
        session: BufferedVoiceSession,
        *,
        cancelled_input: int,
        action_result: object,
        wrapper_close_errors: int,
        partial_cleanup: Optional[Dict[str, object]] = None,
    ) -> Dict[str, object]:
        local_errors = int(wrapper_close_errors)
        session_closed = False
        cleanup: Dict[str, object] = {
            "session_closed": False,
            "close_errors": 0,
            "cleanup_errors": 0,
            "cleanup_ok": False,
            "cleanup_failed": True,
            "cancelled_input_count": int(cancelled_input),
            "action_result": bool(action_result)
            if isinstance(action_result, bool)
            else None,
            "active_turn_terminated": bool(
                action_result is True
                or self._termination_terminal_receipt is not None
            ),
        }
        if partial_cleanup is not None:
            cleanup["partial_init"] = dict(partial_cleanup)
        try:
            session_closed = bool(self._call_external(lambda: session.closed))
        except Exception:
            session_closed = False
            local_errors += 1
        cleanup["session_closed"] = session_closed
        transport_stop_errors = 0
        try:
            diag = self._call_external(session.diagnostics)
            local_errors += _as_int(diag.get("close_errors"), 0)
            playback_diag = diag.get("playback", {})
            if isinstance(playback_diag, Mapping):
                transport_stop_errors = _as_int(
                    playback_diag.get("transport_stop_errors"), 0
                )
                local_errors += transport_stop_errors
            asr_diag = diag.get("asr", {})
            if isinstance(asr_diag, Mapping):
                cleanup["asr_closed"] = bool(asr_diag.get("closed", False))
                if asr_diag.get("closed") is False:
                    local_errors += 1
        except Exception:
            local_errors += 1
        cleanup["transport_stop_errors"] = transport_stop_errors
        buffer_summary: Dict[str, object] = {}
        try:
            buffer_diag = self._call_external(session.buffer_diagnostics)
            acct = buffer_diag.get("input_accounting", {})
            frames = buffer_diag.get("frames", {})
            resampler = buffer_diag.get("resampler", {})
            adaptive = buffer_diag.get("adaptive", {})
            clock = buffer_diag.get("output_clock", {})
            if isinstance(acct, Mapping):
                buffer_summary["input_accounting"] = _select(
                    acct,
                    (
                        "accepted_samples_total",
                        "retired_samples_total",
                        "dropped_queued_samples_total",
                        "dropped_incomplete_bytes_total",
                        "buffered_samples",
                        "overflow_rejections",
                        "sample_conservation_ok",
                        "byte_conservation_ok",
                        "output_sample_partition_ok",
                        "clock_accounting_ok",
                        "queue_peak_samples",
                    ),
                )
                self._metrics["accepted_samples_cleaned_total"] += _as_int(
                    acct.get("accepted_samples_total"), 0
                )
                self._metrics["retired_samples_cleaned_total"] += _as_int(
                    acct.get("retired_samples_total"), 0
                )
                self._metrics["dropped_queued_samples_cleaned_total"] += (
                    _as_int(acct.get("dropped_queued_samples_total"), 0)
                )
                self._metrics["dropped_incomplete_bytes_cleaned_total"] += (
                    _as_int(acct.get("dropped_incomplete_bytes_total"), 0)
                )
            if isinstance(frames, Mapping):
                buffer_summary["frames"] = _select(
                    frames,
                    (
                        "rendered_total",
                        "output_samples_total",
                        "mapped_output_samples_total",
                        "underrun_frames_total",
                        "tail_flush_frames_total",
                        "tail_pad_samples_total",
                    ),
                )
                self._metrics["rendered_frames_cleaned_total"] += _as_int(
                    frames.get("rendered_total"), 0
                )
                self._metrics[
                    "mapped_output_samples_cleaned_total"
                ] += _as_int(frames.get("mapped_output_samples_total"), 0)
                self._metrics["underrun_frames_cleaned_total"] += _as_int(
                    frames.get("underrun_frames_total"), 0
                )
            if isinstance(resampler, Mapping):
                buffer_summary["resampler"] = _select(
                    resampler,
                    (
                        "source_position_scaled",
                        "position_advance_scaled_total",
                        "correction_scaled",
                        "correction_direction",
                        "effective_clock_ppm",
                        "position_identity_ok",
                    ),
                )
            if isinstance(adaptive, Mapping):
                buffer_summary["adaptive"] = _select(
                    adaptive,
                    (
                        "enabled",
                        "mode",
                        "state",
                        "frozen",
                        "locked",
                        "lock_reason",
                        "generation",
                        "estimate_ppm",
                        "raw_estimate_ppm",
                        "effective_ppm",
                        "trim_ppm",
                        "lock_events",
                        "reacquire_events",
                        "rejection_events",
                        "stall_events",
                        "underrun_events",
                        "out_of_range_events",
                    ),
                )
            if isinstance(clock, Mapping):
                buffer_summary["output_clock"] = _select(
                    clock,
                    (
                        "requested_ms_total",
                        "rendered_ms_total",
                        "remainder_ms",
                        "drain_ms_total",
                    ),
                )
        except Exception:
            buffer_summary["error"] = "buffer_diagnostics_unavailable"
        cleanup["buffer"] = buffer_summary
        duplex_summary: Dict[str, object] = {}
        native_cleanup_failed = False
        try:
            duplex_diag = self._call_external(session.duplex_diagnostics)
            sink = duplex_diag.get("sink", {})
            if not isinstance(sink, Mapping):
                sink = {}
            cleanup_sink = sink.get("cleanup", {})
            if not isinstance(cleanup_sink, Mapping):
                cleanup_sink = {}
            native_cleanup = _select(
                cleanup_sink,
                (
                    "helper_started",
                    "helper_exited",
                    "helper_exit_code",
                    "shutdown_acknowledged",
                    "pipes_closed",
                    "cleanup_errors",
                    "aborted",
                    "closed",
                    "queue_empty",
                ),
            )
            if cleanup_sink:
                native_errors = _as_int(
                    cleanup_sink.get("cleanup_errors"), 0
                )
                local_errors += native_errors
                helper_failed = bool(
                    cleanup_sink.get("helper_started") is True
                    and (
                        cleanup_sink.get("helper_exited") is not True
                        or cleanup_sink.get("helper_exit_code") != 0
                        or cleanup_sink.get("aborted") is True
                        or cleanup_sink.get("queue_empty") is False
                        or cleanup_sink.get("shutdown_acknowledged") is False
                        or cleanup_sink.get("pipes_closed") is False
                    )
                )
                if native_errors > 0 or helper_failed:
                    native_cleanup_failed = True
                    if native_errors == 0:
                        local_errors += 1
            native_metrics = _select(
                sink,
                (
                    "rendered_frames_total",
                    "source_frames_consumed_total",
                    "native_sample_time_continuous",
                    "native_sample_time_mismatch_count",
                    "native_max_abs_waveform_error_lsb",
                    "failed",
                    "closed",
                ),
            )
            duplex_summary = {
                "render_backend": duplex_diag.get("render_backend"),
                "closed": duplex_diag.get("closed"),
                "failed": duplex_diag.get("failed"),
                "failure_code": duplex_diag.get("failure_code"),
                "steps_completed": duplex_diag.get("steps_completed"),
                "drain_ticks_completed": duplex_diag.get(
                    "drain_ticks_completed"
                ),
                "rendered_24k_frames_total": duplex_diag.get(
                    "rendered_24k_frames_total"
                ),
                "reference_16k_frames_total": duplex_diag.get(
                    "reference_16k_frames_total"
                ),
                "echo": _select(
                    duplex_diag.get("echo", {}),
                    (
                        "requested_enabled",
                        "effective_enabled",
                        "generation",
                        "processed_frames",
                        "bypass_frames",
                        "echo_error",
                    ),
                ),
                "clock": _select(
                    duplex_diag.get("clock", {}),
                    ("engine_now_ms", "asr_now_ms", "unified"),
                ),
                "sink": {
                    "closed": sink.get("closed"),
                    "rendered_frames_total": sink.get(
                        "rendered_frames_total"
                    ),
                    "source_frames_consumed_total": sink.get(
                        "source_frames_consumed_total"
                    ),
                    "native_cleanup": native_cleanup,
                    "native_metrics": native_metrics,
                },
            }
            self._metrics[
                "rendered_24k_frames_cleaned_total"
            ] += _as_int(
                duplex_diag.get("rendered_24k_frames_total"), 0
            )
            self._metrics[
                "reference_16k_frames_cleaned_total"
            ] += _as_int(
                duplex_diag.get("reference_16k_frames_total"), 0
            )
            echo_info = duplex_diag.get("echo", {})
            if isinstance(echo_info, Mapping):
                self._metrics[
                    "echo_processed_frames_cleaned_total"
                ] += _as_int(echo_info.get("processed_frames"), 0)
        except Exception:
            duplex_summary["error"] = "duplex_diagnostics_unavailable"
        cleanup["duplex"] = duplex_summary
        try:
            cleanup["current_mouth"] = round(
                _safe_float(
                    self._call_external(lambda: session.current_mouth)
                ),
                6,
            )
            cleanup["lip_zero"] = abs(
                _safe_float(
                    self._call_external(lambda: session.current_mouth)
                )
            ) <= 1e-12
        except Exception:
            cleanup["current_mouth"] = None
            cleanup["lip_zero"] = False
            local_errors += 1
        for label, attr in (
            ("echo_closed", "echo_processor"),
            ("lip_closed", "lip_processor"),
            ("barge_closed", "barge_in_controller"),
        ):
            try:
                proc = self._call_external(
                    lambda attr=attr: getattr(session, attr)
                )
                cleanup[label] = bool(
                    getattr(proc, "closed", False)
                ) if proc is not None else True
            except Exception:
                cleanup[label] = None
        transports = self._session_transports
        if transports is not None:
            tts, asr = transports
            resource_flags: Dict[str, object] = {}
            for label, resource in (("tts", tts), ("asr", asr)):
                has_closed_attr = hasattr(resource, "closed")
                closed_value = bool(
                    getattr(resource, "closed", False)
                )
                if (
                    has_closed_attr
                    and not closed_value
                    and callable(getattr(resource, "close", None))
                ):
                    try:
                        self._call_external(resource.close)
                        closed_value = bool(
                            getattr(resource, "closed", True)
                        )
                    except Exception:
                        local_errors += 1
                        closed_value = False
                elif has_closed_attr and not closed_value:
                    local_errors += 1
                resource_flags[label] = (
                    closed_value if has_closed_attr else None
                )
            cleanup["resources_closed"] = resource_flags
        cleanup["close_errors"] = local_errors
        cleanup["cleanup_errors"] = local_errors
        cleanup_ok = bool(
            session_closed
            and local_errors == 0
            and not native_cleanup_failed
            and not any(
                value is False
                for value in cleanup.get("resources_closed", {}).values()
            )
        )
        cleanup["cleanup_ok"] = cleanup_ok
        cleanup["cleanup_failed"] = not cleanup_ok
        if local_errors > 0:
            self._bump("cleanup_errors", local_errors)
        return cleanup

    def _terminate_current_session(
        self,
        *,
        reason: str,
        terminal_mode: str,
        terminal_receipt_hint: Optional[Dict[str, object]] = None,
    ) -> Tuple[Optional[Dict[str, object]], Dict[str, object]]:
        session = self._session
        uid = self._active_session_uid
        if session is None:
            return terminal_receipt_hint, self._no_session_cleanup()
        self._terminating_uid = uid
        self._termination_events.clear()
        self._termination_terminal_receipt = None
        cancelled = 0
        action_result: object = None
        wrapper_close_errors = 0
        try:
            was_closed = False
            try:
                was_closed = bool(
                    self._call_external(lambda: session.closed)
                )
            except Exception:
                wrapper_close_errors += 1
                was_closed = False
            if not was_closed:
                if terminal_mode == "revoke":
                    try:
                        self._call_external(session.revoke, reason)
                    except Exception:
                        wrapper_close_errors += 1
                else:
                    try:
                        cancelled = int(
                            self._call_external(
                                session.cancel_input, reason
                            )
                        )
                    except Exception:
                        wrapper_close_errors += 1
                    try:
                        if terminal_mode == "cancel":
                            action_result = bool(
                                self._call_external(
                                    session.cancel_playback, reason
                                )
                            )
                        else:
                            action_result = bool(
                                self._call_external(
                                    session.interrupt_playback, reason
                                )
                            )
                    except Exception:
                        wrapper_close_errors += 1
                try:
                    self._call_external(session.close)
                except Exception:
                    wrapper_close_errors += 1
                try:
                    closed_now = bool(
                        self._call_external(lambda: session.closed)
                    )
                except Exception:
                    closed_now = False
                if not closed_now:
                    wrapper_close_errors += 1
                    try:
                        self._call_external(session.close)
                    except Exception:
                        wrapper_close_errors += 1
            else:
                # Session may already be fail-closed by underlying V10/V11.
                try:
                    cancelled = int(
                        self._call_external(session.cancel_input, reason)
                    )
                except Exception:
                    pass
            cleanup = self._extract_cleanup(
                session,
                cancelled_input=cancelled,
                action_result=action_result,
                wrapper_close_errors=wrapper_close_errors,
            )
            terminal_receipt = (
                self._termination_terminal_receipt
                or terminal_receipt_hint
            )
            if terminal_receipt is not None:
                cleanup["terminal_receipt_in_termination"] = True
                cleanup["active_turn_terminated"] = True
            self._bump("session_closures")
            self._last_session_cleanup = dict(cleanup)
            return (
                dict(terminal_receipt)
                if terminal_receipt is not None
                else None,
                cleanup,
            )
        finally:
            self._terminating_uid = None
            self._termination_events.clear()
            self._termination_terminal_receipt = None
            self._session = None
            self._active_session_uid = None
            self._session_transports = None
            self._text_handle = None
            self._wrapper_handle = None
            self._device_clock_ms = 0
            self._last_supplied_clock_ms = None
            self._input_finished = False

    def _record_transition(
        self,
        operation: str,
        *,
        duplicate: bool,
        terminal_receipt: Optional[Dict[str, object]],
        cleanup: Dict[str, object],
        failure_code: Optional[str] = None,
    ) -> Dict[str, object]:
        cleanup_ok = bool(
            cleanup.get(
                "cleanup_ok",
                int(cleanup.get("close_errors") or 0) == 0,
            )
        )
        transition: Dict[str, object] = {
            "schema": DEVICE_TRANSITION_SCHEMA,
            "operation": operation,
            "state": self._state,
            "generation": self._generation,
            "device_id": self._device_id,
            "route_id": self._route_id,
            "token": self._token,
            "duplicate": bool(duplicate),
            "failure_code": failure_code,
            "cleanup_ok": cleanup_ok,
            "cleanup_failed": not cleanup_ok,
            "terminal_receipt": (
                dict(terminal_receipt)
                if terminal_receipt is not None
                else None
            ),
            "cleanup": cleanup,
        }
        history_item = {
            "operation": operation,
            "state": self._state,
            "generation": self._generation,
            "duplicate": bool(duplicate),
            "failure_code": failure_code,
            "cleanup_failed": not cleanup_ok,
            "terminal_receipt_state": (
                terminal_receipt.get("state")
                if terminal_receipt is not None
                else None
            ),
            "session_closed": cleanup.get("session_closed"),
            "close_errors": cleanup.get("close_errors"),
        }
        self._transition_history.append(history_item)
        self._last_transition = transition
        if terminal_receipt is not None:
            # The receipt callback already appended to _terminal_receipts;
            # this guard covers synthetic/fallback hint receipts.
            if not self._terminal_receipts or (
                self._terminal_receipts[-1] != terminal_receipt
            ):
                self._terminal_receipts.append(dict(terminal_receipt))
        return transition

    @staticmethod
    def _no_session_cleanup(**extras: object) -> Dict[str, object]:
        cleanup: Dict[str, object] = {
            "session_closed": True,
            "close_errors": 0,
            "cleanup_errors": 0,
            "cleanup_ok": True,
            "cleanup_failed": False,
            "cancelled_input_count": 0,
            "action_result": None,
            "active_turn_terminated": False,
            "no_active_session": True,
        }
        cleanup.update(extras)
        return cleanup

    def _duplicate_transition(
        self, operation: str, **cleanup_extras: object
    ) -> Dict[str, object]:
        self._bump("duplicate_events")
        return self._record_transition(
            operation,
            duplicate=True,
            terminal_receipt=None,
            cleanup=self._no_session_cleanup(**cleanup_extras),
        )

    def _raise_cleanup_failed(
        self, operation: str, transition: Dict[str, object]
    ) -> None:
        if not transition.get("cleanup_ok", True):
            raise DeviceVoiceError(
                "cleanup_failed", operation, transition
            )

    def _merge_creation_failure(
        self,
        exc: DeviceVoiceError,
        receipt: Optional[Dict[str, object]],
        cleanup: Dict[str, object],
    ) -> None:
        merged = dict(cleanup)
        if exc.transition is not None:
            failure_cleanup = exc.transition.get("cleanup")
            if isinstance(failure_cleanup, Mapping):
                for key in (
                    "partial_init",
                    "partial_resources_closed",
                    "partial_cleanup_errors",
                ):
                    if key in failure_cleanup:
                        merged[key] = failure_cleanup[key]
                extra_errors = int(
                    failure_cleanup.get(
                        "cleanup_errors",
                        failure_cleanup.get("close_errors") or 0,
                    )
                    or 0
                )
                if extra_errors > 0 or failure_cleanup.get(
                    "cleanup_failed"
                ) is True:
                    merged["close_errors"] = int(
                        merged.get("close_errors") or 0
                    ) + extra_errors
                    merged["cleanup_errors"] = int(
                        merged.get("cleanup_errors") or 0
                    ) + extra_errors
                    merged["cleanup_ok"] = False
                    merged["cleanup_failed"] = True
            exc.transition["terminal_receipt"] = (
                dict(receipt) if receipt is not None else None
            )
            exc.transition["cleanup"] = merged
            cleanup_ok = bool(
                merged.get(
                    "cleanup_ok",
                    int(merged.get("close_errors") or 0) == 0,
                )
            )
            exc.transition["cleanup_ok"] = cleanup_ok
            exc.transition["cleanup_failed"] = not cleanup_ok

    # ------------------------------------------------------------------ operations / properties
    @property
    def state(self) -> str:
        return self._state

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def route_id(self) -> str:
        return self._route_id

    @property
    def token(self) -> Optional[DeviceToken]:
        return self._token

    @property
    def failure_code(self) -> Optional[str]:
        return self._failure_code

    @property
    def revoked(self) -> bool:
        return self._revoked

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def input_finished(self) -> bool:
        return self._input_finished

    @property
    def voice_enabled(self) -> bool:
        return self._voice_enabled

    @property
    def current_mouth(self) -> float:
        if self._session is None:
            return 0.0
        try:
            session = self._session
            return float(
                self._call_external(lambda: session.current_mouth)
            )
        except Exception:
            return 0.0

    @property
    def buffered_samples(self) -> int:
        if self._session is None:
            return 0
        try:
            session = self._session
            return int(
                self._call_external(lambda: session.buffered_samples)
            )
        except Exception:
            return 0

    @property
    def pending_odd_bytes(self) -> int:
        if self._session is None:
            return 0
        try:
            session = self._session
            return int(
                self._call_external(lambda: session.pending_odd_bytes)
            )
        except Exception:
            return 0

    @property
    def active_playback_handle(self) -> Optional[DevicePlaybackHandle]:
        if (
            self._state != "running"
            or self._session is None
            or self._token is None
        ):
            return None
        try:
            session = self._session
            active = self._call_external(
                lambda: session.active_playback_handle
            )
        except Exception:
            return None
        if (
            active is None
            or self._wrapper_handle is None
            or self._wrapper_handle.playback_id != active.playback_id
            or self._wrapper_handle.turn_id != active.turn_id
        ):
            return None
        return self._wrapper_handle

    def _ensure_clock_valid(
        self, ms: int, device_clock_ms: Optional[int], clock_ms: Optional[int]
    ) -> Tuple[int, Optional[int]]:
        if device_clock_ms is not None and clock_ms is not None and (
            device_clock_ms != clock_ms
        ):
            raise DeviceVoiceError("invalid_clock", "conflicting_clock_args")
        supplied = (
            device_clock_ms
            if device_clock_ms is not None
            else clock_ms
        )
        if supplied is None:
            return self._device_clock_ms + ms, None
        if not _strict_int(supplied) or supplied < 0:
            raise DeviceVoiceError("invalid_clock", "clock_must_be_nonneg_int")
        previous = self._device_clock_ms
        delta = int(supplied) - previous
        if delta < 0:
            self._bump("clock_regressions")
            transition = self._fail_current_session(
                "clock_regression",
                operation="clock_regression",
                terminal_reason="clock_regression",
                terminal_mode="interrupt",
            )
            raise DeviceVoiceError(
                "clock_regression", "clock_went_backwards", transition
            )
        if delta != ms or delta > self._max_clock_jump_ms:
            self._bump("clock_jumps")
            transition = self._fail_current_session(
                "clock_jump",
                operation="clock_jump",
                terminal_reason="clock_jump",
                terminal_mode="interrupt",
            )
            raise DeviceVoiceError(
                "clock_jump", "clock_discontinuity", transition
            )
        return int(supplied), int(supplied)

    def _fail_current_session(
        self,
        code: str,
        *,
        operation: str,
        terminal_reason: str,
        terminal_mode: str = "interrupt",
        terminal_receipt_hint: Optional[Dict[str, object]] = None,
    ) -> Dict[str, object]:
        receipt, cleanup = self._terminate_current_session(
            reason=terminal_reason,
            terminal_mode=terminal_mode,
            terminal_receipt_hint=terminal_receipt_hint,
        )
        self._failure_code = code
        self._set_state_token("error")
        return self._record_transition(
            operation,
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
            failure_code=code,
        )

    def _handle_underlying_exception(
        self,
        exc: VoiceSessionError,
        *,
        operation: str,
        before_receipts: int,
    ) -> None:
        code = _safe_code(getattr(exc, "code", None), "session_error")
        self._record_error_code(code)
        session = self._session
        fatal = bool(
            session is None
            or self._call_external(
                lambda: getattr(session, "closed", False)
            )
            or self._call_external(
                lambda: getattr(session, "duplex_failed", False)
            )
        )
        if code == "callback_reentrant":
            self._bump("callback_reentrant_rejections")
            raise DeviceVoiceError(code, operation) from None
        if not fatal:
            self._bump("nonfatal_errors")
            raise DeviceVoiceError(code, operation) from None
        latest_receipt = (
            dict(self._terminal_receipts[-1])
            if self._terminal_receipts_total() > before_receipts
            and self._terminal_receipts
            else None
        )
        transition = self._fail_current_session(
            code,
            operation=operation,
            terminal_reason=operation,
            terminal_mode="interrupt",
            terminal_receipt_hint=latest_receipt,
        )
        raise DeviceVoiceError(code, operation, transition) from None

    def _terminal_receipts_total(self) -> int:
        return self._counters["terminal_receipts_total"]

    def _sync_device_clock(
        self,
        ms: int,
        *,
        token: DeviceToken,
        device_clock_ms: Optional[int],
        clock_ms: Optional[int],
        operation: str,
    ) -> Tuple[int, Optional[int]]:
        self._validate_running_token(token, operation)
        if not _strict_int(ms) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        # Validate clock continuity before touching underlying state.
        return self._ensure_clock_valid(ms, device_clock_ms, clock_ms)

    # ------------------------------------------------------------------ explicit start/stop/close/revoke
    def start(self) -> Dict[str, object]:
        self._guard_not_reentrant()
        if self._state == "closed":
            raise DeviceVoiceError("closed", "start")
        if self._revoked or self._state == "revoked":
            raise DeviceVoiceError("revoked", "start")
        if self._state == "running":
            raise DeviceVoiceError("device_already_started", "start")
        if self._state == "interrupted":
            raise DeviceVoiceError("device_interrupted", "start")
        if self._state == "error":
            raise DeviceVoiceError("recovery_required", "start")
        if self._state not in ("initialized", "stopped"):
            raise DeviceVoiceError("invalid_state", "start")
        self._bump("starts")
        try:
            token = self._create_session(
                operation="start",
                route_id=None,
                input_format=self._input_format,
                output_format=self._output_format,
            )
        except DeviceVoiceError as exc:
            if exc.transition is not None:
                self._record_error_code(exc.code)
            raise
        return self._record_transition(
            "start",
            duplicate=False,
            terminal_receipt=None,
            cleanup=self._no_session_cleanup(
                session_closed=False, new_session=True
            ),
        )

    def stop(
        self,
        token: DeviceToken,
        *,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._validate_token(
            token,
            ("running", "interrupted", "error", "stopped"),
            "stop",
        )
        self._validate_event_envelope(
            "stop",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        if self._state == "stopped":
            self._commit_event_envelope(event_seq, observed_ms)
            return self._duplicate_transition("stop")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("stops")
        receipt, cleanup = self._terminate_current_session(
            reason="device_stopped",
            terminal_mode="cancel",
        )
        self._failure_code = None
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._set_state_token("error")
            transition = self._record_transition(
                "stop",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "stop", transition
            )
        self._set_state_token("stopped")
        return self._record_transition(
            "stop",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    def revoke(
        self,
        reason: str = "revoked",
        *,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._guard_not_reentrant()
        if self._state == "closed":
            raise DeviceVoiceError("closed", "revoke")
        self._validate_event_envelope(
            "revoke",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        if self._revoked or self._state == "revoked":
            self._commit_event_envelope(event_seq, observed_ms)
            return self._duplicate_transition("revoke")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("revokes")
        receipt, cleanup = self._terminate_current_session(
            reason=_safe_text(reason) or "revoked",
            terminal_mode="revoke",
        )
        self._revoked = True
        self._voice_enabled = False
        self._session_options["voice_enabled"] = False
        self._failure_code = None
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._set_state_token("revoked")
            transition = self._record_transition(
                "revoke",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "revoke", transition
            )
        self._set_state_token("revoked")
        return self._record_transition(
            "revoke",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    def close(
        self,
        *,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._guard_not_reentrant()
        self._validate_event_envelope(
            "close",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        if self._state == "closed":
            self._commit_event_envelope(event_seq, observed_ms)
            return self._duplicate_transition("close")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("closes")
        receipt, cleanup = self._terminate_current_session(
            reason="device_closed",
            terminal_mode="cancel" if not self._revoked else "revoke",
        )
        self._closed = True
        self._voice_enabled = False
        self._session_options["voice_enabled"] = False
        self._failure_code = None
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._set_state_token("closed")
            transition = self._record_transition(
                "close",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "close", transition
            )
        self._set_state_token("closed")
        return self._record_transition(
            "close",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    # ------------------------------------------------------------------ system / route / recovery events
    def switch_route(
        self,
        route_id: str,
        token: DeviceToken,
        *,
        input_format: Optional[PcmFormat] = None,
        output_format: Optional[PcmFormat] = None,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._validate_route_arg(route_id, required=True)
        self._validate_format_types(input_format, output_format)
        self._validate_token(
            token, ("running", "interrupted"), "switch_route"
        )
        self._validate_event_envelope(
            "switch_route",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        try:
            requested_input, requested_output = self._requested_formats(
                input_format, output_format
            )
        except DeviceVoiceError as exc:
            self._reject_unsupported_format(
                "switch_route",
                exc.detail or "route_format_not_supported",
                event_seq,
                observed_ms,
            )
            raise AssertionError("unreachable")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("route_switches")
        if self._state == "interrupted":
            self._route_id = route_id
            self._input_format = requested_input
            self._output_format = requested_output
            self._set_state_token("interrupted")
            return self._record_transition(
                "switch_route",
                duplicate=False,
                terminal_receipt=None,
                cleanup=self._no_session_cleanup(
                    route_updated_while_interrupted=True
                ),
            )
        receipt, cleanup = self._terminate_current_session(
            reason="route_switch", terminal_mode="interrupt"
        )
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._set_state_token("error")
            transition = self._record_transition(
                "switch_route",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "switch_route", transition
            )
        try:
            self._input_format = requested_input
            self._output_format = requested_output
            self._create_session(
                operation="switch_route",
                route_id=route_id,
                input_format=requested_input,
                output_format=requested_output,
            )
        except DeviceVoiceError as exc:
            self._merge_creation_failure(exc, receipt, cleanup)
            raise
        return self._record_transition(
            "switch_route",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    def reconnect(
        self,
        token: DeviceToken,
        *,
        route_id: Optional[str] = None,
        input_format: Optional[PcmFormat] = None,
        output_format: Optional[PcmFormat] = None,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._validate_route_arg(route_id)
        self._validate_format_types(input_format, output_format)
        self._validate_token(
            token, ("running", "error", "stopped"), "reconnect"
        )
        self._validate_event_envelope(
            "reconnect",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        try:
            requested_input, requested_output = self._requested_formats(
                input_format, output_format
            )
        except DeviceVoiceError as exc:
            self._reject_unsupported_format(
                "reconnect",
                exc.detail or "format_not_supported",
                event_seq,
                observed_ms,
            )
            raise AssertionError("unreachable")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("reconnects")
        receipt, cleanup = self._terminate_current_session(
            reason="same_id_reconnect", terminal_mode="interrupt"
        )
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._set_state_token("error")
            transition = self._record_transition(
                "reconnect",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "reconnect", transition
            )
        try:
            self._input_format = requested_input
            self._output_format = requested_output
            self._create_session(
                operation="reconnect",
                route_id=route_id,
                input_format=requested_input,
                output_format=requested_output,
            )
        except DeviceVoiceError as exc:
            self._merge_creation_failure(exc, receipt, cleanup)
            raise
        return self._record_transition(
            "reconnect",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    def format_change(
        self,
        token: DeviceToken,
        *,
        input_format: Optional[PcmFormat] = None,
        output_format: Optional[PcmFormat] = None,
        route_id: Optional[str] = None,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._validate_route_arg(route_id)
        self._validate_format_types(input_format, output_format)
        self._validate_token(token, ("running",), "format_change")
        self._validate_event_envelope(
            "format_change",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        try:
            requested_input, requested_output = self._requested_formats(
                input_format, output_format
            )
        except DeviceVoiceError as exc:
            self._reject_unsupported_format(
                "format_change",
                exc.detail or "format_not_supported",
                event_seq,
                observed_ms,
            )
            raise AssertionError("unreachable")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("format_changes")
        receipt, cleanup = self._terminate_current_session(
            reason="format_change", terminal_mode="interrupt"
        )
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._set_state_token("error")
            transition = self._record_transition(
                "format_change",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "format_change", transition
            )
        try:
            self._input_format = requested_input
            self._output_format = requested_output
            self._create_session(
                operation="format_change",
                route_id=route_id,
                input_format=requested_input,
                output_format=requested_output,
            )
        except DeviceVoiceError as exc:
            self._merge_creation_failure(exc, receipt, cleanup)
            raise
        return self._record_transition(
            "format_change",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    def system_interrupt_start(
        self,
        token: DeviceToken,
        reason: str = "system_interrupt",
        *,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._validate_token(
            token,
            ("running", "interrupted", "error", "stopped"),
            "system_interrupt_start",
        )
        self._validate_event_envelope(
            "system_interrupt_start",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        if self._state == "interrupted":
            self._commit_event_envelope(event_seq, observed_ms)
            return self._duplicate_transition(
                "system_interrupt_start",
                interrupt_held=True,
                interrupt_loss_code=self._interrupt_loss_code,
            )
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("interrupt_starts")
        receipt, cleanup = self._terminate_current_session(
            reason=_safe_text(reason) or "system_interrupt",
            terminal_mode="interrupt",
        )
        self._interrupt_loss_code = None
        self._failure_code = None
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._interrupt_loss_code = "cleanup_failed"
            self._set_state_token("interrupted")
            transition = self._record_transition(
                "system_interrupt_start",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "system_interrupt_start", transition
            )
        self._set_state_token("interrupted")
        return self._record_transition(
            "system_interrupt_start",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    def system_interrupt_end(
        self,
        token: DeviceToken,
        *,
        route_id: Optional[str] = None,
        input_format: Optional[PcmFormat] = None,
        output_format: Optional[PcmFormat] = None,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._validate_route_arg(route_id)
        self._validate_format_types(input_format, output_format)
        self._validate_token(token, ("interrupted",), "system_interrupt_end")
        self._validate_event_envelope(
            "system_interrupt_end",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        try:
            requested_input, requested_output = self._requested_formats(
                input_format, output_format
            )
        except DeviceVoiceError as exc:
            self._reject_unsupported_format(
                "system_interrupt_end",
                exc.detail or "format_not_supported",
                event_seq,
                observed_ms,
            )
            raise AssertionError("unreachable")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("interrupt_ends")
        self._input_format = requested_input
        self._output_format = requested_output
        if self._interrupt_loss_code is not None:
            loss_code = self._interrupt_loss_code
            self._route_id = route_id if route_id is not None else self._route_id
            self._failure_code = loss_code
            self._set_state_token("error")
            return self._record_transition(
                "system_interrupt_end",
                duplicate=False,
                terminal_receipt=None,
                cleanup=self._no_session_cleanup(
                    interrupt_released_to_error=True,
                    interrupt_loss_code=loss_code,
                    requires_recovery=True,
                ),
                failure_code=loss_code,
            )
        if route_id is not None:
            self._route_id = route_id
        try:
            self._create_session(
                operation="system_interrupt_end",
                route_id=None,
                input_format=requested_input,
                output_format=requested_output,
            )
        except DeviceVoiceError:
            raise
        return self._record_transition(
            "system_interrupt_end",
            duplicate=False,
            terminal_receipt=None,
            cleanup=self._no_session_cleanup(
                new_session=True,
                resumed_from_interrupt=True,
            ),
        )

    def _handle_loss_event(
        self,
        operation: str,
        loss_code: str,
        token: DeviceToken,
        reason: str,
        *,
        event_seq: Optional[int],
        observed_ms: Optional[int],
        lifecycle_generation: Optional[int],
        device_id: Optional[str],
    ) -> Dict[str, object]:
        self._validate_token(
            token,
            ("running", "interrupted", "error", "stopped"),
            operation,
        )
        self._validate_event_envelope(
            operation,
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        counter_key = (
            "device_lost_events"
            if loss_code == "device_lost"
            else "stream_disconnected_events"
        )
        if self._state == "interrupted":
            self._commit_event_envelope(event_seq, observed_ms)
            if self._interrupt_loss_code is not None:
                if self._interrupt_loss_code == loss_code:
                    return self._duplicate_transition(
                        operation,
                        interrupt_held=True,
                        interrupt_loss_code=self._interrupt_loss_code,
                    )
                return self._record_transition(
                    operation,
                    duplicate=False,
                    terminal_receipt=None,
                    cleanup=self._no_session_cleanup(
                        interrupt_held=True,
                        interrupt_loss_code=self._interrupt_loss_code,
                        additional_loss_code=loss_code,
                    ),
                    failure_code=loss_code,
                )
            self._interrupt_loss_code = loss_code
            self._bump(counter_key)
            return self._record_transition(
                operation,
                duplicate=False,
                terminal_receipt=None,
                cleanup=self._no_session_cleanup(
                    interrupt_held=True,
                    interrupt_loss_code=loss_code,
                ),
                failure_code=loss_code,
            )
        if self._state == "error" and self._failure_code == loss_code:
            self._commit_event_envelope(event_seq, observed_ms)
            return self._duplicate_transition(operation)
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump(counter_key)
        receipt, cleanup = self._terminate_current_session(
            reason=_safe_text(reason) or loss_code,
            terminal_mode="interrupt",
        )
        self._failure_code = loss_code
        self._set_state_token("error")
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            transition = self._record_transition(
                operation,
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", operation, transition
            )
        return self._record_transition(
            operation,
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
            failure_code=loss_code,
        )

    def device_lost(
        self,
        token: DeviceToken,
        reason: str = "device_lost",
        *,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        return self._handle_loss_event(
            "device_lost",
            "device_lost",
            token,
            reason,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
            device_id=device_id,
        )

    def stream_disconnected(
        self,
        token: DeviceToken,
        reason: str = "stream_disconnected",
        *,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        return self._handle_loss_event(
            "stream_disconnected",
            "stream_disconnected",
            token,
            reason,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
            device_id=device_id,
        )

    def recover(
        self,
        token: Optional[DeviceToken] = None,
        *,
        route_id: Optional[str] = None,
        input_format: Optional[PcmFormat] = None,
        output_format: Optional[PcmFormat] = None,
        event_seq: Optional[int] = None,
        observed_ms: Optional[int] = None,
        lifecycle_generation: Optional[int] = None,
        device_id: Optional[str] = None,
    ) -> Dict[str, object]:
        self._guard_not_reentrant()
        self._validate_route_arg(route_id)
        self._validate_format_types(input_format, output_format)
        if self._state == "closed":
            raise DeviceVoiceError("closed", "recover")
        if self._revoked or self._state == "revoked":
            raise DeviceVoiceError("revoked", "recover")
        if token is not None:
            self._validate_token(
                token,
                ("error", "stopped", "running", "interrupted"),
                "recover",
            )
        if self._state == "interrupted":
            raise DeviceVoiceError("device_interrupted", "recover")
        if self._state == "running":
            raise DeviceVoiceError("device_already_running", "recover")
        if self._state not in ("error", "stopped", "initialized"):
            raise DeviceVoiceError("not_recoverable", "recover")
        if token is None and self._token is not None and self._state in ("error", "stopped"):
            # Allow explicit recover without token only in recoverable states;
            # stale recover after a new running generation is rejected above.
            pass
        self._validate_event_envelope(
            "recover",
            device_id=device_id,
            event_seq=event_seq,
            observed_ms=observed_ms,
            lifecycle_generation=lifecycle_generation,
        )
        try:
            requested_input, requested_output = self._requested_formats(
                input_format, output_format
            )
        except DeviceVoiceError as exc:
            self._reject_unsupported_format(
                "recover",
                exc.detail or "format_not_supported",
                event_seq,
                observed_ms,
            )
            raise AssertionError("unreachable")
        self._commit_event_envelope(event_seq, observed_ms)
        self._bump("recoveries")
        if self._session is not None:
            receipt, cleanup = self._terminate_current_session(
                reason="recovery", terminal_mode="interrupt"
            )
        else:
            receipt, cleanup = None, self._no_session_cleanup()
        if not cleanup.get("cleanup_ok", True):
            self._failure_code = "cleanup_failed"
            self._set_state_token("error")
            transition = self._record_transition(
                "recover",
                duplicate=False,
                terminal_receipt=receipt,
                cleanup=cleanup,
                failure_code="cleanup_failed",
            )
            raise DeviceVoiceError(
                "cleanup_failed", "recover", transition
            )
        if route_id is not None:
            self._route_id = route_id
        try:
            self._input_format = requested_input
            self._output_format = requested_output
            self._create_session(
                operation="recover",
                route_id=None,
                input_format=requested_input,
                output_format=requested_output,
            )
        except DeviceVoiceError as exc:
            self._merge_creation_failure(exc, receipt, cleanup)
            raise
        return self._record_transition(
            "recover",
            duplicate=False,
            terminal_receipt=receipt,
            cleanup=cleanup,
        )

    # ------------------------------------------------------------------ token-gated data/clock/control
    def push_input(self, pcm: object, *, token: DeviceToken) -> int:
        self._validate_running_token(token, "push_input")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            accepted = int(self._call_external(session.push_input, pcm))
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="push_input", before_receipts=before
            )
            raise AssertionError("unreachable")
        self._bump_error("pushes_total")
        self._metrics["accepted_samples_pushed_total"] += accepted
        return accepted

    def advance_output(
        self,
        ms: int,
        *,
        token: DeviceToken,
        device_clock_ms: Optional[int] = None,
        clock_ms: Optional[int] = None,
    ) -> List[VoiceSessionEvent]:
        new_clock, supplied_clock = self._sync_device_clock(
            ms,
            token=token,
            device_clock_ms=device_clock_ms,
            clock_ms=clock_ms,
            operation="advance_output",
        )
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            events = self._call_external(session.advance_output, ms)
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="advance_output", before_receipts=before
            )
            raise AssertionError("unreachable")
        self._metrics["advance_calls_total"] += 1
        self._metrics["advance_ms_total"] += ms
        self._device_clock_ms = new_clock
        self._last_supplied_clock_ms = supplied_clock
        if self._session is not None and bool(
            self._call_external(
                lambda: getattr(self._session, "input_finished", False)
            )
        ):
            self._input_finished = True
        return events

    def finish_input(
        self, *, token: DeviceToken
    ) -> List[VoiceSessionEvent]:
        self._validate_running_token(token, "finish_input")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            events = self._call_external(session.finish_input)
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="finish_input", before_receipts=before
            )
            raise AssertionError("unreachable")
        self._input_finished = True
        return events

    def drain(
        self,
        ms: int,
        *,
        token: DeviceToken,
        device_clock_ms: Optional[int] = None,
        clock_ms: Optional[int] = None,
    ) -> List[VoiceSessionEvent]:
        new_clock, supplied_clock = self._sync_device_clock(
            ms,
            token=token,
            device_clock_ms=device_clock_ms,
            clock_ms=clock_ms,
            operation="drain",
        )
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            events = self._call_external(session.drain, ms)
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="drain", before_receipts=before
            )
            raise AssertionError("unreachable")
        self._metrics["drain_calls_total"] += 1
        self._metrics["drain_ms_total"] += ms
        self._device_clock_ms = new_clock
        self._last_supplied_clock_ms = supplied_clock
        return events

    def cancel_input(
        self,
        token: DeviceToken,
        reason: str = "device_cancel_input",
    ) -> int:
        self._validate_running_token(token, "cancel_input")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            return int(self._call_external(session.cancel_input, reason))
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="cancel_input", before_receipts=before
            )
            raise AssertionError("unreachable")

    def begin_input_turn(
        self, turn_id: str, *, token: DeviceToken
    ) -> List[VoiceSessionEvent]:
        self._validate_running_token(token, "begin_input_turn")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            return self._call_external(session.begin_input_turn, turn_id)
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="begin_input_turn", before_receipts=before
            )
            raise AssertionError("unreachable")

    def set_voice_enabled(
        self, enabled: bool, *, token: DeviceToken
    ) -> None:
        self._validate_running_token(token, "set_voice_enabled")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            self._call_external(session.set_voice_enabled, enabled)
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="set_voice_enabled", before_receipts=before
            )
            raise AssertionError("unreachable")
        self._voice_enabled = enabled
        self._session_options["voice_enabled"] = enabled

    def start_text_turn(
        self,
        turn_id: Optional[str] = None,
        *,
        token: DeviceToken,
        arm_barge_in: bool = False,
    ) -> DevicePlaybackHandle:
        self._validate_running_token(token, "start_text_turn")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            underlying = self._call_external(
                session.start_text_turn,
                turn_id,
                arm_barge_in=arm_barge_in,
            )
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="start_text_turn", before_receipts=before
            )
            raise AssertionError("unreachable")
        self._text_handle = underlying
        wrapper = DevicePlaybackHandle(
            token=self._token,
            playback_id=int(underlying.playback_id),
            turn_id=str(underlying.turn_id),
        )
        self._wrapper_handle = wrapper
        self._bump("turns_started")
        return wrapper

    def append_text_segment(
        self,
        text: str,
        segment_id: Optional[str] = None,
        *,
        handle: DevicePlaybackHandle,
    ) -> object:
        underlying = self._validate_handle(handle, "append_text_segment")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            return self._call_external(
                session.append_text_segment,
                text,
                segment_id,
                handle=underlying,
            )
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="append_text_segment", before_receipts=before
            )
            raise AssertionError("unreachable")

    def end_text_input(
        self, *, handle: DevicePlaybackHandle
    ) -> bool:
        underlying = self._validate_handle(handle, "end_text_input")
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            return bool(
                self._call_external(
                    session.end_text_input, handle=underlying
                )
            )
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="end_text_input", before_receipts=before
            )
            raise AssertionError("unreachable")

    def interrupt_playback(
        self,
        token: DeviceToken,
        reason: str = "device_interrupt",
        *,
        handle: Optional[DevicePlaybackHandle] = None,
    ) -> bool:
        self._validate_running_token(token, "interrupt_playback")
        matched = None
        if handle is not None:
            matched = self._match_control_handle(
                handle, "interrupt_playback"
            )
            if matched is None:
                return False
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            if matched is None:
                result = bool(
                    self._call_external(
                        session.interrupt_playback, reason
                    )
                )
            else:
                result = bool(
                    self._call_external(
                        session.interrupt_playback,
                        reason,
                        handle=matched,
                    )
                )
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="interrupt_playback", before_receipts=before
            )
            raise AssertionError("unreachable")
        if result and self._terminal_receipts_total() > before:
            self._text_handle = None
            self._wrapper_handle = None
        return result

    def cancel_playback(
        self,
        token: DeviceToken,
        reason: str = "device_cancel",
        *,
        handle: Optional[DevicePlaybackHandle] = None,
    ) -> bool:
        self._validate_running_token(token, "cancel_playback")
        matched = None
        if handle is not None:
            matched = self._match_control_handle(
                handle, "cancel_playback"
            )
            if matched is None:
                return False
        session = self._session
        assert session is not None
        before = self._terminal_receipts_total()
        try:
            if matched is None:
                result = bool(
                    self._call_external(session.cancel_playback, reason)
                )
            else:
                result = bool(
                    self._call_external(
                        session.cancel_playback,
                        reason,
                        handle=matched,
                    )
                )
        except VoiceSessionError as exc:
            self._handle_underlying_exception(
                exc, operation="cancel_playback", before_receipts=before
            )
            raise AssertionError("unreachable")
        if result and self._terminal_receipts_total() > before:
            self._text_handle = None
            self._wrapper_handle = None
        return result

    def drain_events(
        self, token: DeviceToken
    ) -> List[VoiceSessionEvent]:
        self._validate_running_token(token, "drain_events")
        session = self._session
        assert session is not None
        return list(self._call_external(session.drain_events))

    # ------------------------------------------------------------------ bounded diagnostics
    def _current_session_summary(self) -> Optional[Dict[str, object]]:
        session = self._session
        if session is None:
            return None
        try:
            buffer_diag = self._call_external(
                session.buffer_diagnostics
            )
            duplex_diag = self._call_external(
                session.duplex_diagnostics
            )
            last_step_raw = duplex_diag.get("last_step")
            last_step_summary: Optional[Dict[str, object]] = None
            if isinstance(last_step_raw, Mapping):
                last_step_summary = _select(
                    last_step_raw,
                    (
                        "step_index",
                        "clock_ms",
                        "rendered_frames_24k",
                        "source_frames_24k",
                        "silence_fill_frames_24k",
                        "paused",
                    ),
                )
            last_drain_raw = duplex_diag.get("last_drain_tick")
            last_drain_summary: Optional[Dict[str, object]] = None
            if isinstance(last_drain_raw, Mapping):
                last_drain_summary = _select(
                    last_drain_raw,
                    (
                        "drain_tick_index",
                        "clock_ms",
                        "rendered_frames_24k",
                        "source_frames_24k",
                        "silence_fill_frames_24k",
                        "paused",
                    ),
                )
            acct = buffer_diag.get("input_accounting", {})
            frames = buffer_diag.get("frames", {})
            resampler = buffer_diag.get("resampler", {})
            adaptive = buffer_diag.get("adaptive", {})
            return {
                "closed": bool(
                    self._call_external(lambda: session.closed)
                ),
                "voice_enabled": self._voice_enabled,
                "buffer": {
                    "input_accounting": _select(
                        acct,
                        (
                            "accepted_samples_total",
                            "retired_samples_total",
                            "buffered_samples",
                            "dropped_queued_samples_total",
                            "dropped_incomplete_bytes_total",
                            "overflow_rejections",
                            "queue_peak_samples",
                            "sample_conservation_ok",
                            "byte_conservation_ok",
                            "output_sample_partition_ok",
                            "clock_accounting_ok",
                        ),
                    ),
                    "frames": _select(
                        frames,
                        (
                            "rendered_total",
                            "mapped_output_samples_total",
                            "underrun_frames_total",
                            "tail_flush_frames_total",
                            "tail_pad_samples_total",
                        ),
                    ),
                    "resampler": _select(
                        resampler,
                        (
                            "position_identity_ok",
                            "correction_scaled",
                            "effective_clock_ppm",
                        ),
                    ),
                    "adaptive": _select(
                        adaptive,
                        (
                            "enabled",
                            "mode",
                            "state",
                            "locked",
                            "lock_reason",
                            "generation",
                            "estimate_ppm",
                            "raw_estimate_ppm",
                            "effective_ppm",
                            "trim_ppm",
                            "target_samples",
                            "observed_buffer_min",
                            "observed_buffer_max",
                            "lock_events",
                            "reacquire_events",
                            "rejection_events",
                            "stall_events",
                            "underrun_events",
                            "out_of_range_events",
                            "history_points",
                            "history_capacity",
                        ),
                    ),
                },
                "duplex": {
                    "render_backend": duplex_diag.get("render_backend"),
                    "steps_completed": duplex_diag.get("steps_completed"),
                    "drain_ticks_completed": duplex_diag.get(
                        "drain_ticks_completed"
                    ),
                    "failed": duplex_diag.get("failed"),
                    "failure_code": duplex_diag.get("failure_code"),
                    "closed": duplex_diag.get("closed"),
                    "rendered_24k_frames_total": duplex_diag.get(
                        "rendered_24k_frames_total"
                    ),
                    "rendered_source_frames_total": _as_int(
                        duplex_diag.get("rendered_source_frames_total"), 0
                    ),
                    "rendered_silence_frames_total": _as_int(
                        duplex_diag.get("rendered_silence_frames_total"), 0
                    ),
                    "reference_16k_frames_total": duplex_diag.get(
                        "reference_16k_frames_total"
                    ),
                    "echo": _select(
                        duplex_diag.get("echo", {}),
                        (
                            "requested_enabled",
                            "effective_enabled",
                            "processed_frames",
                            "bypass_frames",
                            "echo_error",
                        ),
                    ),
                    "clock": _select(
                        duplex_diag.get("clock", {}),
                        ("engine_now_ms", "asr_now_ms", "unified"),
                    ),
                    "last_step": last_step_summary,
                    "last_drain_tick": last_drain_summary,
                },
                "current_mouth": round(
                    _safe_float(
                        self._call_external(
                            lambda: session.current_mouth
                        )
                    ),
                    6,
                ),
            }
        except Exception:
            return {"closed": None, "error": "session_diagnostics_unavailable"}

    def diagnostics(self) -> Dict[str, object]:
        """Bounded, sanitized engineering snapshot (no raw audio/paths/creds)."""

        last_transition: Optional[Dict[str, object]] = None
        if self._last_transition is not None:
            last_transition = dict(self._last_transition)
            token_obj = last_transition.get("token")
            if isinstance(token_obj, DeviceToken):
                last_transition["token"] = token_obj.to_dict()
        history_lengths = {
            "terminal_receipts": len(self._terminal_receipts),
            "terminal_receipts_capacity": self._max_receipts,
            "transition_history": len(self._transition_history),
            "transition_history_capacity": self._max_transitions,
            "recent_errors": len(self._recent_errors),
            "recent_errors_capacity": self._max_recent_errors,
        }
        current_session = self._current_session_summary()
        current_duplex = (
            current_session.get("duplex", {})
            if isinstance(current_session, Mapping)
            else {}
        )
        if not isinstance(current_duplex, Mapping):
            current_duplex = {}
        current_last_step = current_duplex.get("last_step")
        if not isinstance(current_last_step, Mapping):
            current_last_step = {}
        return {
            "schema": DEVICE_DIAGNOSTICS_SCHEMA,
            "owner_id": self._owner_id,
            "device_id": self._device_id,
            "session_id": self._session_id,
            "route_id": self._route_id,
            "state": self._state,
            "generation": self._generation,
            "failure_code": self._failure_code,
            "voice_enabled": self._voice_enabled,
            "interrupt_held": self._state == "interrupted",
            "interrupt_loss_code": self._interrupt_loss_code,
            "revoked": self._revoked,
            "closed": self._closed,
            "active_session": self._session is not None,
            "rendered_pcm_observer_installed": (
                self._rendered_pcm_observer is not None
            ),
            "clock": {
                "device_clock_ms": self._device_clock_ms,
                "last_supplied_clock_ms": self._last_supplied_clock_ms,
                "last_event_seq": self._last_event_seq,
                "last_event_observed_ms": self._last_event_observed_ms,
                "clock_source": (
                    "caller_output_ms_or_explicit_device_clock; "
                    "per-generation monotonic; resets on new session; "
                    "system event envelope seq/observed_ms monotonic per device"
                ),
                "max_clock_jump_ms": self._max_clock_jump_ms,
            },
            "formats": {
                "input_sample_rate": self._input_format.sample_rate,
                "output_sample_rate": self._output_format.sample_rate,
                "channels": 1,
                "sample_width": 2,
            },
            "counters": dict(self._counters),
            "metrics": {
                key: (
                    round(value, 6)
                    if isinstance(value, float)
                    else value
                )
                for key, value in self._metrics.items()
            },
            "consumption": {
                "scope": (
                    "terminal_receipt_consumed_frames_total counts actual "
                    "played source frames added only when a terminal replay "
                    "receipt is produced; rendered_source_frames_current_session "
                    "is the cumulative actual source frames consumed by the "
                    "current session render sink per advance/drain step; "
                    "last_step_source_frames_24k is only the latest 10ms step"
                ),
                "terminal_receipt_consumed_frames_total": _as_int(
                    self._metrics.get("consumed_frames_total"), 0
                ),
                "terminal_receipt_consumed_frames_by_state": {
                    "completed": _as_int(
                        self._counters.get(
                            "completed_consumed_frames_total"
                        ),
                        0,
                    ),
                    "interrupted": _as_int(
                        self._counters.get(
                            "interrupted_consumed_frames_total"
                        ),
                        0,
                    ),
                    "cancelled": _as_int(
                        self._counters.get(
                            "cancelled_consumed_frames_total"
                        ),
                        0,
                    ),
                    "failed": _as_int(
                        self._counters.get(
                            "failed_consumed_frames_total"
                        ),
                        0,
                    ),
                },
                "rendered_source_frames_current_session": _as_int(
                    current_duplex.get("rendered_source_frames_total"), 0
                ),
                "rendered_24k_frames_current_session": _as_int(
                    current_duplex.get("rendered_24k_frames_total"), 0
                ),
                "rendered_silence_frames_current_session": _as_int(
                    current_duplex.get("rendered_silence_frames_total"), 0
                ),
                "last_step_source_frames_24k": _as_int(
                    current_last_step.get("source_frames_24k"), 0
                ),
                "last_step_rendered_frames_24k": _as_int(
                    current_last_step.get("rendered_frames_24k"), 0
                ),
            },
            "lip_max_value": round(self._max_lip_value, 6),
            "histories": history_lengths,
            "recent_errors": list(self._recent_errors),
            "terminal_receipts": [
                dict(item) for item in self._terminal_receipts
            ],
            "transition_history": [
                dict(item) for item in self._transition_history
            ],
            "last_transition": last_transition,
            "last_session_cleanup": self._last_session_cleanup,
            "current_session": current_session,
        }


__all__ = [
    "DEVICE_DIAGNOSTICS_SCHEMA",
    "DEVICE_TRANSITION_SCHEMA",
    "SUPPORTED_INPUT_FORMAT",
    "SUPPORTED_OUTPUT_FORMAT",
    "DeviceVoiceError",
    "DeviceToken",
    "DevicePlaybackHandle",
    "DeviceVoiceSession",
]
