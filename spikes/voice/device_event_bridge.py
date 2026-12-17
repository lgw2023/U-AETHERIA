"""V14 opt-in bounded macOS native device-event bridge for V13.

Default disabled. ``native_mode="offline_synthetic"`` (default) launches the
compiled Swift helper in its controlled offline async stream mode: stdin raw
notifications are queued by Swift and emitted asynchronously (without
request/edge metadata) through the same NativeNotificationStream ->
NativeEventProcessor -> stdout path used by the compiled live callbacks; no OS
listener, device enumeration, AVAudioEngine instance, or hardware I/O occurs.
``native_mode="live_macos"`` is an explicit opt-in that launches the compiled
Swift live receiver (real CoreAudio/AVAudioEngineConfigurationChange/
NSWorkspace callbacks). Live mode is not executed by this repository's offline
tests/demo. Offline and live origins/handshakes are strictly separated.

All V13 token/handle objects stay in this process. The helper never receives,
returns, or reconstructs a V13 token; this module reads the current original
``device.token`` only while dispatching normal events or explicit recovery.
"""

from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import re
import secrets
import select
import subprocess
import time
from typing import Any, Deque, Dict, List, Mapping, Optional, Tuple, Union

from device_voice import (
    SUPPORTED_INPUT_FORMAT,
    SUPPORTED_OUTPUT_FORMAT,
    DeviceToken,
    DeviceVoiceError,
    DeviceVoiceSession,
)
from voice_engine import PcmFormat


HERE = Path(__file__).resolve().parent
DEFAULT_DEVICE_EVENT_HELPER_PATH = (
    HERE / ".build_v06" / "macos_device_event_bridge"
)

DEVICE_EVENT_BRIDGE_DIAGNOSTICS_SCHEMA = (
    "v14.device-event-bridge.diagnostics.v1"
)
DEVICE_EVENT_BRIDGE_RESULT_SCHEMA = "v14.device-event-bridge.result.v1"
DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA = (
    "v14.device-event-helper-handshake.v1"
)
DEVICE_EVENT_HELPER_PROTOCOL = "v14.native-device-event-protocol.v1"
DEVICE_EVENT_RAW_SCHEMA = "v14.raw-native-event.v1"
DEVICE_EVENT_NORMALIZED_SCHEMA = "v14.native-device-event.v1"
DEFAULT_DEVICE_EVENT_BRIDGE_ENABLED = False
NATIVE_MODE_OFFLINE = "offline_synthetic"
NATIVE_MODE_LIVE = "live_macos"
NATIVE_MODES = frozenset({NATIVE_MODE_OFFLINE, NATIVE_MODE_LIVE})
MAX_SAFE_JSON_INT = 9_007_199_254_740_991

_ALLOWED_SOURCES = frozenset(
    {
        "coreaudio",
        "av_audio_engine",
        "appkit",
        "synthetic_lifecycle",
        "native_bridge",
    }
)
_ALLOWED_KINDS = frozenset(
    {
        "route_changed",
        "same_name_reconnect",
        "configuration_changed",
        "device_lost",
        "stream_disconnected",
        "format_changed",
        "format_unsupported",
        "system_interrupt",
        "system_resume",
        "reliability_lost",
        "ignored",
    }
)
_ALLOWED_REJECT_CODES = frozenset(
    {
        "duplicate_event",
        "out_of_order_event",
        "invalid_raw_event",
        "unsupported_raw_event",
    }
)
_OFFLINE_ORIGINS = frozenset(
    {"synthetic_offline_native_notification", "synthetic_lifecycle"}
)
_LIVE_ORIGINS = frozenset({"live_macos"})
_ALLOWED_FORMAT_KEYS = (
    "inputSampleRate",
    "outputSampleRate",
    "inputChannels",
    "outputChannels",
    "sampleWidth",
)
_SAFE_CODE_RE = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_SAFE_ROUTE_RE = re.compile(r"^[A-Za-z0-9._:-]{1,96}$")

_COUNTER_KEYS = (
    "raw_injected",
    "raw_inflight_overflow",
    "native_lines_received",
    "native_events_accepted",
    "native_events_ignored",
    "native_rejected_duplicate",
    "native_rejected_out_of_order",
    "native_rejected_invalid",
    "native_rejected_unsupported",
    "queue_enqueued",
    "queue_overflow_drops",
    "queue_peak",
    "stale_subscription_dropped",
    "stale_generation_dropped",
    "terminal_dropped",
    "failure_dropped",
    "dispatched_events",
    "applied_events",
    "held_loss_events",
    "format_rejected_events",
    "suppressed_state_events",
    "device_error_events",
    "duplicate_events",
    "recovery_calls",
    "protocol_errors",
    "stale_native_lines",
    "helper_failures",
    "helper_timeouts",
    "handshake_count",
    "resubscribe_count",
    "helper_restarts",
    "native_state_resets",
    "external_generation_resets",
    "recovery_resets",
    "reliability_losses",
    "safety_interrupts",
    "safety_hold_preserved",
    "existing_interrupt_preserved",
    "safety_skipped_external_generation",
    "safety_skipped_terminal",
    "safety_skipped_state",
    "live_idle_waits",
    "unmonitored_fail_closed",
    "resubscribe_rejected_safety",
)


class DeviceEventBridgeError(RuntimeError):
    """Stable sanitized bridge/native-helper error (never includes secrets)."""

    def __init__(self, code: str, detail: Optional[str] = None) -> None:
        self.code = code
        self.detail = detail or code
        super().__init__(f"V14 device event bridge error: {code}")


def _strict_int(
    value: object,
    *,
    minimum: int = 0,
    maximum: int = MAX_SAFE_JSON_INT,
) -> bool:
    return (
        isinstance(value, int)
        and not isinstance(value, bool)
        and minimum <= value <= maximum
    )


def _safe_code(value: object, max_length: int = 64) -> bool:
    return (
        isinstance(value, str)
        and len(value) <= max_length
        and bool(
            (_SAFE_ROUTE_RE if max_length > 64 else _SAFE_CODE_RE).match(value)
        )
    )


def _sanitize_transition(transition: Mapping[str, object]) -> Dict[str, object]:
    result: Dict[str, object] = {}
    for key in ("operation", "state", "generation", "duplicate"):
        value = transition.get(key)
        if isinstance(value, (str, int, bool)) or value is None:
            result[key] = value
    failure_code = transition.get("failure_code")
    if isinstance(failure_code, str) or failure_code is None:
        result["failure_code"] = failure_code
    cleanup = transition.get("cleanup")
    if isinstance(cleanup, Mapping):
        result["cleanup_ok"] = bool(cleanup.get("cleanup_ok", True))
        result["cleanup_failed"] = bool(cleanup.get("cleanup_failed", False))
        for key in (
            "interrupt_held",
            "interrupt_loss_code",
            "interrupt_released_to_error",
            "requires_recovery",
            "route_updated_while_interrupted",
            "session_closed",
            "no_active_session",
        ):
            value = cleanup.get(key)
            if isinstance(value, (str, int, bool)) or value is None:
                result[key] = value
    receipt = transition.get("terminal_receipt")
    if isinstance(receipt, Mapping):
        result["terminal_receipt"] = {
            "terminal": bool(receipt.get("terminal", False)),
            "state": receipt.get("state"),
            "reason": receipt.get("reason"),
            "consumed_frames": receipt.get("consumed_frames"),
        }
    elif receipt is None:
        result["terminal_receipt"] = None
    return result


class NativeDeviceEventBridge:
    """Bounded opt-in Swift async native-event stream -> V13 lifecycle bridge."""

    def __init__(
        self,
        device: DeviceVoiceSession,
        *,
        helper_path: Optional[Union[str, os.PathLike[str]]] = None,
        native_mode: str = NATIVE_MODE_OFFLINE,
        max_queue_events: int = 16,
        max_line_bytes: int = 8192,
        max_inflight_raw: int = 32,
        max_results: int = 32,
        handshake_timeout_ms: int = 2000,
        command_timeout_ms: int = 1500,
        close_timeout_ms: int = 500,
    ) -> None:
        if not isinstance(device, DeviceVoiceSession):
            raise TypeError("device must be a DeviceVoiceSession")
        if native_mode not in NATIVE_MODES:
            raise ValueError("native_mode must be offline_synthetic or live_macos")
        for name, value in (
            ("max_queue_events", max_queue_events),
            ("max_line_bytes", max_line_bytes),
            ("max_inflight_raw", max_inflight_raw),
            ("max_results", max_results),
            ("handshake_timeout_ms", handshake_timeout_ms),
            ("command_timeout_ms", command_timeout_ms),
            ("close_timeout_ms", close_timeout_ms),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        self._device = device
        self._native_mode = native_mode
        self._helper_path = (
            Path(helper_path).expanduser()
            if helper_path is not None
            else DEFAULT_DEVICE_EVENT_HELPER_PATH
        )
        self._max_queue_events = max_queue_events
        self._max_line_bytes = max_line_bytes
        self._max_inflight_raw = max_inflight_raw
        self._max_results = max_results
        self._handshake_timeout_s = handshake_timeout_ms / 1000.0
        self._command_timeout_s = command_timeout_ms / 1000.0
        self._close_timeout_s = close_timeout_ms / 1000.0

        # Disabled by default: no process/listener/queue/device change.
        self._started = False
        self._closed = False
        self._enabled = False
        self._failed: Optional[str] = None
        self._terminal_close_reason: Optional[str] = None
        self._safety_held = False
        self._reliability_lost = False
        self._subscription_generation = 0
        self._subscription_id: Optional[str] = None
        self._handshake_summary: Optional[Dict[str, object]] = None

        self._helper: Optional[subprocess.Popen[bytes]] = None
        self._helper_pid: Optional[int] = None
        self._helper_exited = True
        self._helper_exit_code: Optional[int] = None
        self._helper_forced_kill = False
        self._helper_pipes_closed = True
        self._helper_cleanup_ok = True
        self._helper_cleanup_errors = 0
        self._helper_ready = False

        self._line_buffer = b""
        self._pending_synthetic = 0
        self._device_epoch = 1
        self._known_device_generation = 0
        self._next_v13_event_seq = 1
        self._last_v13_observed_ms = 0
        self._last_native_sequence = 0

        self._queue: Deque[Dict[str, object]] = deque()
        self._results: Deque[Dict[str, object]] = deque(maxlen=max_results)
        self._recent_error_codes: Deque[str] = deque(maxlen=16)
        self._last_native_event: Optional[Dict[str, object]] = None
        self._counters: Dict[str, int] = {key: 0 for key in _COUNTER_KEYS}

    # ------------------------------------------------------------------ properties
    @property
    def enabled(self) -> bool:
        return (
            self._enabled
            and self._started
            and not self._closed
            and self._failed is None
            and not self._safety_held
        )

    @property
    def started(self) -> bool:
        return self._started and not self._closed

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def native_mode(self) -> str:
        return self._native_mode

    @property
    def subscription_id(self) -> Optional[str]:
        return self._subscription_id

    @property
    def subscription_generation(self) -> int:
        return self._subscription_generation

    @property
    def helper_path(self) -> Path:
        return self._helper_path

    @property
    def safety_held(self) -> bool:
        return self._safety_held

    # ------------------------------------------------------------------ small helpers
    def _record_error(self, code: str) -> None:
        if code and code not in self._recent_error_codes:
            self._recent_error_codes.append(code)

    def _bump(self, key: str, amount: int = 1) -> None:
        self._counters[key] = self._counters.get(key, 0) + amount

    def _sync_device_clock(self) -> None:
        try:
            diag = self._device.diagnostics()
        except Exception:
            return
        clock = diag.get("clock")
        if not isinstance(clock, Mapping):
            return
        last_seq = clock.get("last_event_seq")
        if _strict_int(last_seq):
            self._next_v13_event_seq = max(
                self._next_v13_event_seq, int(last_seq) + 1
            )
        last_obs = clock.get("last_event_observed_ms")
        if _strict_int(last_obs):
            self._last_v13_observed_ms = max(
                self._last_v13_observed_ms, int(last_obs)
            )

    def _next_envelope(self) -> Tuple[int, int]:
        self._sync_device_clock()
        seq = self._next_v13_event_seq
        self._next_v13_event_seq += 1
        self._last_v13_observed_ms += 1
        return seq, self._last_v13_observed_ms

    def _device_terminal_reason(self) -> Optional[str]:
        if self._device.closed:
            return "device_closed"
        if self._device.revoked:
            return "device_revoked"
        return None

    def _origin_allowed(self, origin: object) -> bool:
        if not isinstance(origin, str):
            return False
        if self._native_mode == NATIVE_MODE_LIVE:
            return origin in _LIVE_ORIGINS
        return origin in _OFFLINE_ORIGINS

    def _ensure_operational(self) -> None:
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if not self._started:
            raise DeviceEventBridgeError("bridge_not_started")
        if self._failed is not None:
            raise DeviceEventBridgeError(self._failed)
        if self._safety_held:
            raise DeviceEventBridgeError(
                "event_reliability_lost", "explicit_recovery_required"
            )
        if (
            self._helper is None
            or self._helper.stdout is None
            or self._helper.stdin is None
        ):
            raise DeviceEventBridgeError("native_helper_not_running")

    # ------------------------------------------------------------------ lifecycle / reset
    def start(self) -> Dict[str, object]:
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if self._started:
            if self._failed is not None or self._safety_held:
                raise DeviceEventBridgeError(
                    self._failed or "event_reliability_lost"
                )
            summary = dict(self._handshake_summary or {})
            summary["duplicate"] = True
            return summary
        terminal = self._device_terminal_reason()
        if terminal is not None:
            self._record_error(terminal)
            self._failed = terminal
            raise DeviceEventBridgeError(terminal)
        if not self._helper_path.is_file() or not os.access(
            self._helper_path, os.X_OK
        ):
            self._record_error("native_unavailable")
            self._failed = "native_unavailable"
            raise DeviceEventBridgeError(
                "native_unavailable", "helper_not_available"
            )
        self._subscription_generation += 1
        self._subscription_id = self._make_subscription_id()
        self._enabled = True
        self._started = True
        self._closed = False
        self._failed = None
        self._safety_held = False
        self._reliability_lost = False
        self._terminal_close_reason = None
        self._known_device_generation = self._device.generation
        self._next_v13_event_seq = 1
        self._last_v13_observed_ms = 0
        self._sync_device_clock()
        self._reset_subscription_state()
        try:
            self._launch_helper_and_handshake()
        except DeviceEventBridgeError as exc:
            self._enabled = False
            self._started = False
            self._failed = exc.code
            self._record_error(exc.code)
            raise
        self._bump("handshake_count")
        return dict(self._handshake_summary or {})

    def _make_subscription_id(self) -> str:
        return f"v14-{self._subscription_generation}-{secrets.token_hex(6)}"

    def _reset_subscription_state(self) -> None:
        self._line_buffer = b""
        self._pending_synthetic = 0
        self._last_native_sequence = 0
        self._helper_ready = False
        self._helper_exited = False
        self._helper_exit_code = None
        self._helper_forced_kill = False
        self._helper_pipes_closed = False
        self._helper_cleanup_ok = True
        self._helper_cleanup_errors = 0
        self._device_epoch += 1
        self._sync_device_clock()

    def _helper_command(self) -> List[str]:
        mode_flag = (
            "--live-device-events"
            if self._native_mode == NATIVE_MODE_LIVE
            else "--offline-synthetic-events"
        )
        return [
            str(self._helper_path),
            mode_flag,
            "--subscription-id",
            self._subscription_id or "",
        ]

    def _launch_helper_and_handshake(self) -> None:
        if self._helper is not None:
            self._cleanup_helper(graceful=True)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin:/usr/sbin:/sbin"),
            "LC_ALL": "C",
        }
        try:
            self._helper = subprocess.Popen(
                self._helper_command(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
                close_fds=True,
                env=env,
            )
        except (FileNotFoundError, PermissionError, OSError):
            self._helper = None
            self._helper_pipes_closed = True
            self._helper_exited = True
            self._helper_cleanup_ok = True
            raise DeviceEventBridgeError(
                "native_unavailable", "helper_spawn_failed"
            ) from None
        self._helper_pid = self._helper.pid
        self._helper_ready = False
        self._helper_exited = False
        self._helper_exit_code = None
        self._helper_forced_kill = False
        self._helper_pipes_closed = False
        self._helper_cleanup_ok = True
        self._helper_cleanup_errors = 0
        assert self._helper.stdin is not None
        assert self._helper.stdout is not None
        try:
            os.set_blocking(self._helper.stdin.fileno(), False)
            os.set_blocking(self._helper.stdout.fileno(), False)
        except OSError:
            self._abort_helper(
                "native_protocol_error", "helper_nonblocking_failed"
            )
            raise DeviceEventBridgeError(
                "native_protocol_error", "helper_nonblocking_failed"
            ) from None
        deadline = time.monotonic() + self._handshake_timeout_s
        line, remainder = self._read_handshake_line(deadline)
        try:
            payload = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            self._abort_helper(
                "native_protocol_error", "handshake_not_json"
            )
            raise DeviceEventBridgeError(
                "native_protocol_error", "handshake_not_json"
            ) from None
        summary = self._validate_handshake(payload)
        self._handshake_summary = summary
        self._helper_ready = True
        # Preserve any bytes that arrived in the same read as the handshake
        # (e.g. a glued first normalized event) for normal line processing.
        self._line_buffer = remainder

    def _read_handshake_line(self, deadline: float) -> Tuple[bytes, bytes]:
        assert self._helper is not None
        assert self._helper.stdout is not None
        buffer = b""
        fd = self._helper.stdout.fileno()
        while b"\n" not in buffer:
            if len(buffer) > self._max_line_bytes:
                self._abort_helper(
                    "native_protocol_error", "handshake_too_large"
                )
                raise DeviceEventBridgeError(
                    "native_protocol_error", "handshake_too_large"
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._bump("helper_timeouts")
                self._record_error("native_handshake_timeout")
                self._abort_helper(
                    "native_handshake_timeout", "handshake_timeout"
                )
                raise DeviceEventBridgeError(
                    "native_handshake_timeout", "handshake_timeout"
                )
            try:
                ready, _, _ = select.select(
                    [fd], [], [], min(remaining, 0.05)
                )
            except InterruptedError:
                continue
            except OSError:
                self._abort_helper(
                    "native_protocol_error", "helper_select_failed"
                )
                raise DeviceEventBridgeError(
                    "native_protocol_error", "helper_select_failed"
                ) from None
            if not ready:
                if self._helper.poll() is not None:
                    # A short-lived child may have written an installation
                    # failure handshake before exiting; drain pipe bytes
                    # before reporting helper_exited.
                    while True:
                        try:
                            avail, _, _ = select.select([fd], [], [], 0)
                        except OSError:
                            break
                        if not avail:
                            break
                        try:
                            chunk = os.read(fd, 4096)
                        except (BlockingIOError, OSError):
                            break
                        if chunk == b"":
                            break
                        buffer += chunk
                        if len(buffer) > self._max_line_bytes and b"\n" not in buffer:
                            self._abort_helper(
                                "native_protocol_error",
                                "handshake_too_large",
                            )
                            raise DeviceEventBridgeError(
                                "native_protocol_error",
                                "handshake_too_large",
                            )
                        if b"\n" in buffer:
                            break
                    if b"\n" in buffer:
                        break
                    self._abort_helper(
                        "native_helper_exited",
                        "helper_exited_during_handshake",
                    )
                    raise DeviceEventBridgeError(
                        "native_helper_exited",
                        "helper_exited_during_handshake",
                    )
                continue
            try:
                chunk = os.read(fd, 4096)
            except BlockingIOError:
                continue
            except OSError:
                self._abort_helper(
                    "native_protocol_error", "helper_read_failed"
                )
                raise DeviceEventBridgeError(
                    "native_protocol_error", "helper_read_failed"
                ) from None
            if chunk == b"":
                self._abort_helper(
                    "native_helper_exited",
                    "helper_exited_during_handshake",
                )
                raise DeviceEventBridgeError(
                    "native_helper_exited",
                    "helper_exited_during_handshake",
                )
            buffer += chunk
            if len(buffer) > self._max_line_bytes and b"\n" not in buffer:
                self._abort_helper(
                    "native_protocol_error", "handshake_too_large"
                )
                raise DeviceEventBridgeError(
                    "native_protocol_error", "handshake_too_large"
                )
        line, remainder = buffer.split(b"\n", 1)
        if len(line) > self._max_line_bytes:
            self._abort_helper(
                "native_protocol_error", "handshake_too_large"
            )
            raise DeviceEventBridgeError(
                "native_protocol_error", "handshake_too_large"
            )
        return line.rstrip(b"\r"), remainder

    def _validate_handshake(self, payload: object) -> Dict[str, object]:
        def fail(detail: str) -> DeviceEventBridgeError:
            self._abort_helper("native_protocol_error", detail)
            return DeviceEventBridgeError("native_protocol_error", detail)

        if not isinstance(payload, Mapping):
            raise fail("handshake_not_object")
        if payload.get("schema") != DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA:
            raise fail("handshake_schema_invalid")
        if payload.get("protocol") != DEVICE_EVENT_HELPER_PROTOCOL:
            raise fail("handshake_protocol_invalid")
        if payload.get("role") != "macos_device_event_bridge":
            raise fail("handshake_role_invalid")
        if payload.get("subscriptionId") != self._subscription_id:
            raise fail("handshake_subscription_invalid")
        if payload.get("deviceIO") != "none":
            raise fail("handshake_device_io_invalid")
        if payload.get("tokenChannel") is not False:
            raise fail("handshake_token_channel_invalid")
        if payload.get("rawSchema") != DEVICE_EVENT_RAW_SCHEMA:
            raise fail("handshake_raw_schema_invalid")
        if payload.get("normalizedSchema") != DEVICE_EVENT_NORMALIZED_SCHEMA:
            raise fail("handshake_normalized_schema_invalid")
        if payload.get("nativeLiveReceiverCompiled") is not True:
            raise fail("handshake_live_compile_flag_invalid")
        if payload.get("liveRegistrationDefault") is not False:
            raise fail("handshake_live_default_invalid")
        if payload.get("iosAvAudioSessionInterruptionAvailable") is not False:
            raise fail("handshake_ios_flag_invalid")
        if payload.get("streamMode") != "controlled_async_notification_stream":
            raise fail("handshake_stream_mode_invalid")
        if payload.get("edgeMetadata") is not False:
            raise fail("handshake_edge_metadata_invalid")
        if payload.get("engineObserverScope") != "specific_process_av_audio_engine_instance":
            raise fail("handshake_engine_scope_invalid")
        if payload.get("workspaceObserverScope") != "current_user_workspace_sleep_wake_only":
            raise fail("handshake_workspace_scope_invalid")
        capabilities = payload.get("capabilities")
        if not isinstance(capabilities, list) or not all(
            isinstance(item, str) and _safe_code(item)
            for item in capabilities
        ):
            raise fail("handshake_capabilities_invalid")
        live = self._native_mode == NATIVE_MODE_LIVE
        expected_mode = "live_macos_events" if live else "offline_synthetic_events"
        expected_listeners_mode = (
            "live_coreaudio_avengine_workspace_registered"
            if live
            else "offline_synthetic_no_os_registration"
        )
        if payload.get("mode") != expected_mode:
            raise fail("handshake_mode_invalid")
        if live and (
            payload.get("ok") is False
            or payload.get("error") == "native_listener_install_failed"
            or payload.get("realListenersRegistered") is False
        ):
            self._abort_helper(
                "native_listener_install_failed",
                "listeners_not_registered",
            )
            raise DeviceEventBridgeError(
                "native_listener_install_failed",
                "listeners_not_registered",
            )
        if payload.get("realListenersRegistered") is not live:
            raise fail("handshake_live_listeners_invalid")
        if payload.get("listenersMode") != expected_listeners_mode:
            raise fail("handshake_listeners_mode_invalid")
        if live:
            if payload.get("ok") is not True or payload.get("error") is not None:
                raise fail("handshake_live_not_ok")
        else:
            if payload.get("ok") is not True or payload.get("error") is not None:
                raise fail("handshake_offline_not_ok")
        return {
            "schema": payload["schema"],
            "protocol": payload["protocol"],
            "role": payload["role"],
            "runtime": payload.get("runtime"),
            "mode": payload["mode"],
            "native_mode": self._native_mode,
            "subscription_id": payload["subscriptionId"],
            "raw_schema": payload["rawSchema"],
            "normalized_schema": payload["normalizedSchema"],
            "device_io": payload["deviceIO"],
            "real_listeners_registered": live,
            "listeners_mode": payload["listenersMode"],
            "token_channel": False,
            "native_live_receiver_compiled": True,
            "live_registration_default": False,
            "ios_av_audio_session_interruption_available": False,
            "stream_mode": payload["streamMode"],
            "edge_metadata": False,
            "engine_observer_scope": payload["engineObserverScope"],
            "workspace_observer_scope": payload["workspaceObserverScope"],
            "capabilities": list(capabilities),
        }

    def _drop_queue_and_pending(self, counter: str) -> int:
        dropped = len(self._queue) + self._pending_synthetic
        self._queue.clear()
        self._pending_synthetic = 0
        if dropped:
            self._bump(counter, dropped)
        return dropped

    def _reset_native_subscription(
        self,
        *,
        reason: str,
        public_resubscribe: bool = False,
        fail_closed_on_failure: bool = False,
    ) -> Dict[str, object]:
        """Invalidate queue/in-flight/pipe/Swift snapshots and start fresh helper."""

        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if public_resubscribe:
            counter = "stale_subscription_dropped"
        else:
            counter = "stale_generation_dropped"
        self._drop_queue_and_pending(counter)
        self._line_buffer = b""
        self._cleanup_helper(graceful=True)
        self._subscription_generation += 1
        self._subscription_id = self._make_subscription_id()
        self._reset_subscription_state()
        self._known_device_generation = self._device.generation
        self._enabled = True
        self._started = True
        self._failed = None
        try:
            self._launch_helper_and_handshake()
        except DeviceEventBridgeError as exc:
            self._enabled = False
            self._failed = exc.code
            self._record_error(exc.code)
            if self._helper is not None:
                self._cleanup_helper(graceful=False, failed_code=exc.code)
            if fail_closed_on_failure:
                self._bump("unmonitored_fail_closed")
                self._attempt_safety_interrupt(
                    exc.code, "helper_restart_failed"
                )
            raise
        self._reliability_lost = False
        self._safety_held = False
        self._bump("native_state_resets")
        if reason == "external_generation":
            self._bump("external_generation_resets")
        elif reason == "recover":
            self._bump("recovery_resets")
        if public_resubscribe:
            self._bump("resubscribe_count")
        self._bump("helper_restarts")
        self._bump("handshake_count")
        return dict(self._handshake_summary or {})

    def _sync_external_generation(self) -> bool:
        terminal = self._device_terminal_reason()
        if terminal is not None:
            self._handle_device_terminal(terminal)
            return True
        current = self._device.generation
        if current == self._known_device_generation:
            return False
        # Host-side transition outside this bridge: discard queued/in-flight
        # events and the old helper pipe/Swift normalizer snapshots, then start
        # a fresh subscription bound to the new generation.
        self._drop_queue_and_pending("stale_generation_dropped")
        self._safety_held = False
        self._reliability_lost = False
        self._reset_native_subscription(reason="external_generation")
        return False

    def _handle_device_terminal(self, reason: str) -> None:
        if self._terminal_close_reason is None:
            self._terminal_close_reason = reason
        self._drop_queue_and_pending("terminal_dropped")
        if self._helper is not None:
            self._cleanup_helper(graceful=True)
        self._enabled = False
        self._started = False
        self._closed = True
        self._failed = None
        self._safety_held = False
        self._reliability_lost = False

    def resubscribe(self) -> Dict[str, object]:
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        terminal = self._device_terminal_reason()
        if terminal is not None:
            self._handle_device_terminal(terminal)
            raise DeviceEventBridgeError("bridge_closed", terminal)
        if not self._started:
            return self.start()
        if self._safety_held:
            # Explicit recovery is required; never leave a helper process
            # running while the bridge is fail-closed and unable to pump.
            self._drop_queue_and_pending("stale_subscription_dropped")
            if self._helper is not None:
                self._cleanup_helper(graceful=True)
            self._bump("resubscribe_rejected_safety")
            raise DeviceEventBridgeError(
                "event_reliability_lost", "explicit_recovery_required"
            )
        previous = self._subscription_generation
        summary = self._reset_native_subscription(
            reason="resubscribe",
            public_resubscribe=True,
            fail_closed_on_failure=True,
        )
        summary["resubscribed"] = True
        summary["previous_subscription_generation"] = previous
        return summary

    def close(self) -> Dict[str, object]:
        duplicate = self._closed and self._helper is None
        if duplicate:
            return self._close_summary(duplicate=True)
        if not self._closed:
            counter = (
                "terminal_dropped"
                if self._terminal_close_reason is not None
                else "stale_subscription_dropped"
            )
            self._drop_queue_and_pending(counter)
        self._cleanup_helper(graceful=True)
        self._enabled = False
        self._started = False
        self._closed = True
        self._safety_held = False
        return self._close_summary(duplicate=False)

    def _close_summary(self, *, duplicate: bool) -> Dict[str, object]:
        return {
            "schema": DEVICE_EVENT_BRIDGE_RESULT_SCHEMA,
            "kind": "close",
            "closed": True,
            "duplicate": duplicate,
            "enabled": False,
            "helper_exited": self._helper_exited,
            "helper_exit_code": self._helper_exit_code,
            "helper_forced_kill": self._helper_forced_kill,
            "pipes_closed": self._helper_pipes_closed,
            "cleanup_ok": self._helper_cleanup_ok,
            "cleanup_errors": self._helper_cleanup_errors,
        }

    # ------------------------------------------------------------------ helper process I/O
    def _cleanup_helper(
        self,
        *,
        graceful: bool,
        failed_code: Optional[str] = None,
    ) -> None:
        proc = self._helper
        if proc is None:
            self._helper_ready = False
            self._helper_pipes_closed = True
            self._helper_exited = True
            return
        if proc.poll() is None:
            if graceful and proc.stdin is not None:
                try:
                    payload = json.dumps({"op": "shutdown"}).encode("utf-8") + b"\n"
                    fd = proc.stdin.fileno()
                    view = memoryview(payload)
                    deadline = time.monotonic() + min(
                        0.2, self._close_timeout_s
                    )
                    while view:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        _, writable, _ = select.select(
                            [], [fd], [], remaining
                        )
                        if not writable:
                            break
                        try:
                            written = os.write(fd, view)
                        except BlockingIOError:
                            continue
                        except OSError:
                            self._helper_cleanup_errors += 1
                            break
                        view = view[written:]
                except (OSError, ValueError):
                    self._helper_cleanup_errors += 1
                try:
                    proc.stdin.close()
                except OSError:
                    self._helper_cleanup_errors += 1
            try:
                proc.wait(timeout=self._close_timeout_s)
            except subprocess.TimeoutExpired:
                try:
                    proc.kill()
                    self._helper_forced_kill = True
                    proc.wait(timeout=self._close_timeout_s)
                except (OSError, subprocess.TimeoutExpired):
                    self._helper_cleanup_errors += 1
            except OSError:
                self._helper_cleanup_errors += 1
        for stream in (proc.stdin, proc.stdout):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    self._helper_cleanup_errors += 1
        pipes_closed = (
            (proc.stdin is None or proc.stdin.closed)
            and (proc.stdout is None or proc.stdout.closed)
        )
        exited = proc.poll() is not None
        if not exited:
            self._helper_cleanup_errors += 1
        self._helper_pipes_closed = pipes_closed
        self._helper_exited = exited
        self._helper_exit_code = proc.returncode
        self._helper_cleanup_ok = (
            exited and pipes_closed and self._helper_cleanup_errors == 0
        )
        self._helper_ready = False
        self._helper = None
        if failed_code:
            self._record_error(failed_code)

    def _abort_helper(
        self,
        code: str,
        detail: str,
        *,
        graceful: bool = False,
    ) -> None:
        self._failed = code
        self._enabled = False
        if code == "native_protocol_error":
            self._bump("protocol_errors")
            self._bump("helper_failures")
        elif code in (
            "native_handshake_timeout",
            "native_event_timeout",
            "native_write_timeout",
        ):
            self._bump("helper_timeouts")
            self._bump("helper_failures")
        elif code not in ("event_reliability_lost",):
            self._bump("helper_failures")
        dropped = len(self._queue) + self._pending_synthetic
        if dropped:
            self._bump("failure_dropped", dropped)
        self._queue.clear()
        self._pending_synthetic = 0
        self._line_buffer = b""
        self._record_error(code)
        self._cleanup_helper(graceful=graceful, failed_code=code)

    def _write_command(self, payload: Mapping[str, object]) -> None:
        self._ensure_operational()
        assert self._helper is not None and self._helper.stdin is not None
        try:
            encoded = (
                json.dumps(
                    payload,
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8")
                + b"\n"
            )
        except (TypeError, ValueError):
            raise DeviceEventBridgeError(
                "invalid_raw_event_argument", "not_json_serializable"
            ) from None
        if len(encoded) + 128 > self._max_line_bytes:
            raise DeviceEventBridgeError(
                "raw_event_too_large", "raw_event_exceeds_line_limit"
            )
        fd = self._helper.stdin.fileno()
        deadline = time.monotonic() + self._command_timeout_s
        view = memoryview(encoded)
        while view:
            if self._helper.poll() is not None:
                self._fail_native(
                    "native_helper_exited",
                    "helper_exited_during_write",
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._fail_native(
                    "native_write_timeout", "helper_write_timeout"
                )
            try:
                _, writable, _ = select.select(
                    [], [fd], [], min(remaining, 0.05)
                )
            except InterruptedError:
                continue
            except OSError:
                self._fail_native(
                    "native_protocol_error", "helper_write_select_failed"
                )
            if not writable:
                continue
            try:
                written = os.write(fd, view)
            except BlockingIOError:
                continue
            except OSError:
                self._fail_native(
                    "native_helper_exited", "helper_pipe_write_failed"
                )
            view = view[written:]

    def inject_raw_event(self, raw: Mapping[str, object]) -> int:
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if self._native_mode != NATIVE_MODE_OFFLINE:
            raise DeviceEventBridgeError(
                "live_mode_injection_disabled",
                "synthetic_injection_disabled_in_live_mode",
            )
        if not self._started:
            raise DeviceEventBridgeError("bridge_not_started")
        if self._failed is not None:
            raise DeviceEventBridgeError(self._failed)
        if self._safety_held:
            raise DeviceEventBridgeError(
                "event_reliability_lost", "explicit_recovery_required"
            )
        if not isinstance(raw, Mapping):
            raise DeviceEventBridgeError(
                "invalid_raw_event_argument", "raw_event_must_be_object"
            )
        terminal = self._device_terminal_reason()
        if terminal is not None:
            self._handle_device_terminal(terminal)
            raise DeviceEventBridgeError(terminal, "device_terminal")
        self._sync_external_generation()
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if len(self._queue) >= self._max_queue_events or self._pending_synthetic >= self._max_inflight_raw:
            # Pre-inject backpressure is explicit/retryable; no event was lost.
            self._bump("raw_inflight_overflow")
            raise DeviceEventBridgeError(
                "raw_inflight_overflow", "inflight_raw_limit_reached"
            )
        self._write_command({"op": "inject_synthetic", "raw": dict(raw)})
        self._pending_synthetic += 1
        self._bump("raw_injected")
        return self._pending_synthetic

    def _read_handshake_or_fail(self) -> None:
        raise AssertionError("unused")

    def _process_buffered_lines(self) -> int:
        processed = 0
        while b"\n" in self._line_buffer:
            raw_line, self._line_buffer = self._line_buffer.split(b"\n", 1)
            raw_line = raw_line.rstrip(b"\r")
            if len(raw_line) > self._max_line_bytes:
                self._fail_native(
                    "native_protocol_error", "normalized_line_too_large"
                )
            if not raw_line:
                continue
            try:
                text = raw_line.decode("utf-8")
            except UnicodeDecodeError:
                self._fail_native(
                    "native_protocol_error", "normalized_line_not_utf8"
                )
            self._process_normalized_line(text)
            processed += 1
        if len(self._line_buffer) > self._max_line_bytes:
            self._fail_native(
                "native_protocol_error", "normalized_line_too_large"
            )
        return processed

    def _read_stdout_once(self, timeout: float) -> bool:
        self._ensure_operational()
        # Process bytes preserved from a glued handshake read or previous
        # partial read before waiting on the pipe; this also makes progress
        # when the helper exits or sends no more bytes.
        if self._process_buffered_lines() > 0:
            return True
        assert self._helper is not None and self._helper.stdout is not None
        fd = self._helper.stdout.fileno()
        try:
            ready, _, _ = select.select([fd], [], [], max(0.0, timeout))
        except InterruptedError:
            return False
        except OSError:
            self._fail_native(
                "native_protocol_error", "helper_stdout_select_failed"
            )
        if not ready:
            return False
        try:
            chunk = os.read(fd, 4096)
        except BlockingIOError:
            return False
        except OSError:
            self._fail_native(
                "native_protocol_error", "helper_stdout_read_failed"
            )
        if chunk == b"":
            if self._helper.poll() is not None:
                self._fail_native("native_helper_exited", "helper_eof")
            try:
                self._helper.wait(timeout=0.1)
            except subprocess.TimeoutExpired:
                pass
            self._fail_native("native_helper_exited", "helper_eof")
        self._line_buffer += chunk
        self._process_buffered_lines()
        return True

    def _process_normalized_line(self, text: str) -> None:
        try:
            event = json.loads(text)
        except ValueError:
            self._fail_native(
                "native_protocol_error", "normalized_line_not_json"
            )
        if not isinstance(event, dict):
            self._fail_native(
                "native_protocol_error", "normalized_not_object"
            )
        self._bump("native_lines_received")
        if event.get("schema") != DEVICE_EVENT_NORMALIZED_SCHEMA:
            self._fail_native(
                "native_protocol_error", "normalized_schema_invalid"
            )
        if event.get("protocol") != DEVICE_EVENT_HELPER_PROTOCOL:
            self._fail_native(
                "native_protocol_error", "normalized_protocol_invalid"
            )
        if event.get("subscriptionId") != self._subscription_id:
            self._bump("stale_native_lines")
            return
        native_seq = event.get("nativeSequence")
        if not _strict_int(native_seq, minimum=1):
            self._fail_native(
                "native_protocol_error", "normalized_sequence_invalid"
            )
        if int(native_seq) <= self._last_native_sequence:
            self._bump("stale_native_lines")
            self._fail_native(
                "native_protocol_error", "normalized_sequence_not_monotonic"
            )
        self._last_native_sequence = int(native_seq)
        if "edgeEpoch" in event or "edgeSeq" in event:
            self._fail_native(
                "native_protocol_error", "normalized_edge_metadata_unexpected"
            )
        if self._pending_synthetic > 0:
            self._pending_synthetic -= 1
        origin = event.get("origin")
        source = event.get("source")
        accepted = event.get("accepted")
        if not isinstance(accepted, bool):
            self._fail_native(
                "native_protocol_error", "normalized_accepted_invalid"
            )
        if not self._origin_allowed(origin):
            self._fail_native(
                "native_protocol_error", "normalized_origin_invalid"
            )
        if accepted is False:
            reject_code = event.get("rejectCode")
            if not isinstance(reject_code, str) or reject_code not in _ALLOWED_REJECT_CODES:
                self._fail_native(
                    "native_protocol_error", "normalized_reject_code_invalid"
                )
            if event.get("kind") is not None:
                self._fail_native(
                    "native_protocol_error", "normalized_reject_kind_invalid"
                )
            mapping = {
                "duplicate_event": "native_rejected_duplicate",
                "out_of_order_event": "native_rejected_out_of_order",
                "invalid_raw_event": "native_rejected_invalid",
                "unsupported_raw_event": "native_rejected_unsupported",
            }
            self._bump(mapping[reject_code])
            self._last_native_event = {
                "accepted": False,
                "reject_code": reject_code,
                "native_sequence": int(native_seq),
                "origin": origin,
                "source": (
                    source
                    if isinstance(source, str) and source in _ALLOWED_SOURCES
                    else None
                ),
                "raw_sequence": event.get("rawSequence"),
            }
            return
        if not isinstance(source, str) or source not in _ALLOWED_SOURCES:
            self._fail_native(
                "native_protocol_error", "normalized_source_invalid"
            )
        kind = event.get("kind")
        if not isinstance(kind, str) or kind not in _ALLOWED_KINDS:
            self._fail_native(
                "native_protocol_error", "normalized_kind_invalid"
            )
        reason = event.get("reason")
        if not _safe_code(reason):
            self._fail_native(
                "native_protocol_error", "normalized_reason_invalid"
            )
        route_id = event.get("routeId")
        if route_id is not None and not _safe_code(route_id, 96):
            self._fail_native(
                "native_protocol_error", "normalized_route_invalid"
            )
        target = event.get("target")
        if target is not None and (
            not isinstance(target, str)
            or target not in ("output", "input", "both")
        ):
            self._fail_native(
                "native_protocol_error", "normalized_target_invalid"
            )
        supported = event.get("supported")
        format_value = event.get("format")
        if kind in ("format_changed", "format_unsupported"):
            if not isinstance(supported, bool) or not isinstance(
                format_value, Mapping
            ):
                self._fail_native(
                    "native_protocol_error", "normalized_format_invalid"
                )
            if kind == "format_changed" and supported is not True:
                self._fail_native(
                    "native_protocol_error",
                    "normalized_format_supported_invalid",
                )
            if kind == "format_unsupported" and supported is not False:
                self._fail_native(
                    "native_protocol_error",
                    "normalized_format_unsupported_invalid",
                )
            for key in _ALLOWED_FORMAT_KEYS:
                value = format_value.get(key)
                upper = 64 if key == "sampleWidth" else 384_000
                if not _strict_int(value, minimum=1, maximum=upper):
                    self._fail_native(
                        "native_protocol_error",
                        "normalized_format_field_invalid",
                    )
        elif supported is not None or format_value is not None:
            self._fail_native(
                "native_protocol_error", "normalized_unexpected_format"
            )
        raw_seq = event.get("rawSequence")
        if raw_seq is not None and not _strict_int(raw_seq):
            self._fail_native(
                "native_protocol_error", "normalized_raw_sequence_invalid"
            )
        raw_obs = event.get("rawObservedMs")
        if raw_obs is not None and not _strict_int(raw_obs):
            self._fail_native(
                "native_protocol_error", "normalized_raw_observed_invalid"
            )
        if kind == "reliability_lost":
            self._last_native_event = {
                "accepted": True,
                "kind": kind,
                "reason": reason,
                "native_sequence": int(native_seq),
                "origin": origin,
                "source": source,
            }
            self._fail_reliability("event_reliability_lost", reason)
        if kind == "ignored":
            self._bump("native_events_ignored")
            self._last_native_event = {
                "accepted": True,
                "kind": kind,
                "reason": reason,
                "native_sequence": int(native_seq),
                "origin": origin,
                "source": source,
                "route_id": route_id,
            }
            return
        self._bump("native_events_accepted")
        self._last_native_event = {
            "accepted": True,
            "kind": kind,
            "reason": reason,
            "route_id": route_id,
            "supported": supported,
            "native_sequence": int(native_seq),
            "origin": origin,
            "source": source,
        }
        if len(self._queue) >= self._max_queue_events:
            self._bump("queue_overflow_drops")
            self._fail_reliability("event_reliability_lost", "queue_overflow")
        self._queue.append(
            {
                "event": event,
                "subscription_generation": self._subscription_generation,
                "epoch": self._device_epoch,
            }
        )
        self._bump("queue_enqueued")
        self._counters["queue_peak"] = max(
            int(self._counters["queue_peak"]), len(self._queue)
        )

    # ------------------------------------------------------------------ waiting/polling
    def _wait_offline_pending(self, wait_ms: int) -> None:
        deadline = time.monotonic() + wait_ms / 1000.0
        while True:
            self._read_stdout_once(0.0)
            if self._pending_synthetic == 0 and not self._line_buffer:
                return
            if self._helper is not None and self._helper.poll() is not None:
                self._fail_native(
                    "native_helper_exited",
                    "helper_exited_with_pending_events",
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if self._line_buffer:
                    self._fail_native(
                        "native_protocol_error",
                        "incomplete_normalized_line",
                    )
                if self._pending_synthetic > 0:
                    self._fail_native(
                        "native_event_timeout",
                        "native_event_response_timeout",
                    )
                return
            self._read_stdout_once(min(remaining, 0.02))

    def _wait_live_event(self, wait_ms: int) -> int:
        deadline = time.monotonic() + wait_ms / 1000.0
        before = int(self._counters["native_lines_received"])
        while int(self._counters["native_lines_received"]) == before:
            self._read_stdout_once(0.0)
            if int(self._counters["native_lines_received"]) > before:
                break
            if self._helper is not None and self._helper.poll() is not None:
                self._fail_native(
                    "native_helper_exited", "helper_exited_while_idle"
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._bump("live_idle_waits")
                break
            self._read_stdout_once(min(remaining, 0.05))
        return int(self._counters["native_lines_received"]) - before

    def poll_native(
        self, *, wait_ms: int = 0, max_lines: Optional[int] = None
    ) -> int:
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if not self._started:
            raise DeviceEventBridgeError("bridge_not_started")
        if self._failed is not None:
            raise DeviceEventBridgeError(self._failed)
        if self._safety_held:
            raise DeviceEventBridgeError(
                "event_reliability_lost", "explicit_recovery_required"
            )
        if self._device_terminal_reason() is not None:
            self._sync_external_generation()
            return 0
        if not isinstance(wait_ms, int) or isinstance(wait_ms, bool) or wait_ms < 0:
            raise ValueError("wait_ms must be a non-negative integer")
        if max_lines is not None and (
            not isinstance(max_lines, int)
            or isinstance(max_lines, bool)
            or max_lines <= 0
        ):
            raise ValueError("max_lines must be a positive integer or None")
        self._sync_external_generation()
        if self._closed:
            return 0
        before = int(self._counters["native_lines_received"])
        if wait_ms > 0:
            if self._native_mode == NATIVE_MODE_LIVE:
                self._wait_live_event(wait_ms)
            elif max_lines is None:
                self._wait_offline_pending(wait_ms)
            else:
                deadline = time.monotonic() + wait_ms / 1000.0
                while int(self._counters["native_lines_received"]) - before < max_lines:
                    self._read_stdout_once(0.0)
                    if int(self._counters["native_lines_received"]) - before >= max_lines:
                        break
                    if (
                        self._pending_synthetic == 0
                        and not self._line_buffer
                    ):
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self._fail_native(
                            "native_event_timeout",
                            "native_event_response_timeout",
                        )
                    self._read_stdout_once(min(remaining, 0.02))
        else:
            self._read_stdout_once(0.0)
        return int(self._counters["native_lines_received"]) - before

    def pump(
        self,
        *,
        wait_ms: int = 0,
        max_events: Optional[int] = None,
    ) -> List[Dict[str, object]]:
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if not self._started:
            raise DeviceEventBridgeError("bridge_not_started")
        if self._failed is not None:
            raise DeviceEventBridgeError(self._failed)
        if self._safety_held:
            raise DeviceEventBridgeError(
                "event_reliability_lost", "explicit_recovery_required"
            )
        if not isinstance(wait_ms, int) or isinstance(wait_ms, bool) or wait_ms < 0:
            raise ValueError("wait_ms must be a non-negative integer")
        if self._device_terminal_reason() is not None:
            self._sync_external_generation()
            return []
        self._sync_external_generation()
        if self._closed:
            return []
        if wait_ms > 0:
            if self._native_mode == NATIVE_MODE_LIVE:
                self._wait_live_event(wait_ms)
            else:
                self._wait_offline_pending(wait_ms)
        else:
            self._read_stdout_once(0.0)
        return self.dispatch_pending(max_events=max_events)

    def dispatch_pending(
        self, *, max_events: Optional[int] = None
    ) -> List[Dict[str, object]]:
        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if not self._started:
            raise DeviceEventBridgeError("bridge_not_started")
        if self._failed is not None:
            raise DeviceEventBridgeError(self._failed)
        if self._safety_held:
            raise DeviceEventBridgeError(
                "event_reliability_lost", "explicit_recovery_required"
            )
        if max_events is not None and (
            not isinstance(max_events, int)
            or isinstance(max_events, bool)
            or max_events <= 0
        ):
            raise ValueError("max_events must be a positive integer or None")
        if self._device_terminal_reason() is not None:
            self._sync_external_generation()
            return []
        self._sync_external_generation()
        if self._closed:
            return []
        results: List[Dict[str, object]] = []
        limit = len(self._queue) if max_events is None else max_events
        while self._queue and len(results) < limit:
            item = self._queue.popleft()
            event = item["event"]
            if item["subscription_generation"] != self._subscription_generation:
                self._bump("stale_subscription_dropped")
                result = {
                    "schema": DEVICE_EVENT_BRIDGE_RESULT_SCHEMA,
                    "kind": event.get("kind"),
                    "outcome": "stale_subscription",
                }
                self._append_result(result)
                results.append(result)
                continue
            if item["epoch"] != self._device_epoch:
                self._bump("stale_generation_dropped")
                result = {
                    "schema": DEVICE_EVENT_BRIDGE_RESULT_SCHEMA,
                    "kind": event.get("kind"),
                    "outcome": "stale_generation",
                }
                self._append_result(result)
                results.append(result)
                continue
            result = self._dispatch_one(event)
            self._append_result(result)
            results.append(result)
            self._known_device_generation = self._device.generation
        return results

    def _append_result(self, result: Dict[str, object]) -> None:
        self._results.append(dict(result))

    def _attempt_safety_interrupt(
        self, code: str, detail: str
    ) -> Dict[str, object]:
        base: Dict[str, object] = {
            "schema": DEVICE_EVENT_BRIDGE_RESULT_SCHEMA,
            "kind": "reliability_lost",
            "outcome": "safety_noop",
            "error_code": code,
            "detail": detail,
            "state_before": self._device.state,
        }
        terminal = self._device_terminal_reason()
        if terminal is not None:
            self._bump("safety_skipped_terminal")
            base.update(
                outcome="safety_skipped_terminal",
                detail=terminal,
                state_after=self._device.state,
                generation_after=self._device.generation,
            )
            self._append_result(base)
            return base
        if self._device.generation != self._known_device_generation:
            self._bump("safety_skipped_external_generation")
            base.update(
                outcome="safety_skipped_external_generation",
                state_after=self._device.state,
                generation_after=self._device.generation,
            )
            self._append_result(base)
            return base
        if self._device.state == "running" and self._device.token is not None:
            seq, observed = self._next_envelope()
            token = self._device.token
            assert token is not None
            try:
                transition = self._device.system_interrupt_start(
                    token,
                    reason="native_event_reliability_lost",
                    event_seq=seq,
                    observed_ms=observed,
                    device_id=self._device.device_id,
                    lifecycle_generation=self._device.generation,
                )
            except DeviceVoiceError as exc:
                self._known_device_generation = self._device.generation
                self._bump("device_error_events")
                self._record_error(exc.code)
                if self._device.state == "interrupted":
                    self._safety_held = True
                    self._bump("safety_hold_preserved")
                base.update(
                    outcome="safety_interrupt_error",
                    error_code=exc.code,
                    state_after=self._device.state,
                    generation_after=self._device.generation,
                    transition=(
                        _sanitize_transition(exc.transition)
                        if isinstance(exc.transition, Mapping)
                        else None
                    ),
                )
                self._append_result(base)
                return base
            self._known_device_generation = self._device.generation
            self._safety_held = True
            self._bump("safety_interrupts")
            base.update(
                outcome="safety_interrupt",
                operation="system_interrupt_start",
                state_after=self._device.state,
                generation_after=self._device.generation,
                transition=_sanitize_transition(transition),
            )
            self._append_result(base)
            return base
        if self._device.state == "interrupted":
            if self._safety_held:
                self._bump("safety_hold_preserved")
                outcome = "safety_hold_preserved"
            else:
                # Pre-existing V13 interrupt hold (normal system interrupt):
                # preserve it and do not take ownership; the matching
                # system_resume event must end it.
                self._bump("existing_interrupt_preserved")
                outcome = "existing_interrupt_preserved"
            base.update(
                outcome=outcome,
                state_after=self._device.state,
                generation_after=self._device.generation,
            )
            self._append_result(base)
            return base
        self._bump("safety_skipped_state")
        base.update(
            outcome="safety_skipped_state",
            state_after=self._device.state,
            generation_after=self._device.generation,
        )
        self._append_result(base)
        return base

    def _fail_reliability(
        self, code: str, detail: str, *, graceful: bool = True
    ) -> None:
        if not self._reliability_lost:
            self._reliability_lost = True
            self._bump("reliability_losses")
            self._attempt_safety_interrupt(code, detail)
        self._abort_helper(code, detail, graceful=graceful)
        raise DeviceEventBridgeError(code, detail)

    def _fail_native(
        self,
        code: str,
        detail: str,
        *,
        graceful: bool = False,
    ) -> None:
        if (
            self._helper_ready
            and not self._reliability_lost
            and not self._closed
        ):
            self._reliability_lost = True
            self._bump("reliability_losses")
            self._attempt_safety_interrupt(code, detail)
        self._abort_helper(code, detail, graceful=graceful)
        raise DeviceEventBridgeError(code, detail)

    def _dispatch_one(self, event: Mapping[str, object]) -> Dict[str, object]:
        kind = str(event["kind"])
        reason = str(event.get("reason") or kind)
        route_id = event.get("routeId")
        route_arg = route_id if isinstance(route_id, str) else None
        state = self._device.state
        base: Dict[str, object] = {
            "schema": DEVICE_EVENT_BRIDGE_RESULT_SCHEMA,
            "kind": kind,
            "source": event.get("source"),
            "origin": event.get("origin"),
            "native_sequence": event.get("nativeSequence"),
            "route_id": route_arg,
            "state_before": state,
        }

        def suppress(detail: str) -> Dict[str, object]:
            self._bump("suppressed_state_events")
            result = dict(base)
            result.update(
                outcome="suppressed",
                detail=detail,
                state_after=self._device.state,
                generation_after=self._device.generation,
            )
            return result

        if state in ("revoked", "closed"):
            return suppress("device_terminal")
        if state == "initialized" or self._device.token is None:
            return suppress("no_current_token")

        def call(
            operation: str,
            invocation: Any,
            *,
            held_loss: bool = False,
            expect_format_reject: bool = False,
            expect_state_reject: bool = False,
        ) -> Dict[str, object]:
            token = self._device.token
            assert token is not None
            seq, observed = self._next_envelope()
            envelope = {
                "event_seq": seq,
                "observed_ms": observed,
                "device_id": self._device.device_id,
                "lifecycle_generation": self._device.generation,
            }
            self._bump("dispatched_events")
            try:
                transition = invocation(token, envelope)
            except DeviceVoiceError as exc:
                self._known_device_generation = self._device.generation
                transition = exc.transition
                result = dict(base)
                result.update(
                    operation=operation,
                    error_code=exc.code,
                    state_after=self._device.state,
                    generation_after=self._device.generation,
                    transition=(
                        _sanitize_transition(transition)
                        if isinstance(transition, Mapping)
                        else None
                    ),
                )
                if expect_format_reject and exc.code == "format_unsupported":
                    self._bump("format_rejected_events")
                    result["outcome"] = "format_rejected"
                elif expect_state_reject or exc.code in (
                    "device_interrupted",
                    "device_not_running",
                    "closed",
                    "revoked",
                    "device_already_running",
                    "not_recoverable",
                ):
                    self._bump("suppressed_state_events")
                    result["outcome"] = "rejected_state"
                else:
                    self._bump("device_error_events")
                    self._record_error(exc.code)
                    result["outcome"] = "device_error"
                return result
            self._known_device_generation = self._device.generation
            duplicate = bool(transition.get("duplicate"))
            state_after = self._device.state
            result = dict(base)
            result.update(
                operation=operation,
                state_after=state_after,
                generation_after=self._device.generation,
                duplicate=duplicate,
                transition=_sanitize_transition(transition),
            )
            if duplicate:
                self._bump("duplicate_events")
                result["outcome"] = "duplicate"
            elif held_loss and state_after == "interrupted":
                self._bump("held_loss_events")
                result["outcome"] = "held"
            else:
                self._bump("applied_events")
                result["outcome"] = "applied"
            return result

        def call_kwargs(
            operation: str,
            method: str,
            *,
            route: Optional[str] = None,
            input_format: Optional[PcmFormat] = None,
            output_format: Optional[PcmFormat] = None,
            reason_text: Optional[str] = None,
            held_loss: bool = False,
            expect_format_reject: bool = False,
            expect_state_reject: bool = False,
        ) -> Dict[str, object]:
            def invoke(
                token: DeviceToken, envelope: Mapping[str, int]
            ) -> Dict[str, object]:
                kwargs: Dict[str, object] = dict(envelope)
                if method == "switch_route":
                    return self._device.switch_route(
                        route or "", token, **kwargs
                    )
                if method == "reconnect":
                    return self._device.reconnect(
                        token, route_id=route, **kwargs
                    )
                if method == "format_change":
                    return self._device.format_change(
                        token,
                        input_format=input_format,
                        output_format=output_format,
                        route_id=route,
                        **kwargs,
                    )
                if method == "device_lost":
                    return self._device.device_lost(
                        token, reason=reason_text or "device_lost", **kwargs
                    )
                if method == "stream_disconnected":
                    return self._device.stream_disconnected(
                        token,
                        reason=reason_text or "stream_disconnected",
                        **kwargs,
                    )
                if method == "system_interrupt_start":
                    return self._device.system_interrupt_start(
                        token,
                        reason=reason_text or "system_interrupt",
                        **kwargs,
                    )
                if method == "system_interrupt_end":
                    return self._device.system_interrupt_end(
                        token, route_id=route, **kwargs
                    )
                raise AssertionError("unsupported bridge method")

            return call(
                operation,
                invoke,
                held_loss=held_loss,
                expect_format_reject=expect_format_reject,
                expect_state_reject=expect_state_reject,
            )

        if kind == "route_changed":
            if state in ("running", "interrupted") and route_arg:
                return call_kwargs(
                    "switch_route", "switch_route", route=route_arg
                )
            return suppress("route_or_state_missing")
        if kind == "same_name_reconnect":
            if state == "running":
                return call_kwargs(
                    "reconnect", "reconnect", route=route_arg
                )
            if state == "interrupted":
                return call_kwargs(
                    "device_lost",
                    "device_lost",
                    reason_text="native_same_name_reconnect_while_interrupted",
                    held_loss=True,
                )
            return suppress("state_" + state)
        if kind == "configuration_changed":
            if state == "running":
                return call_kwargs(
                    "reconnect", "reconnect", route=route_arg
                )
            if state == "interrupted":
                return call_kwargs(
                    "device_lost",
                    "device_lost",
                    reason_text="native_configuration_changed_while_interrupted",
                    held_loss=True,
                )
            return suppress("state_" + state)
        if kind == "device_lost":
            if state in ("running", "interrupted", "error", "stopped"):
                return call_kwargs(
                    "device_lost",
                    "device_lost",
                    reason_text="native_device_lost",
                    held_loss=state == "interrupted",
                )
            return suppress("state_" + state)
        if kind == "stream_disconnected":
            if state in ("running", "interrupted", "error", "stopped"):
                return call_kwargs(
                    "stream_disconnected",
                    "stream_disconnected",
                    reason_text="native_stream_disconnected",
                    held_loss=state == "interrupted",
                )
            return suppress("state_" + state)
        if kind in ("format_changed", "format_unsupported"):
            supported = bool(event.get("supported")) and kind == "format_changed"
            if state == "running":
                if supported:
                    return call_kwargs(
                        "format_change",
                        "format_change",
                        route=route_arg,
                        input_format=SUPPORTED_INPUT_FORMAT,
                        output_format=SUPPORTED_OUTPUT_FORMAT,
                    )
                unsupported_probe = PcmFormat(
                    sample_rate=48000, channels=1, sample_width=2
                )
                return call_kwargs(
                    "format_change",
                    "format_change",
                    input_format=unsupported_probe,
                    output_format=unsupported_probe,
                    expect_format_reject=True,
                )
            if state in ("interrupted", "stopped", "error"):
                return call_kwargs(
                    "format_change",
                    "format_change",
                    route=route_arg,
                    input_format=SUPPORTED_INPUT_FORMAT,
                    output_format=SUPPORTED_OUTPUT_FORMAT,
                    expect_state_reject=True,
                )
            return suppress("state_" + state)
        if kind == "system_interrupt":
            if state in ("running", "interrupted"):
                return call_kwargs(
                    "system_interrupt_start",
                    "system_interrupt_start",
                    reason_text=reason,
                )
            return suppress("state_" + state)
        if kind == "system_resume":
            if state == "interrupted":
                return call_kwargs(
                    "system_interrupt_end",
                    "system_interrupt_end",
                    route=route_arg,
                )
            if state == "running":
                return suppress("already_running")
            return suppress("state_" + state)
        return suppress("unsupported_kind")

    def recover(self, *, route_id: Optional[str] = None) -> Dict[str, object]:
        """Explicit host recovery; never automatic. Resets old queue/pipe/snapshots."""

        if self._closed:
            raise DeviceEventBridgeError("bridge_closed")
        if not self._started:
            raise DeviceEventBridgeError("bridge_not_started")
        if route_id is not None and (
            not isinstance(route_id, str) or not route_id
        ):
            raise ValueError("route_id must be a non-empty string or None")
        terminal = self._device_terminal_reason()
        if terminal is not None:
            self._handle_device_terminal(terminal)
            raise DeviceEventBridgeError(terminal, "device_terminal")
        if self._device.generation != self._known_device_generation:
            self._sync_external_generation()
        if self._device.state == "interrupted" and not self._safety_held:
            # This is a normal V13 interrupt hold, not a bridge-owned safety
            # interrupt. Never end it on the caller's behalf or bypass stacked
            # loss semantics; rebuild monitoring via resubscribe() and let the
            # matching system_resume event end it.
            raise DeviceEventBridgeError(
                "device_interrupted", "existing_interrupt_preserved"
            )
        transition: Optional[Dict[str, object]] = None
        try:
            if self._device.state == "interrupted" and self._safety_held:
                token = self._device.token
                assert token is not None
                seq, observed = self._next_envelope()
                transition = self._device.system_interrupt_end(
                    token,
                    route_id=route_id,
                    event_seq=seq,
                    observed_ms=observed,
                    device_id=self._device.device_id,
                    lifecycle_generation=self._device.generation,
                )
                if self._device.state == "error":
                    token = self._device.token
                    seq, observed = self._next_envelope()
                    transition = self._device.recover(
                        token,
                        route_id=route_id,
                        event_seq=seq,
                        observed_ms=observed,
                        device_id=self._device.device_id,
                        lifecycle_generation=self._device.generation,
                    )
            elif self._device.state in (
                "error",
                "stopped",
                "initialized",
                "running",
            ):
                token = self._device.token
                seq, observed = self._next_envelope()
                transition = self._device.recover(
                    token,
                    route_id=route_id,
                    event_seq=seq,
                    observed_ms=observed,
                    device_id=self._device.device_id,
                    lifecycle_generation=self._device.generation,
                )
            else:
                raise DeviceEventBridgeError(
                    self._device.state, "device_not_recoverable"
                )
        except DeviceVoiceError as exc:
            self._known_device_generation = self._device.generation
            raise
        assert transition is not None
        self._known_device_generation = self._device.generation
        self._bump("recovery_calls")
        self._safety_held = False
        self._reliability_lost = False
        self._append_result(
            {
                "schema": DEVICE_EVENT_BRIDGE_RESULT_SCHEMA,
                "kind": "explicit_recover",
                "outcome": "applied",
                "state_after": self._device.state,
                "generation_after": self._device.generation,
                "transition": _sanitize_transition(transition),
            }
        )
        # Explicit recovery must invalidate queued/in-flight events, the old
        # helper pipe, and Swift normalizer snapshots for the next generation.
        self._reset_native_subscription(
            reason="recover", fail_closed_on_failure=True
        )
        return transition

    # ------------------------------------------------------------------ diagnostics
    def diagnostics(self) -> Dict[str, object]:
        live = self._native_mode == NATIVE_MODE_LIVE
        return {
            "schema": DEVICE_EVENT_BRIDGE_DIAGNOSTICS_SCHEMA,
            "enabled": self.enabled,
            "started": self._started,
            "closed": self._closed,
            "native_mode": self._native_mode,
            "default_enabled": DEFAULT_DEVICE_EVENT_BRIDGE_ENABLED,
            "safety_held": self._safety_held,
            "reliability_lost": self._reliability_lost,
            "hold_ownership": (
                "bridge_safety"
                if self._safety_held
                else (
                    "v13_existing"
                    if self._device.state == "interrupted"
                    else "none"
                )
            ),
            "terminal_close_reason": self._terminal_close_reason,
            "failure_code": self._failed,
            "subscription_id": self._subscription_id,
            "subscription_generation": self._subscription_generation,
            "device_epoch": self._device_epoch,
            "device": {
                "state": self._device.state,
                "generation": self._device.generation,
                "voice_enabled": self._device.voice_enabled,
                "revoked": self._device.revoked,
                "closed": self._device.closed,
            },
            "helper": {
                "protocol": DEVICE_EVENT_HELPER_PROTOCOL,
                "ready": self._helper_ready,
                "runtime": (
                    self._handshake_summary or {}
                ).get("runtime"),
                "mode": (self._handshake_summary or {}).get("mode"),
                "native_mode": self._native_mode,
                "device_io": "none",
                "real_listeners_registered": (
                    self._handshake_summary or {}
                ).get("real_listeners_registered", False),
                "listeners_mode": (
                    self._handshake_summary or {}
                ).get("listeners_mode"),
                "native_live_receiver_compiled": True,
                "live_registration_default": False,
                "ios_av_audio_session_interruption_available": False,
                "stream_mode": "controlled_async_notification_stream",
                "edge_metadata": False,
                "engine_observer_scope": "specific_process_av_audio_engine_instance",
                "workspace_observer_scope": "current_user_workspace_sleep_wake_only",
                "token_channel": False,
                "cross_process_token_reconstruction": False,
                "helper_exited": self._helper_exited,
                "helper_exit_code": self._helper_exit_code,
                "helper_forced_kill": self._helper_forced_kill,
                "pipes_closed": self._helper_pipes_closed,
                "cleanup_ok": self._helper_cleanup_ok,
                "cleanup_errors": self._helper_cleanup_errors,
                "failure_code": self._failed,
                "timeouts": int(self._counters["helper_timeouts"]),
                "abnormal_exit_detected": self._failed
                in ("native_helper_exited", "native_event_timeout"),
            },
            "normalization": {
                "path": "swift_helper_async_stream_to_normalized_json",
                "raw_schema": DEVICE_EVENT_RAW_SCHEMA,
                "normalized_schema": DEVICE_EVENT_NORMALIZED_SCHEMA,
                "python_fake_event_fallback": False,
                "synthetic_events_use_same_swift_stream": True,
                "live_macos_callbacks_compiled_same_stream": True,
                "live_mode_selected": live,
                "offline_cannot_launch_live_helper": not live,
                "origin_policy": (
                    "live_macos_only" if live else "synthetic_origins_only"
                ),
            },
            "queue": {
                "capacity": self._max_queue_events,
                "current": len(self._queue),
                "peak": int(self._counters["queue_peak"]),
                "raw_inflight_capacity": self._max_inflight_raw,
                "raw_inflight_current": self._pending_synthetic,
                "raw_inflight_overflow_drops": int(
                    self._counters["raw_inflight_overflow"]
                ),
                "overflow_drops": int(self._counters["queue_overflow_drops"]),
            },
            "counters": dict(self._counters),
            "last_native_event": (
                dict(self._last_native_event)
                if self._last_native_event is not None
                else None
            ),
            "recent_error_codes": list(self._recent_error_codes),
            "history": {
                "results_current": len(self._results),
                "results_capacity": self._max_results,
                "results": [dict(item) for item in self._results],
            },
            "handshake": (
                dict(self._handshake_summary)
                if self._handshake_summary is not None
                else None
            ),
        }


__all__ = [
    "DEFAULT_DEVICE_EVENT_BRIDGE_ENABLED",
    "DEFAULT_DEVICE_EVENT_HELPER_PATH",
    "DEVICE_EVENT_BRIDGE_DIAGNOSTICS_SCHEMA",
    "DEVICE_EVENT_BRIDGE_RESULT_SCHEMA",
    "DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA",
    "DEVICE_EVENT_HELPER_PROTOCOL",
    "DEVICE_EVENT_NORMALIZED_SCHEMA",
    "DEVICE_EVENT_RAW_SCHEMA",
    "NATIVE_MODE_LIVE",
    "NATIVE_MODE_OFFLINE",
    "NATIVE_MODES",
    "DeviceEventBridgeError",
    "NativeDeviceEventBridge",
]
