"""V15/V16 single-owner, bounded, stoppable voice runtime for V13 + V14.

V15/V16 does not build a new audio engine or event bridge.  One worker thread
is the sole owner of a ``DeviceVoiceSession`` (V13) and a
``NativeDeviceEventBridge`` (V14) after ``DeviceVoiceRuntime.start()``.
Producers submit bounded commands to that worker; the worker serially drives
V13 audio/control and V14 native events, and stops cleanly on ``stop`` /
``revoke`` / ``close``.  V16 adds an explicit, default-off ``auto_advance``
mode in which that same worker advances V13 from an absolute monotonic
wall-clock schedule and publishes sanitized results into a bounded output
queue consumed via ``poll_output()``; the default manual mode is unchanged.

Key semantics (controlled offline validation only; no live OS listeners,
audio devices, hardware I/O, network, credentials or permissions are touched):

* Default disabled: constructing a runtime starts no thread/helper/device.
  ``start()`` explicitly starts the device if needed and the bridge under the
  worker thread.
* One worker thread owns all V13/V14 calls.  Calls from inside a worker-thread
  callback (for example V13's ``frame_observer``) are rejected with
  ``runtime_reentrant``; there is no blocking wait on the worker itself.
* Bounded shared command capacity for normal audio + native-event queues.
  Control commands (close/stop/revoke/recover/resubscribe/diagnostics) bypass
  that capacity so close/revoke/stop are never blocked by a full queue.
* Priority/ordering: pending control commands first (close > revoke > stop >
  diagnostics > recover > resubscribe_native), then queued native events,
  then normal audio/control commands.  Native events are processed before
  subsequent normal audio commands.  A command already executing on the
  worker completes atomically before the next priority boundary; observable
  ordering is the completion order recorded in bounded task summaries.
  A fairness burst limit prevents an event storm from starving normal
  commands indefinitely.
* Queue binding/ownership: token-gated commands capture the runtime's current
  ``DeviceToken`` at submission; handle controls capture the current
  ``DevicePlaybackHandle`` unless one is passed explicitly.  V13 still
  validates the original object, owner, generation and state, so stale,
  foreign, old-playback or reconstructed tokens/handles cannot affect a new
  generation or another instance.  V15 never serializes or reconstructs
  tokens across processes.
* Clock/render ownership: only the worker calls V13.  By default (manual
  mode, ``auto_advance=False``) the host submits
  ``advance_output(ms, device_clock_ms=...)`` commands; the worker executes
  them serially and returns V13 events.  The worker does not autonomously
  advance audio clock; idle event polling never advances the device clock.
  With explicit ``auto_advance=True`` (V16) the same worker executes the
  wall-clock advance lane instead, and every manual advance submission
  (including generic ``submit("advance_output", ...)``) is rejected with
  ``runtime_auto_advance_enabled``.  V13 remains the per-generation clock
  continuity, render, receipt and lip authority in both modes.
* Completion/cancel/timeout: ``RuntimeTask.result()`` waits for completion.
  ``cancel()`` before dispatch removes the queued task so it can never
  execute later.  A host wait timeout on an undispatched normal/event task
  removes it (``timed_out``, no effect); a task deadline expires queued
  tasks in the worker before dispatch.  An already-dispatched operation is
  atomic and is not cancelled mid-call (timeout reports ``dispatched=True``).
  Control/lifecycle commands are never silently dropped by a wait timeout.
* Close/stop/revoke priority: pending normal/event tasks are cleared and
  completed with explicit errors; late submissions are rejected; close/stop
  close the bridge (reaping the Swift helper) and stop/close the device.
  ``stop``/``close``/``revoke`` are idempotent at the runtime boundary.
* Bridge/V14 reliability semantics are preserved: queue overflow, helper
  abnormal exit/timeout/protocol error or ``reliability_lost`` fail closed in
  V14 (V13 safety interrupt, one terminal receipt, lip zero), pending runtime
  tasks fail explicitly, normal/event submissions are rejected until explicit
  ``recover()`` / ``resubscribe_native()``; bridge failures never auto-resume
  old playback.
* V16 auto-drive/output: ``auto_advance=False`` by default (manual mode
  unchanged); explicit ``auto_advance=True`` drives V13 with absolute
  monotonic deadlines, bounded catch-up, resync/long-pause/clock fault
  fail-closed suspension requiring ``resume_auto()``, generation/playback/
  interrupt/recover baseline resets, and no automatic playback or fake input.
  Output is a bounded queue (``max_output_pending``): normal advance items are
  evicted oldest-first under pressure; critical terminal/transition receipts
  displace normal items and pause auto on an all-critical full queue.  Old
  normal output is invalidated on generation/cancel/revoke/stop/close and
  never crosses generation boundaries.  Output items are sanitized metadata
  (generation, times, actual V13 render/consumption/lip deltas, receipts), not
  raw PCM/text.
* Diagnostics are bounded and sanitized: counters, recent task summaries
  (no raw PCM/raw event bodies), queue depths/peaks, worker state, and V13/V14
  bounded snapshots.  Raw content is never retained in diagnostics/history.
"""

from __future__ import annotations

from collections import OrderedDict, deque
import copy
from dataclasses import dataclass, replace as dataclass_replace
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Mapping, Optional, Sequence, Tuple
import weakref

from device_event_bridge import (
    NATIVE_MODE_OFFLINE,
    DeviceEventBridgeError,
    NativeDeviceEventBridge,
)
from device_voice import (
    DevicePlaybackHandle,
    DeviceToken,
    DeviceVoiceError,
    DeviceVoiceSession,
)


RUNTIME_DIAGNOSTICS_SCHEMA = "v15.voice-runtime.diagnostics.v1"
RUNTIME_RESULT_SCHEMA = "v15.voice-runtime.result.v1"
RUNTIME_TASK_SCHEMA = "v15.voice-runtime.task.v1"
OUTPUT_ITEM_SCHEMA = "v16.voice-runtime-output-item.v1"
AUTO_DIAGNOSTICS_SCHEMA = "v16.voice-runtime-auto.v1"
OUTPUT_DIAGNOSTICS_SCHEMA = "v16.voice-runtime-output.v1"
PCM_FRAME_SCHEMA = "v17.voice-runtime-pcm-frame.v1"
PCM_DIAGNOSTICS_SCHEMA = "v17.voice-runtime-pcm.v1"
PCM_SAMPLE_RATE = 24000
PCM_CHANNELS = 1
PCM_SAMPLE_WIDTH_BYTES = 2
PCM_FRAME_MS = 10
PCM_FRAME_FRAMES = 240
PCM_FRAME_BYTES = PCM_FRAME_FRAMES * PCM_SAMPLE_WIDTH_BYTES
PCM_ENCODING = "pcm_s16le"
DEFAULT_MAX_PCM_PENDING = 8
DEFAULT_DEVICE_VOICE_RUNTIME_ENABLED = False
DEFAULT_MAX_PENDING_COMMANDS = 16
DEFAULT_IDLE_POLL_MS = 25
DEFAULT_EVENT_TIMEOUT_MS = 1500
DEFAULT_EVENT_BURST_LIMIT = 8
DEFAULT_MAX_CONTROL_PENDING = 4
DEFAULT_AUTO_TICK_MS = 10
DEFAULT_AUTO_MAX_CATCHUP_TICKS = 4
DEFAULT_AUTO_LONG_PAUSE_MS = 1000
DEFAULT_MAX_OUTPUT_PENDING = 32
DEFAULT_MAX_RECENT_TASKS = 32
DEFAULT_MAX_RECENT_ERRORS = 16
WORKER_THREAD_NAME = "v15.voice-runtime"

_CONTROL_PRIORITY = {
    "close": 0,
    "revoke": 1,
    "stop": 2,
}
_CONTROL_OPS = frozenset(_CONTROL_PRIORITY)
_URGENT_CONTROL_OPS = frozenset({"close", "revoke", "stop"})
_AUX_CONTROL_OPS = frozenset(
    {"diagnostics", "recover", "resubscribe_native"}
)
_EVENT_OPS = frozenset({"native_event"})
_NORMAL_OPS = frozenset(
    {
        "push_input",
        "advance_output",
        "finish_input",
        "drain_events",
        "cancel_input",
        "begin_input_turn",
        "set_voice_enabled",
        "start_text_turn",
        "append_text_segment",
        "end_text_input",
        "interrupt_playback",
        "cancel_playback",
    }
)
_ALL_OPS = _NORMAL_OPS | _EVENT_OPS | _CONTROL_OPS
_TOKEN_OPS = frozenset(
    {
        "push_input",
        "advance_output",
        "finish_input",
        "drain_events",
        "cancel_input",
        "begin_input_turn",
        "set_voice_enabled",
        "start_text_turn",
        "interrupt_playback",
        "cancel_playback",
    }
)
_HANDLE_OPS = frozenset(
    {
        "append_text_segment",
        "end_text_input",
        "interrupt_playback",
        "cancel_playback",
    }
)
_REQUIRED_HANDLE_OPS = frozenset({"append_text_segment", "end_text_input"})
_BRIDGE_FAILURE_CODES = frozenset(
    {
        "native_unavailable",
        "native_protocol_error",
        "native_helper_exited",
        "native_handshake_timeout",
        "native_event_timeout",
        "native_write_timeout",
        "native_listener_install_failed",
        "event_reliability_lost",
    }
)
_BRIDGE_INPUT_ERROR_CODES = frozenset(
    {
        "invalid_raw_event_argument",
        "raw_event_too_large",
        "raw_inflight_overflow",
        "live_mode_injection_disabled",
        "bridge_closed",
        "bridge_not_started",
        "device_closed",
        "device_revoked",
    }
)
_COUNTER_KEYS = (
    "submitted",
    "dispatched",
    "completed",
    "failed",
    "cancelled",
    "timed_out_queued",
    "skipped_cancelled",
    "skipped_expired",
    "rejected_queue_full",
    "rejected_closed",
    "rejected_stopped",
    "rejected_revoked",
    "rejected_not_started",
    "rejected_reentrant",
    "rejected_native_failed",
    "rejected_unknown_operation",
    "pending_rejected_close",
    "pending_rejected_stop",
    "pending_rejected_revoke",
    "pending_rejected_recovery",
    "native_failures_pending_cleared",
    "worker_crash_pending_cleared",
    "worker_exited_pending_cleared",
    "bridge_failures",
    "bridge_poll_events",
    "native_events_applied",
    "controls_processed",
    "events_processed",
    "normal_processed",
    "idle_waits",
    "recoveries",
    "resubscribes",
    "stops",
    "revokes",
    "closes",
    "queue_full_backpressure",
    "control_queue_rejected",
    "control_coalesced",
    "control_in_progress_rejected",
    "diagnostics_coalesced",
    "control_peak",
    "urgent_processed",
    "aux_processed",
    "task_timeouts",
    "task_cancellations",
    "diagnostics_requests",
    "worker_crash",
    "start_failures",
    "manual_advance_rejected",
    "auto_ticks_executed",
    "auto_catchup_ticks",
    "auto_resync_skipped_ticks",
    "auto_backpressure_skipped_ticks",
    "auto_tick_errors",
    "auto_baseline_resets",
    "auto_generation_resets",
    "auto_playback_resets",
    "auto_clock_faults",
    "auto_faults",
    "output_items_emitted",
    "output_items_consumed",
    "output_dropped_oldest",
    "output_dropped_incoming",
    "output_evicted_normal_for_critical",
    "output_stale_dropped",
    "output_critical_evicted",
    "output_faults",
    "output_receipts_preserved",
    "output_receipts_delivered",
    "output_critical_receipts_dropped",
    "output_receipts_deduplicated",
    "auto_safety_end_actions",
    "auto_safety_end_cancelled",
    "pcm_frames_rendered",
    "pcm_chunks_emitted",
    "pcm_frames_emitted",
    "pcm_source_frames_rendered",
    "pcm_silence_frames_rendered",
    "pcm_chunks_consumed",
    "pcm_frames_consumed",
    "pcm_source_frames_consumed",
    "pcm_silence_frames_consumed",
    "pcm_chunks_dropped",
    "pcm_frames_dropped",
    "pcm_source_frames_dropped",
    "pcm_silence_frames_dropped",
    "pcm_chunks_dropped_overflow",
    "pcm_chunks_dropped_expired",
    "pcm_chunks_dropped_stale",
    "pcm_chunks_dropped_capture",
    "pcm_clear_events",
    "pcm_cleared_chunks",
    "pcm_cleared_frames",
    "pcm_discontinuities",
    "pcm_observer_errors",
    "pcm_clock_read_errors",
    "pcm_consumer_acquires",
    "pcm_consumer_releases",
)
_OWNERSHIP_LOCK = threading.Lock()
_OWNER_ATTR = "_v15_voice_runtime_owner_ref"


def _freeze_native_raw(
    value: object, *, depth: int = 0
) -> object:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if depth > 8:
        raise VoiceRuntimeError(
            "invalid_native_event_argument", "raw_nesting_too_deep"
        )
    if isinstance(value, Mapping):
        frozen: Dict[str, object] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise VoiceRuntimeError(
                    "invalid_native_event_argument",
                    "raw_key_must_be_string",
                )
            frozen[key] = _freeze_native_raw(item, depth=depth + 1)
        return frozen
    if isinstance(value, (list, tuple)):
        return [
            _freeze_native_raw(item, depth=depth + 1) for item in value
        ]
    raise VoiceRuntimeError(
        "invalid_native_event_argument", "raw_value_not_immutable_json"
    )


class VoiceRuntimeError(RuntimeError):
    """Stable V15 runtime-boundary error with safe code/detail metadata."""

    def __init__(
        self,
        code: str,
        detail: Optional[str] = None,
        *,
        operation: Optional[str] = None,
        task_id: Optional[int] = None,
        dispatched: bool = False,
    ) -> None:
        self.code = code
        self.detail = detail
        self.operation = operation
        self.task_id = task_id
        self.dispatched = bool(dispatched)
        text = "V15 voice runtime error: %s" % code
        if detail:
            text += " (%s)" % detail
        super().__init__(text)


def _safe_error_code(exc: BaseException) -> str:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code[:64]
    name = type(exc).__name__
    if name and len(name) <= 64:
        return name
    return "runtime_error"


def _sanitize_transition(transition: object) -> object:
    if not isinstance(transition, Mapping):
        return None
    result: Dict[str, object] = {}
    for key in (
        "schema",
        "operation",
        "state",
        "generation",
        "device_id",
        "route_id",
        "duplicate",
        "failure_code",
        "cleanup_ok",
        "cleanup_failed",
    ):
        if key in transition:
            value = transition.get(key)
            if isinstance(value, (str, int, bool)) or value is None:
                result[key] = value
    token = transition.get("token")
    if isinstance(token, DeviceToken):
        result["token"] = token.to_dict()
    else:
        result["token"] = None
    receipt = transition.get("terminal_receipt")
    result["terminal_receipt"] = (
        copy.deepcopy(dict(receipt)) if isinstance(receipt, Mapping) else None
    )
    cleanup = transition.get("cleanup")
    if isinstance(cleanup, Mapping):
        safe_cleanup: Dict[str, object] = {}
        for key, value in cleanup.items():
            if key in (
                "cleanup_ok",
                "close_errors",
                "session_closed",
                "transport_stop_errors",
                "native_helper_exit_code",
                "native_helper_forced_kill",
                "native_helper_cleanup_ok",
            ) and isinstance(value, (str, int, bool, float)):
                safe_cleanup[key] = value
        result["cleanup"] = safe_cleanup
    return result


def _pcm_frame_repr_fields(frame: "RuntimePcmFrame") -> str:
    return (
        "seq=%d generation=%d token_generation=%r playback_id=%r "
        "turn_id=%r frames=%d source_frames=%d silence_fill_frames=%d "
        "sample_time=%d..%d device_clock_ms=%d render_clock_ms=%d "
        "lip_value=%.6f tick_lip_value=%.6f terminal=%s discontinuity=%s "
        "age_s=%.6f output_seq=%r terminal_output_seq=%r"
        % (
            frame.seq,
            frame.generation,
            frame.token_generation,
            frame.playback_id,
            frame.turn_id,
            frame.frames,
            frame.source_frames,
            frame.silence_fill_frames,
            frame.sample_time_before,
            frame.sample_time_after,
            frame.device_clock_ms,
            frame.render_clock_ms,
            frame.lip_value,
            frame.tick_lip_value,
            frame.terminal,
            frame.discontinuity,
            frame.age_s,
            frame.output_seq,
            frame.terminal_output_seq,
        )
    )


@dataclass(frozen=True, repr=False)
class RuntimePcmFrame:
    """One actual offline-rendered 24 kHz mono PCM16LE 10 ms frame.

    PCM bytes are only exposed through the explicit single-consumer handle;
    repr/str/metadata() never include raw PCM. The frame is not hardware
    playback and is produced directly from V10's validated actual rendered
    reference block (including consumed source + synchronized silence fill).
    """

    schema: str
    seq: int
    generation: int
    token_generation: Optional[int]
    playback_id: Optional[int]
    turn_id: Optional[str]
    device_clock_ms: int
    render_clock_ms: int
    monotonic_time_s: float
    scheduled_deadline_monotonic_s: Optional[float]
    latency_s: float
    delivery_monotonic_time_s: float
    age_s: float
    frames: int
    sample_rate: int
    channels: int
    sample_width_bytes: int
    encoding: str
    pcm: bytes
    source_frames: int
    silence_fill_frames: int
    sample_time_before: int
    sample_time_after: int
    paused: bool
    lip_value: float
    tick_lip_value: float
    render_backend: str
    offline_rendered: bool
    hardware_playback: bool
    simulated: bool
    output_seq: Optional[int]
    terminal_output_seq: Optional[int]
    terminal: bool
    discontinuity: bool
    dropped_before_chunks: int
    dropped_before_frames: int

    def __repr__(self) -> str:
        return "RuntimePcmFrame(%s)" % _pcm_frame_repr_fields(self)

    def __str__(self) -> str:
        return self.__repr__()

    def metadata(self) -> Dict[str, object]:
        """Return sanitized metadata only (never raw PCM bytes)."""

        return {
            "schema": self.schema,
            "seq": self.seq,
            "generation": self.generation,
            "token_generation": self.token_generation,
            "playback_id": self.playback_id,
            "turn_id": self.turn_id,
            "device_clock_ms": self.device_clock_ms,
            "render_clock_ms": self.render_clock_ms,
            "monotonic_time_s": self.monotonic_time_s,
            "scheduled_deadline_monotonic_s": (
                self.scheduled_deadline_monotonic_s
            ),
            "latency_s": self.latency_s,
            "delivery_monotonic_time_s": self.delivery_monotonic_time_s,
            "age_s": self.age_s,
            "frames": self.frames,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "sample_width_bytes": self.sample_width_bytes,
            "encoding": self.encoding,
            "source_frames": self.source_frames,
            "silence_fill_frames": self.silence_fill_frames,
            "sample_time_before": self.sample_time_before,
            "sample_time_after": self.sample_time_after,
            "paused": self.paused,
            "lip_value": self.lip_value,
            "tick_lip_value": self.tick_lip_value,
            "render_backend": self.render_backend,
            "offline_rendered": self.offline_rendered,
            "hardware_playback": self.hardware_playback,
            "simulated": self.simulated,
            "output_seq": self.output_seq,
            "terminal_output_seq": self.terminal_output_seq,
            "terminal": self.terminal,
            "discontinuity": self.discontinuity,
            "dropped_before_chunks": self.dropped_before_chunks,
            "dropped_before_frames": self.dropped_before_frames,
        }

    def to_dict(self, *, include_pcm: bool = False) -> Dict[str, object]:
        result = self.metadata()
        if include_pcm:
            result["pcm"] = self.pcm
        return result


class RuntimePcmConsumer:
    """Single-owner consumer handle for the V17 bounded PCM stream.

    Only the exact object returned by ``runtime.acquire_pcm_consumer()`` is
    honored; runtime ownership is compared by original object identity
    (never by a forgeable/copyable token). Constructed/copied/stale handles
    are rejected for poll and cannot release the real owner.
    """

    def __init__(
        self,
        runtime: Optional["DeviceVoiceRuntime"],
        token: Optional[object] = None,
    ) -> None:
        self._runtime = runtime
        self._token = token
        self._poll_lock = threading.Lock()

    @property
    def active(self) -> bool:
        runtime = self._runtime
        if runtime is None:
            return False
        with runtime._cond:
            return runtime._pcm_consumer is self

    def poll(
        self,
        *,
        timeout_ms: Optional[int] = None,
        max_items: int = 1,
    ) -> List[RuntimePcmFrame]:
        if not self._poll_lock.acquire(blocking=False):
            raise VoiceRuntimeError(
                "runtime_pcm_consumer_busy",
                "concurrent_poll_not_allowed",
                operation="poll_pcm",
            )
        try:
            runtime = self._runtime
            if runtime is None:
                raise VoiceRuntimeError(
                    "runtime_pcm_consumer_released",
                    "pcm_consumer_not_active",
                    operation="poll_pcm",
                )
            return runtime._v17_poll_pcm_consumer(
                self,
                timeout_ms=timeout_ms,
                max_items=max_items,
            )
        finally:
            self._poll_lock.release()

    def release(self) -> None:
        runtime = self._runtime
        if runtime is not None:
            runtime._v17_release_pcm_consumer(self)

    def close(self) -> None:
        self.release()

    def __enter__(self) -> "RuntimePcmConsumer":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.release()

    def __repr__(self) -> str:
        return "RuntimePcmConsumer(active=%r)" % (self.active,)


class RuntimeTask:
    """Bounded task handle returned by async runtime submissions."""

    schema = RUNTIME_TASK_SCHEMA

    def __init__(
        self,
        runtime: "DeviceVoiceRuntime",
        task_id: int,
        operation: str,
        args: Tuple[object, ...],
        kwargs: Dict[str, object],
        *,
        timeout_ms: Optional[int],
        priority_class: str,
        cancelable: bool,
    ) -> None:
        self._runtime = runtime
        self.task_id = task_id
        self.operation = operation
        self.priority_class = priority_class
        self._args = args
        self._kwargs = kwargs
        self._cancelable = cancelable
        now = time.monotonic()
        self._enqueued_at = now
        self._deadline = (
            now + timeout_ms / 1000.0
            if timeout_ms is not None
            else None
        )
        self._started_at: Optional[float] = None
        self._finished_at: Optional[float] = None
        self._status = "queued"
        self._result: object = None
        self._error: Optional[BaseException] = None
        self._done_event = threading.Event()
        self._dispatched = False
        self._had_active_handle_before = False

    @property
    def status(self) -> str:
        with self._runtime._cond:
            return self._status

    @property
    def error_code(self) -> Optional[str]:
        with self._runtime._cond:
            if self._error is None:
                return None
            return _safe_error_code(self._error)

    @property
    def dispatched(self) -> bool:
        with self._runtime._cond:
            return self._dispatched

    @property
    def timeout_ms(self) -> Optional[int]:
        return self._runtime._task_timeout_ms(self)

    def done(self) -> bool:
        return self._done_event.is_set()

    def cancel(self) -> bool:
        return self._runtime._cancel_task(self)

    def result(self, *, timeout_ms: Optional[int] = None) -> object:
        return self._runtime._wait_task(self, timeout_ms)

    def to_dict(self) -> Dict[str, object]:
        with self._runtime._cond:
            return {
                "schema": self.schema,
                "task_id": self.task_id,
                "operation": self.operation,
                "priority_class": self.priority_class,
                "status": self._status,
                "dispatched": self._dispatched,
                "error_code": (
                    _safe_error_code(self._error)
                    if self._error is not None
                    else None
                ),
                "done": self._done_event.is_set(),
            }


class DeviceVoiceRuntime:
    """Single-owner bounded worker loop around V13 + V14 (default disabled)."""

    def __init__(
        self,
        device: DeviceVoiceSession,
        *,
        bridge: Optional[NativeDeviceEventBridge] = None,
        helper_path: Optional[object] = None,
        native_mode: str = NATIVE_MODE_OFFLINE,
        max_pending_commands: int = DEFAULT_MAX_PENDING_COMMANDS,
        max_control_pending: int = DEFAULT_MAX_CONTROL_PENDING,
        idle_poll_ms: int = DEFAULT_IDLE_POLL_MS,
        event_timeout_ms: int = DEFAULT_EVENT_TIMEOUT_MS,
        event_burst_limit: int = DEFAULT_EVENT_BURST_LIMIT,
        max_recent_tasks: int = DEFAULT_MAX_RECENT_TASKS,
        max_recent_errors: int = DEFAULT_MAX_RECENT_ERRORS,
        auto_advance: bool = False,
        auto_tick_ms: int = DEFAULT_AUTO_TICK_MS,
        auto_max_catchup_ticks: int = DEFAULT_AUTO_MAX_CATCHUP_TICKS,
        auto_long_pause_ms: int = DEFAULT_AUTO_LONG_PAUSE_MS,
        max_output_pending: int = DEFAULT_MAX_OUTPUT_PENDING,
        monotonic_fn: Optional[Callable[[], float]] = None,
        auto_pcm_output: bool = False,
        max_pcm_pending: int = DEFAULT_MAX_PCM_PENDING,
        max_pcm_latency_ms: Optional[int] = None,
    ) -> None:
        if not isinstance(device, DeviceVoiceSession):
            raise TypeError("device must be a DeviceVoiceSession")
        if bridge is not None and not isinstance(bridge, NativeDeviceEventBridge):
            raise TypeError(
                "bridge must be a NativeDeviceEventBridge or None"
            )
        if bridge is not None and helper_path is not None:
            raise ValueError(
                "helper_path cannot be combined with an explicit bridge"
            )
        if bridge is None and native_mode != NATIVE_MODE_OFFLINE:
            raise ValueError(
                "V15 runtime supports controlled offline_synthetic native events only"
            )
        if bridge is not None and bridge.native_mode != NATIVE_MODE_OFFLINE:
            raise ValueError(
                "V15 runtime supports controlled offline_synthetic native events only"
            )
        if bridge is not None:
            bridge_device = getattr(bridge, "_device", None)
            if bridge_device is not device:
                raise ValueError(
                    "explicit bridge must be bound to the same device object"
                )
        if not isinstance(auto_advance, bool):
            raise TypeError("auto_advance must be a bool")
        for name, value, upper in (
            ("max_pending_commands", max_pending_commands, 4096),
            ("max_control_pending", max_control_pending, 64),
            ("idle_poll_ms", idle_poll_ms, 1000),
            ("event_timeout_ms", event_timeout_ms, 60_000),
            ("event_burst_limit", event_burst_limit, 256),
            ("max_recent_tasks", max_recent_tasks, 256),
            ("max_recent_errors", max_recent_errors, 128),
        ):
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value <= 0
                or value > upper
            ):
                raise ValueError(
                    "%s must be an integer in [1, %d]" % (name, upper)
                )
        for name, value, upper in (
            ("auto_tick_ms", auto_tick_ms, 1000),
            ("auto_long_pause_ms", auto_long_pause_ms, 600_000),
            ("max_output_pending", max_output_pending, 4096),
        ):
            if (
                not isinstance(value, int)
                or isinstance(value, bool)
                or value <= 0
                or value > upper
            ):
                raise ValueError(
                    "%s must be an integer in [1, %d]" % (name, upper)
                )
        if (
            not isinstance(auto_max_catchup_ticks, int)
            or isinstance(auto_max_catchup_ticks, bool)
            or auto_max_catchup_ticks < 0
            or auto_max_catchup_ticks > 64
        ):
            raise ValueError(
                "auto_max_catchup_ticks must be an integer in [0, 64]"
            )
        if not isinstance(auto_pcm_output, bool):
            raise TypeError("auto_pcm_output must be a bool")
        if auto_pcm_output and not auto_advance:
            raise ValueError(
                "auto_pcm_output requires auto_advance=True"
            )
        if (
            not isinstance(max_pcm_pending, int)
            or isinstance(max_pcm_pending, bool)
            or max_pcm_pending <= 0
            or max_pcm_pending > 1024
        ):
            raise ValueError(
                "max_pcm_pending must be an integer in [1, 1024]"
            )
        if max_pcm_latency_ms is not None and (
            not isinstance(max_pcm_latency_ms, int)
            or isinstance(max_pcm_latency_ms, bool)
            or max_pcm_latency_ms <= 0
            or max_pcm_latency_ms > 600_000
        ):
            raise ValueError(
                "max_pcm_latency_ms must be None or an integer in [1, 600000]"
            )
        if monotonic_fn is not None and not callable(monotonic_fn):
            raise TypeError("monotonic_fn must be callable or None")
        self._device = device
        if bridge is None:
            bridge = NativeDeviceEventBridge(
                device,
                helper_path=helper_path,  # type: ignore[arg-type]
                native_mode=native_mode,
            )
        self._bridge = bridge
        self._max_pending_commands = max_pending_commands
        self._max_control_pending = max_control_pending
        self._idle_poll_s = idle_poll_ms / 1000.0
        self._idle_poll_ms = idle_poll_ms
        self._event_timeout_ms = event_timeout_ms
        self._event_burst_limit = event_burst_limit
        self._max_recent_tasks = max_recent_tasks
        self._max_recent_errors = max_recent_errors
        self._auto_enabled = auto_advance
        self._auto_tick_ms = auto_tick_ms
        self._auto_tick_interval_s = auto_tick_ms / 1000.0
        self._auto_max_catchup_ticks = auto_max_catchup_ticks
        self._auto_long_pause_s = auto_long_pause_ms / 1000.0
        self._output_capacity = max_output_pending
        self._monotonic_fn = monotonic_fn or time.monotonic
        self._monotonic_injected = monotonic_fn is not None
        self._cond = threading.Condition()
        self._state = "created"
        self._enabled = False
        self._owns_resources = False
        self._boot_cancel_requested = False
        self._boot_cancel_reason: Optional[str] = None
        self._boot_terminal_op: Optional[str] = None
        self._boot_terminal_reason: Optional[str] = None
        self._boot_terminal_results: Dict[str, Dict[str, object]] = {}
        self._start_cleanup_summary: Dict[str, object] = {}
        self._boot_device_was_active = False
        self._boot_bridge_was_active = False
        self._worker_thread: Optional[threading.Thread] = None
        self._worker_exited = False
        self._worker_exiting = False
        self._worker_done = threading.Event()
        self._init_done = threading.Event()
        self._init_error: Optional[BaseException] = None
        self._exit_flag = False
        self._terminal_task_executed = False
        self._close_requested = False
        self._close_task: Optional[RuntimeTask] = None
        self._close_result: Optional[Dict[str, object]] = None
        self._stop_task: Optional[RuntimeTask] = None
        self._stop_result: Optional[Dict[str, object]] = None
        self._revoke_task: Optional[RuntimeTask] = None
        self._revoke_result: Optional[Dict[str, object]] = None
        self._start_result: Optional[Dict[str, object]] = None

        self._urgent_queue: List[RuntimeTask] = []
        self._aux_queue: Deque[RuntimeTask] = deque()
        self._event_queue: Deque[RuntimeTask] = deque()
        self._normal_queue: Deque[RuntimeTask] = deque()
        self._in_flight_task: Optional[RuntimeTask] = None
        self._event_streak = 0
        self._yield_last = ""
        self._control_peak = 0
        self._next_task_id = 1
        self._counters: Dict[str, int] = {key: 0 for key in _COUNTER_KEYS}
        self._recent_tasks: Deque[Dict[str, object]] = deque(
            maxlen=max_recent_tasks
        )
        self._recent_errors: Deque[str] = deque(maxlen=max_recent_errors)
        self._queue_peak = 0
        self._cached_diagnostics: Optional[Dict[str, object]] = None
        self._output_queue: Deque[Dict[str, object]] = deque()
        self._output_peak = 0
        self._output_seq = 0
        self._output_receipt_ledger: "OrderedDict[Tuple[int, int], str]" = (
            OrderedDict()
        )
        self._output_receipt_ledger_capacity = min(
            16384, max(256, max_output_pending * 4)
        )
        self._auto_next_deadline_s: Optional[float] = None
        self._auto_baseline_s: Optional[float] = None
        self._auto_last_clock_s: Optional[float] = None
        self._auto_last_tick_s: Optional[float] = None
        self._auto_last_generation: Optional[int] = None
        self._auto_last_token_id: Optional[int] = None
        self._auto_last_device_state: Optional[str] = None
        self._auto_last_runtime_state: Optional[str] = None
        self._auto_last_handle_key: Optional[Tuple[object, ...]] = None
        self._auto_fault_code: Optional[str] = None
        self._auto_fault_detail: Optional[str] = None
        self._auto_last_fault: Optional[Dict[str, object]] = None
        self._auto_last_baseline_reason: Optional[str] = None
        self._auto_output_backpressure = False
        self._auto_last_lateness_s = 0.0
        self._auto_max_lateness_s = 0.0
        self._auto_prev_generation: Optional[int] = None
        self._auto_prev_rendered_24k = 0
        self._auto_prev_rendered_ticks = 0
        self._auto_prev_mapped_samples = 0
        self._auto_prev_source_frames = 0
        self._auto_prev_consumed_frames = 0
        self._auto_prev_initialized = False
        self._auto_last_device_clock_ms = 0
        self._auto_safe_end_pending = False
        self._auto_safe_end_reason: Optional[str] = None
        self._auto_pcm_enabled = auto_pcm_output
        self._pcm_capacity = max_pcm_pending
        if max_pcm_latency_ms is None:
            self._pcm_latency_limit_ms = (
                max_pcm_pending * PCM_FRAME_MS
            )
        else:
            self._pcm_latency_limit_ms = max_pcm_latency_ms
        self._pcm_latency_limit_s = (
            self._pcm_latency_limit_ms / 1000.0
        )
        self._pcm_queue: Deque[RuntimePcmFrame] = deque()
        self._pcm_peak_chunks = 0
        self._pcm_seq = 0
        self._pcm_consumer: Optional[RuntimePcmConsumer] = None
        self._pcm_next_consumer_token = 1
        self._pcm_last_delivered_seq: Optional[int] = None
        self._pcm_unreported_dropped_chunks = 0
        self._pcm_unreported_dropped_frames = 0
        self._pcm_max_queue_age_s = 0.0
        self._pcm_max_delivered_age_s = 0.0
        self._pcm_max_dropped_age_s = 0.0
        self._pcm_observer_installed = False
        self._pcm_observer_claim: Optional[object] = None
        self._pcm_tick_capture: Optional[List[Dict[str, object]]] = None
        self._terminal_pending_rejected = {
            "close": 0,
            "stop": 0,
            "revoke": 0,
        }
        self._started_at: Optional[float] = None
        self._stopped_at: Optional[float] = None
        self._worker_started_wall: Optional[float] = None
        self._bridge_adopted = False
        self._device_adopted = False

        self._current_token: Optional[DeviceToken] = None
        self._current_handle: Optional[DevicePlaybackHandle] = None
        self._device_state = device.state
        self._generation = device.generation
        self._route_id = device.route_id
        self._device_failure_code = device.failure_code
        self._current_mouth = 0.0
        self._buffered_samples = 0
        self._voice_enabled = device.voice_enabled
        self._device_revoked = device.revoked
        self._device_closed = device.closed
        self._active_handle = False
        self._native_failure_code: Optional[str] = None
        self._bridge_failed = False

    # ------------------------------------------------------------------ properties
    @property
    def enabled(self) -> bool:
        with self._cond:
            return self._enabled and self._state == "running"

    @property
    def running(self) -> bool:
        with self._cond:
            return self._state == "running"

    @property
    def stopped(self) -> bool:
        with self._cond:
            return self._state == "stopped"

    @property
    def closed(self) -> bool:
        with self._cond:
            return self._state == "closed"

    @property
    def revoked(self) -> bool:
        with self._cond:
            return self._state in ("revoking", "revoked")

    @property
    def state(self) -> str:
        with self._cond:
            return self._state

    @property
    def device_state(self) -> str:
        with self._cond:
            return self._device_state

    @property
    def generation(self) -> int:
        with self._cond:
            return self._generation

    @property
    def route_id(self) -> str:
        with self._cond:
            return self._route_id

    @property
    def failure_code(self) -> Optional[str]:
        with self._cond:
            return self._device_failure_code

    @property
    def native_failure_code(self) -> Optional[str]:
        with self._cond:
            return self._native_failure_code

    @property
    def bridge_failed(self) -> bool:
        with self._cond:
            return self._bridge_failed

    @property
    def current_token(self) -> Optional[DeviceToken]:
        with self._cond:
            return self._current_token

    @property
    def current_handle(self) -> Optional[DevicePlaybackHandle]:
        with self._cond:
            return self._current_handle

    @property
    def current_mouth(self) -> float:
        with self._cond:
            return self._current_mouth

    @property
    def buffered_samples(self) -> int:
        with self._cond:
            return self._buffered_samples

    @property
    def worker_thread_name(self) -> str:
        return WORKER_THREAD_NAME

    @property
    def worker_thread_alive(self) -> bool:
        with self._cond:
            thread = self._worker_thread
        return bool(thread is not None and thread.is_alive())

    @property
    def worker_exited(self) -> bool:
        with self._cond:
            return self._worker_exited

    @property
    def bridge(self) -> NativeDeviceEventBridge:
        # Descriptive access for diagnostics/ownership checks; hosts must not
        # call bridge operations directly while the runtime owns it.
        return self._bridge

    @property
    def device(self) -> DeviceVoiceSession:
        return self._device

    def _task_timeout_ms(self, task: RuntimeTask) -> Optional[int]:
        if task._deadline is None:
            return None
        remaining = task._deadline - task._enqueued_at
        return int(round(remaining * 1000.0))

    # ------------------------------------------------------------------ validation / helpers
    @staticmethod
    def _validate_timeout(timeout_ms: Optional[int]) -> Optional[int]:
        if timeout_ms is None:
            return None
        if (
            not isinstance(timeout_ms, int)
            or isinstance(timeout_ms, bool)
            or timeout_ms < 0
            or timeout_ms > 86_400_000
        ):
            raise ValueError(
                "timeout_ms must be a non-negative integer <= 86400000 or None"
            )
        return timeout_ms

    def _check_reentrant_locked(self) -> None:
        if threading.current_thread() is self._worker_thread:
            self._counters["rejected_reentrant"] += 1
            raise VoiceRuntimeError(
                "runtime_reentrant", "call_from_worker_callback"
            )

    def _lifecycle_rejection_locked(self, operation: str) -> VoiceRuntimeError:
        if self._state == "created":
            self._counters["rejected_not_started"] += 1
            return VoiceRuntimeError(
                "runtime_not_started", "start_required", operation=operation
            )
        if self._state in ("closed", "closing"):
            self._counters["rejected_closed"] += 1
            return VoiceRuntimeError(
                "runtime_closed", "runtime_closed", operation=operation
            )
        if self._state in ("stopped",):
            self._counters["rejected_stopped"] += 1
            return VoiceRuntimeError(
                "runtime_stopped", "runtime_stopped", operation=operation
            )
        if self._state in ("revoked", "revoking"):
            self._counters["rejected_revoked"] += 1
            return VoiceRuntimeError(
                "runtime_revoked", "runtime_revoked", operation=operation
            )
        if self._state in ("starting", "failed"):
            self._counters["rejected_not_started"] += 1
            return VoiceRuntimeError(
                "runtime_not_ready", self._state, operation=operation
            )
        return VoiceRuntimeError(
            "runtime_not_ready", self._state, operation=operation
        )

    def _update_shared_locked(self) -> None:
        dev = self._device
        token = dev.token
        handle = dev.active_playback_handle
        self._current_token = token
        self._current_handle = handle
        self._device_state = dev.state
        self._generation = dev.generation
        self._route_id = dev.route_id
        self._device_failure_code = dev.failure_code
        self._current_mouth = round(float(dev.current_mouth), 6)
        self._buffered_samples = int(dev.buffered_samples)
        self._voice_enabled = bool(dev.voice_enabled)
        self._device_revoked = bool(dev.revoked)
        self._device_closed = bool(dev.closed)
        self._active_handle = handle is not None
        if self._auto_enabled:
            self._v16_sync_state_locked()

    def _record_error_locked(self, code: str) -> None:
        safe = code[:64] if isinstance(code, str) and code else "runtime_error"
        if safe and safe not in self._recent_errors:
            self._recent_errors.append(safe)

    def _record_task_summary_locked(
        self, task: RuntimeTask, *, status_override: Optional[str] = None
    ) -> None:
        status = status_override or task._status
        started = task._started_at if task._started_at is not None else task._enqueued_at
        finished = task._finished_at if task._finished_at is not None else time.monotonic()
        summary: Dict[str, object] = {
            "task_id": task.task_id,
            "operation": task.operation,
            "priority_class": task.priority_class,
            "status": status,
            "dispatched": task._dispatched,
            "generation": self._generation,
            "duration_ms": round(max(0.0, finished - started) * 1000.0, 3),
            "error_code": (
                _safe_error_code(task._error)
                if task._error is not None
                else None
            ),
        }
        self._recent_tasks.append(summary)

    def _token_dict(
        self, token: Optional[DeviceToken]
    ) -> Optional[Dict[str, object]]:
        if isinstance(token, DeviceToken):
            return token.to_dict()
        return None

    def _claim_ownership(self) -> None:
        owner_ref = weakref.ref(self)
        with _OWNERSHIP_LOCK:
            for resource in (self._device, self._bridge):
                current_ref = getattr(resource, _OWNER_ATTR, None)
                if current_ref is not None:
                    current = current_ref()
                    if current is not None and current is not self:
                        raise VoiceRuntimeError(
                            "runtime_ownership_conflict",
                            "resource_already_owned_by_another_runtime",
                        )
            for resource in (self._device, self._bridge):
                setattr(resource, _OWNER_ATTR, owner_ref)
            self._owns_resources = True

    def _release_ownership(self) -> None:
        with _OWNERSHIP_LOCK:
            for resource in (self._device, self._bridge):
                current_ref = getattr(resource, _OWNER_ATTR, None)
                if current_ref is not None and current_ref() is self:
                    try:
                        delattr(resource, _OWNER_ATTR)
                    except AttributeError:
                        pass
            self._owns_resources = False

    # ------------------------------------------------------------------ V16 auto advance / output helpers
    def _v16_clock_read(self) -> Tuple[Optional[float], Optional[str]]:
        try:
            raw = self._monotonic_fn()
        except BaseException:
            return None, "auto_clock_invalid"
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            return None, "auto_clock_invalid"
        value = float(raw)
        if not math.isfinite(value):
            return None, "auto_clock_invalid"
        return value, None

    def _v16_playback_key_locked(self) -> Optional[Tuple[object, ...]]:
        handle = self._current_handle
        if handle is None:
            return None
        return (
            id(handle),
            handle.playback_id,
            handle.turn_id,
            handle.generation,
        )

    def _v16_auto_state_locked(self) -> str:
        if not self._auto_enabled:
            return "disabled"
        if self._state in ("closing", "closed"):
            return "closed"
        if self._state in ("stopped", "revoked", "failed"):
            return self._state
        if self._auto_fault_code is not None:
            return "suspended"
        if self._state != "running":
            return "inactive"
        if self._device_state != "running" or self._current_token is None:
            return "paused_device"
        if self._bridge_failed:
            return "paused_bridge_failure"
        if self._auto_output_backpressure:
            return "paused_output_backpressure"
        return "running"

    def _v16_request_safe_end_locked(self, reason: str) -> None:
        if not self._auto_enabled:
            return
        if (
            self._state != "running"
            or self._device_state != "running"
            or self._bridge_failed
            or self._current_token is None
            or self._current_handle is None
        ):
            return
        if not self._auto_safe_end_pending:
            self._auto_safe_end_pending = True
            self._auto_safe_end_reason = reason[:64]
        elif reason.startswith("auto_fault_"):
            self._auto_safe_end_reason = reason[:64]
        self._cond.notify_all()

    def _v16_set_auto_fault_locked(self, code: str, detail: str) -> None:
        if not self._auto_enabled:
            return
        self._counters["auto_faults"] += 1
        if code.startswith("auto_clock"):
            self._counters["auto_clock_faults"] += 1
        if code == "output_critical_overflow":
            self._counters["output_faults"] += 1
        self._record_error_locked(code)
        first_fault = self._auto_fault_code is None
        if first_fault:
            now = self._auto_last_clock_s
            self._auto_fault_code = code[:64]
            self._auto_fault_detail = detail[:128]
            self._auto_last_fault = {
                "code": code[:64],
                "detail": detail[:128],
                "monotonic_time_s": round(now, 6) if now is not None else None,
            }
        # Fail closed immediately: purge old normal audio/lip output, keep
        # critical receipts, and schedule V13-gated cancellation of any active
        # playback outside the lock (never call external transports here).
        self._auto_output_backpressure = False
        self._v16_invalidate_output_locked(
            "auto_fault_" + code[:48], purge_critical=False
        )
        self._v17_clear_pcm_locked("auto_fault_" + code[:48])
        self._v16_request_safe_end_locked("auto_fault_" + code)
        self._cond.notify_all()

    def _v16_take_auto_safety_action_locked(
        self,
    ) -> Optional[Tuple[DeviceToken, DevicePlaybackHandle, str]]:
        if not self._auto_enabled or not self._auto_safe_end_pending:
            return None
        if self._urgent_queue:
            return None
        reason = self._auto_safe_end_reason or "auto_safe_end"
        if (
            self._state != "running"
            or self._device_state != "running"
            or self._bridge_failed
            or self._current_token is None
            or self._current_handle is None
        ):
            self._auto_safe_end_pending = False
            self._auto_safe_end_reason = None
            return None
        token = self._current_token
        handle = self._current_handle
        self._auto_safe_end_pending = False
        self._auto_safe_end_reason = None
        return (token, handle, reason)

    def _v16_execute_auto_safety_action_worker(
        self,
        action: Tuple[DeviceToken, DevicePlaybackHandle, str],
    ) -> None:
        token, handle, reason = action
        error: Optional[BaseException] = None
        cancelled = False
        try:
            cancelled = bool(
                self._device.cancel_playback(
                    token,
                    reason=reason[:64],
                    handle=handle,
                )
            )
        except Exception as exc:
            error = exc
        diag = self._v16_device_diag_safe_locked()
        error_transition = (
            getattr(error, "transition", None)
            if error is not None
            else None
        )
        with self._cond:
            self._counters["auto_safety_end_actions"] += 1
            if cancelled:
                self._counters["auto_safety_end_cancelled"] += 1
            error_code = (
                _safe_error_code(error) if error is not None else None
            )
            if error_code is not None:
                self._record_error_locked(error_code)
            clock_ms = self._auto_last_device_clock_ms
            if isinstance(diag, Mapping):
                clock_raw = diag.get("clock")
                if isinstance(clock_raw, Mapping):
                    try:
                        clock_ms = int(
                            clock_raw.get("device_clock_ms", 0) or 0
                        )
                    except (TypeError, ValueError):
                        clock_ms = self._auto_last_device_clock_ms
            self._auto_last_device_clock_ms = clock_ms
            if isinstance(error_transition, Mapping):
                self._v16_enqueue_transition_locked(
                    error_transition,
                    operation="auto_safe_end",
                    outcome="device_error",
                    error_code=error_code,
                    now=self._auto_last_clock_s or 0.0,
                    device_clock_ms=clock_ms,
                )
            self._update_shared_locked()
            self._v16_invalidate_output_locked(
                reason, purge_critical=False
            )
            self._v17_clear_pcm_locked(reason)
            self._v16_collect_receipts_from_diag_locked(
                diag,
                now=self._auto_last_clock_s or 0.0,
                reason=reason,
                device_clock_ms=clock_ms,
                lip_value=0.0,
            )
            self._cond.notify_all()

    def _v16_process_auto_safety_actions_worker(self) -> None:
        while True:
            action: Optional[
                Tuple[DeviceToken, DevicePlaybackHandle, str]
            ] = None
            with self._cond:
                action = self._v16_take_auto_safety_action_locked()
            if action is None:
                return
            try:
                self._v16_execute_auto_safety_action_worker(action)
            except Exception as exc:
                with self._cond:
                    self._record_error_locked(_safe_error_code(exc))
                    self._cond.notify_all()

    # ------------------------------------------------------------------ V17 PCM output
    @staticmethod
    def _v17_receipt_ends_old_playback(receipt: Mapping[str, object]) -> bool:
        return str(receipt.get("state") or "") in (
            "interrupted",
            "cancelled",
            "failed",
        )

    def _v17_clear_pcm_for_receipt_locked(
        self, receipt: Mapping[str, object]
    ) -> bool:
        if not self._v17_receipt_ends_old_playback(receipt):
            return False
        state = str(receipt.get("state") or "interrupted")[:32]
        self._v17_clear_pcm_locked("receipt_" + state)
        return True

    def _v17_account_queued_drop_locked(
        self,
        frame: RuntimePcmFrame,
        reason: str,
        now: Optional[float],
    ) -> None:
        if reason not in ("overflow", "expired", "stale"):
            reason = "stale"
        chunks = 1
        frames = int(frame.frames)
        source = int(frame.source_frames)
        silence = int(frame.silence_fill_frames)
        self._counters["pcm_chunks_dropped"] += chunks
        self._counters["pcm_frames_dropped"] += frames
        self._counters["pcm_source_frames_dropped"] += source
        self._counters["pcm_silence_frames_dropped"] += silence
        self._counters["pcm_chunks_dropped_" + reason] += chunks
        self._pcm_unreported_dropped_chunks += chunks
        self._pcm_unreported_dropped_frames += frames
        if now is not None:
            age = max(0.0, float(now) - frame.monotonic_time_s)
            if age > self._pcm_max_dropped_age_s:
                self._pcm_max_dropped_age_s = age
            if age > self._pcm_max_queue_age_s:
                self._pcm_max_queue_age_s = age

    def _v17_account_captured_drop_locked(
        self,
        captured: Sequence[Mapping[str, object]],
        reason: str,
    ) -> None:
        if reason not in ("overflow", "expired", "stale", "capture"):
            reason = "capture"
        chunks = len(captured)
        if chunks == 0:
            return
        frames = sum(int(item.get("frames", 0) or 0) for item in captured)
        source = sum(
            int(item.get("source_frames", 0) or 0) for item in captured
        )
        silence = sum(
            int(item.get("silence_fill_frames", 0) or 0)
            for item in captured
        )
        self._counters["pcm_chunks_dropped"] += chunks
        self._counters["pcm_frames_dropped"] += frames
        self._counters["pcm_source_frames_dropped"] += source
        self._counters["pcm_silence_frames_dropped"] += silence
        self._counters["pcm_chunks_dropped_" + reason] += chunks
        self._pcm_unreported_dropped_chunks += chunks
        self._pcm_unreported_dropped_frames += frames

    def _v17_clear_pcm_locked(self, reason: str) -> int:
        if not self._auto_pcm_enabled:
            return 0
        self._counters["pcm_clear_events"] += 1
        count = len(self._pcm_queue)
        if count == 0:
            return 0
        # Use a reliable fresh clock reading for queue-age accounting when
        # clearing queued frames; never reuse a stale cached timestamp.
        read_now, clock_err = self._v16_clock_read()
        now = (
            read_now
            if read_now is not None and clock_err is None
            else None
        )
        removed_frames = 0
        while self._pcm_queue:
            frame = self._pcm_queue.popleft()
            removed_frames += frame.frames
            self._counters["pcm_cleared_chunks"] += 1
            self._counters["pcm_cleared_frames"] += frame.frames
            self._v17_account_queued_drop_locked(
                frame, "stale", now
            )
        self._cond.notify_all()
        return count

    def _v17_release_pcm_consumer_locked(self, reason: str) -> bool:
        if self._pcm_consumer is None:
            return False
        self._pcm_consumer = None
        self._counters["pcm_consumer_releases"] += 1
        self._cond.notify_all()
        return True

    def _v17_on_rendered_pcm(self, metadata: object) -> None:
        if not self._auto_pcm_enabled:
            return
        worker = getattr(self, "_worker_thread", None)
        if worker is not None and threading.current_thread() is not worker:
            with self._cond:
                self._counters["pcm_observer_errors"] += 1
            return
        try:
            if not isinstance(metadata, Mapping):
                raise TypeError("metadata_not_mapping")
            pcm = metadata.get("pcm")
            frames = metadata.get("frames")
            sample_rate = metadata.get("sample_rate")
            channels = metadata.get("channels")
            width = metadata.get("sample_width_bytes")
            encoding = metadata.get("encoding")
            source = metadata.get("source_frames")
            silence = metadata.get("silence_fill_frames")
            before = metadata.get("sample_time_before")
            after = metadata.get("sample_time_after")
            paused = metadata.get("paused")
            clock_ms = metadata.get("clock_ms")
            lip_value = metadata.get("lip_value")
            render_backend = metadata.get("render_backend")
            playback_id = metadata.get("playback_id")
            kind = metadata.get("kind")
            if (
                not isinstance(pcm, bytes)
                or len(pcm) != PCM_FRAME_BYTES
                or frames != PCM_FRAME_FRAMES
                or sample_rate != PCM_SAMPLE_RATE
                or channels != PCM_CHANNELS
                or width != PCM_SAMPLE_WIDTH_BYTES
                or encoding != "s16le"
                or not isinstance(source, int)
                or isinstance(source, bool)
                or source < 0
                or source > PCM_FRAME_FRAMES
                or not isinstance(silence, int)
                or isinstance(silence, bool)
                or silence != PCM_FRAME_FRAMES - source
                or not isinstance(before, int)
                or isinstance(before, bool)
                or before < 0
                or not isinstance(after, int)
                or isinstance(after, bool)
                or after != before + PCM_FRAME_FRAMES
                or not isinstance(paused, bool)
                or not isinstance(clock_ms, int)
                or isinstance(clock_ms, bool)
                or clock_ms < 0
                or not isinstance(lip_value, (int, float))
                or isinstance(lip_value, bool)
                or not math.isfinite(float(lip_value))
                or float(lip_value) < 0.0
                or float(lip_value) > 1.0
                or not isinstance(render_backend, str)
                or not render_backend
                or not (
                    playback_id is None
                    or (
                        isinstance(playback_id, int)
                        and not isinstance(playback_id, bool)
                        and playback_id > 0
                    )
                )
                or kind not in ("step", "drain")
            ):
                raise ValueError("rendered_pcm_metadata_invalid")
            record = {
                "pcm": pcm,
                "frames": frames,
                "source_frames": source,
                "silence_fill_frames": silence,
                "sample_time_before": before,
                "sample_time_after": after,
                "paused": paused,
                "clock_ms": clock_ms,
                "lip_value": round(float(lip_value), 6),
                "render_backend": render_backend[:64],
                "playback_id": playback_id,
                "kind": kind,
            }
        except Exception:
            with self._cond:
                self._counters["pcm_observer_errors"] += 1
            return
        with self._cond:
            capture = self._pcm_tick_capture
            if capture is None or not self._auto_pcm_enabled:
                self._counters["pcm_observer_errors"] += 1
                return
            max_frames = max(
                1, (self._auto_tick_ms + PCM_FRAME_MS - 1) // PCM_FRAME_MS + 2
            )
            if len(capture) >= max_frames:
                self._counters["pcm_observer_errors"] += 1
                return
            capture.append(record)
            self._counters["pcm_frames_rendered"] += frames
            self._counters["pcm_source_frames_rendered"] += source
            self._counters["pcm_silence_frames_rendered"] += silence

    def _v17_enqueue_captured_pcm_locked(
        self,
        captured: Sequence[Mapping[str, object]],
        *,
        generation: int,
        token_generation: int,
        playback_id: Optional[int],
        turn_id: Optional[str],
        device_clock_ms: int,
        monotonic_time_s: float,
        scheduled_deadline_monotonic_s: Optional[float],
        latency_s: float,
        tick_lip_value: float,
        output_seq: Optional[int],
        terminal_output_seq: Optional[int],
        terminal: bool,
        expected_frames: int,
    ) -> int:
        if not captured:
            return 0
        total_frames = sum(
            int(item.get("frames", 0) or 0) for item in captured
        )
        if expected_frames != total_frames:
            self._counters["pcm_observer_errors"] += 1
        enqueued = 0
        for meta in captured:
            self._pcm_seq += 1
            frame_playback_id = (
                playback_id
                if playback_id is not None
                else meta.get("playback_id")
            )
            frame = RuntimePcmFrame(
                schema=PCM_FRAME_SCHEMA,
                seq=self._pcm_seq,
                generation=generation,
                token_generation=token_generation,
                playback_id=frame_playback_id,
                turn_id=turn_id,
                device_clock_ms=device_clock_ms,
                render_clock_ms=int(meta.get("clock_ms", 0) or 0),
                monotonic_time_s=round(float(monotonic_time_s), 6),
                scheduled_deadline_monotonic_s=(
                    round(float(scheduled_deadline_monotonic_s), 6)
                    if scheduled_deadline_monotonic_s is not None
                    else None
                ),
                latency_s=round(max(0.0, float(latency_s)), 6),
                delivery_monotonic_time_s=0.0,
                age_s=0.0,
                frames=int(meta["frames"]),
                sample_rate=PCM_SAMPLE_RATE,
                channels=PCM_CHANNELS,
                sample_width_bytes=PCM_SAMPLE_WIDTH_BYTES,
                encoding=PCM_ENCODING,
                pcm=meta["pcm"],  # type: ignore[arg-type]
                source_frames=int(meta["source_frames"]),
                silence_fill_frames=int(meta["silence_fill_frames"]),
                sample_time_before=int(meta["sample_time_before"]),
                sample_time_after=int(meta["sample_time_after"]),
                paused=bool(meta["paused"]),
                lip_value=float(meta["lip_value"]),
                tick_lip_value=round(float(tick_lip_value), 6),
                render_backend=str(meta["render_backend"]),
                offline_rendered=True,
                hardware_playback=False,
                simulated=False,
                output_seq=output_seq,
                terminal_output_seq=terminal_output_seq,
                terminal=bool(terminal),
                discontinuity=False,
                dropped_before_chunks=0,
                dropped_before_frames=0,
            )
            while len(self._pcm_queue) >= self._pcm_capacity:
                dropped = self._pcm_queue.popleft()
                self._v17_account_queued_drop_locked(
                    dropped, "overflow", monotonic_time_s
                )
            self._pcm_queue.append(frame)
            self._counters["pcm_chunks_emitted"] += 1
            self._counters["pcm_frames_emitted"] += frame.frames
            if len(self._pcm_queue) > self._pcm_peak_chunks:
                self._pcm_peak_chunks = len(self._pcm_queue)
            enqueued += 1
        self._cond.notify_all()
        return enqueued

    def _v17_pcm_consumer_active(self, consumer: Optional[object]) -> bool:
        with self._cond:
            return consumer is not None and self._pcm_consumer is consumer

    def _v17_release_pcm_consumer(self, consumer: object) -> None:
        with self._cond:
            if self._pcm_consumer is consumer:
                self._pcm_consumer = None
                self._counters["pcm_consumer_releases"] += 1
                self._cond.notify_all()

    def _v17_poll_pcm_consumer(
        self,
        consumer: RuntimePcmConsumer,
        *,
        timeout_ms: Optional[int],
        max_items: int,
    ) -> List[RuntimePcmFrame]:
        timeout_ms = self._validate_timeout(timeout_ms)
        if (
            not isinstance(max_items, int)
            or isinstance(max_items, bool)
            or max_items <= 0
            or max_items > 256
        ):
            raise ValueError("max_items must be an integer in [1, 256]")
        deadline = (
            None
            if timeout_ms is None
            else time.monotonic() + timeout_ms / 1000.0
        )
        terminal_states = (
            "closing", "closed", "stopping", "stopped",
            "revoking", "revoked", "failed",
        )
        with self._cond:
            self._check_reentrant_locked()
            if not self._auto_pcm_enabled:
                raise VoiceRuntimeError(
                    "runtime_pcm_output_disabled",
                    "auto_pcm_output_not_enabled",
                    operation="poll_pcm",
                )
            while True:
                if self._pcm_consumer is not consumer:
                    raise VoiceRuntimeError(
                        "runtime_pcm_consumer_released",
                        "pcm_consumer_not_active",
                        operation="poll_pcm",
                    )
                if self._state in terminal_states:
                    self._v17_clear_pcm_locked("runtime_terminal")
                    return []
                now, clock_err = self._v16_clock_read()
                if now is None or clock_err is not None:
                    # Never use a stale cached timestamp to deliver PCM when
                    # the monotonic clock read fails/is invalid. Fail closed:
                    # drop all queued PCM as expired/unsafe and return [].
                    self._counters["pcm_clock_read_errors"] += 1
                    purged = 0
                    while self._pcm_queue:
                        unsafe = self._pcm_queue.popleft()
                        purged += 1
                        self._counters["pcm_cleared_chunks"] += 1
                        self._counters["pcm_cleared_frames"] += (
                            unsafe.frames
                        )
                        self._v17_account_queued_drop_locked(
                            unsafe, "expired", None
                        )
                    if purged:
                        self._counters["pcm_clear_events"] += 1
                    self._cond.notify_all()
                    return []
                if self._pcm_queue:
                    while self._pcm_queue:
                        oldest = self._pcm_queue[0]
                        age = max(
                            0.0, now - oldest.monotonic_time_s
                        )
                        if age > self._pcm_latency_limit_s + 1e-9:
                            expired = self._pcm_queue.popleft()
                            self._v17_account_queued_drop_locked(
                                expired, "expired", now
                            )
                        else:
                            break
                if self._pcm_queue:
                    delivered: List[RuntimePcmFrame] = []
                    pending_chunks = self._pcm_unreported_dropped_chunks
                    pending_frames = self._pcm_unreported_dropped_frames
                    self._pcm_unreported_dropped_chunks = 0
                    self._pcm_unreported_dropped_frames = 0
                    while self._pcm_queue and len(delivered) < max_items:
                        frame = self._pcm_queue.popleft()
                        delivery_time = now
                        age = max(
                            0.0, delivery_time - frame.monotonic_time_s
                        )
                        if age > self._pcm_max_delivered_age_s:
                            self._pcm_max_delivered_age_s = age
                        if age > self._pcm_max_queue_age_s:
                            self._pcm_max_queue_age_s = age
                        seq_gap = (
                            self._pcm_last_delivered_seq is not None
                            and frame.seq
                            != self._pcm_last_delivered_seq + 1
                        )
                        is_first = len(delivered) == 0
                        dropped_chunks_before = (
                            pending_chunks if is_first else 0
                        )
                        dropped_frames_before = (
                            pending_frames if is_first else 0
                        )
                        discontinuity = bool(
                            (is_first and pending_chunks > 0) or seq_gap
                        )
                        if discontinuity:
                            self._counters["pcm_discontinuities"] += 1
                        delivered_frame = dataclass_replace(
                            frame,
                            delivery_monotonic_time_s=round(
                                float(delivery_time), 6
                            ),
                            age_s=round(float(age), 6),
                            discontinuity=discontinuity,
                            dropped_before_chunks=dropped_chunks_before,
                            dropped_before_frames=dropped_frames_before,
                        )
                        delivered.append(delivered_frame)
                        self._pcm_last_delivered_seq = frame.seq
                        self._counters["pcm_chunks_consumed"] += 1
                        self._counters["pcm_frames_consumed"] += frame.frames
                        self._counters["pcm_source_frames_consumed"] += (
                            frame.source_frames
                        )
                        self._counters["pcm_silence_frames_consumed"] += (
                            frame.silence_fill_frames
                        )
                    self._cond.notify_all()
                    return delivered
                if timeout_ms == 0:
                    return []
                auto_state = self._v16_auto_state_locked()
                if auto_state in (
                    "suspended",
                    "closed",
                    "stopped",
                    "revoked",
                    "failed",
                    "inactive",
                    "disabled",
                ):
                    return []
                if deadline is None:
                    self._cond.wait()
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    return []
                self._cond.wait(min(remaining, 0.05))

    def _v17_pcm_diagnostics_locked(self) -> Dict[str, object]:
        now_counters = self._counters
        queued_frames = sum(
            int(frame.frames) for frame in self._pcm_queue
        )
        rendered_frames = now_counters["pcm_frames_rendered"]
        rendered_source = now_counters["pcm_source_frames_rendered"]
        rendered_silence = now_counters["pcm_silence_frames_rendered"]
        consumed_frames = now_counters["pcm_frames_consumed"]
        consumed_source = now_counters["pcm_source_frames_consumed"]
        consumed_silence = now_counters["pcm_silence_frames_consumed"]
        dropped_frames = now_counters["pcm_frames_dropped"]
        dropped_source = now_counters["pcm_source_frames_dropped"]
        dropped_silence = now_counters["pcm_silence_frames_dropped"]
        return {
            "schema": PCM_DIAGNOSTICS_SCHEMA,
            "enabled": bool(self._auto_pcm_enabled),
            "active": bool(
                self._auto_pcm_enabled
                and self._pcm_observer_installed
                and self._state == "running"
                and self._auto_fault_code is None
            ),
            "format": {
                "sample_rate": PCM_SAMPLE_RATE,
                "channels": PCM_CHANNELS,
                "sample_width_bytes": PCM_SAMPLE_WIDTH_BYTES,
                "encoding": PCM_ENCODING,
                "frame_ms": PCM_FRAME_MS,
                "frames_per_chunk": PCM_FRAME_FRAMES,
                "bytes_per_chunk": PCM_FRAME_BYTES,
            },
            "policy": {
                "offline_only": True,
                "hardware_playback": False,
                "simulated_pcm": False,
                "source": "v10_actual_rendered_reference",
                "overflow": "drop_oldest_bounded",
                "single_consumer": True,
                "raw_pcm_in_diagnostics": False,
                "raw_pcm_in_repr": False,
                "raw_pcm_in_output_items": False,
                "raw_pcm_persisted": False,
                "terminal_receipts_in_output_stream": True,
                "clear_on": [
                    "generation_changed",
                    "token_changed",
                    "device_not_running",
                    "interrupt",
                    "cancel",
                    "voice_disabled",
                    "revoke",
                    "stop",
                    "fault",
                    "close",
                ],
            },
            "consumer": {
                "active": bool(self._pcm_consumer is not None),
                "single_owner": True,
                "identity_checked": True,
                "acquires_total": now_counters["pcm_consumer_acquires"],
                "releases_total": now_counters["pcm_consumer_releases"],
            },
            "queue": {
                "capacity_chunks": self._pcm_capacity,
                "capacity_frames": (
                    self._pcm_capacity * PCM_FRAME_FRAMES
                ),
                "capacity_bytes": (
                    self._pcm_capacity * PCM_FRAME_BYTES
                ),
                "current_chunks": len(self._pcm_queue),
                "current_frames": queued_frames,
                "current_bytes": len(self._pcm_queue) * PCM_FRAME_BYTES,
                "peak_chunks": self._pcm_peak_chunks,
                "peak_frames": self._pcm_peak_chunks * PCM_FRAME_FRAMES,
                "peak_bytes": self._pcm_peak_chunks * PCM_FRAME_BYTES,
            },
            "latency": {
                "limit_ms": self._pcm_latency_limit_ms,
                "limit_s": self._pcm_latency_limit_s,
                "max_queue_age_s": round(self._pcm_max_queue_age_s, 6),
                "max_delivered_age_s": round(
                    self._pcm_max_delivered_age_s, 6
                ),
                "max_dropped_age_s": round(self._pcm_max_dropped_age_s, 6),
            },
            "counters": {
                "frames_rendered": rendered_frames,
                "chunks_emitted": now_counters["pcm_chunks_emitted"],
                "frames_emitted": now_counters["pcm_frames_emitted"],
                "source_frames_rendered": rendered_source,
                "silence_frames_rendered": rendered_silence,
                "chunks_consumed": now_counters["pcm_chunks_consumed"],
                "frames_consumed": consumed_frames,
                "source_frames_consumed": consumed_source,
                "silence_frames_consumed": consumed_silence,
                "chunks_dropped": now_counters["pcm_chunks_dropped"],
                "frames_dropped": dropped_frames,
                "source_frames_dropped": dropped_source,
                "silence_frames_dropped": dropped_silence,
                "chunks_dropped_overflow": now_counters[
                    "pcm_chunks_dropped_overflow"
                ],
                "chunks_dropped_expired": now_counters[
                    "pcm_chunks_dropped_expired"
                ],
                "chunks_dropped_stale": now_counters[
                    "pcm_chunks_dropped_stale"
                ],
                "chunks_dropped_capture": now_counters[
                    "pcm_chunks_dropped_capture"
                ],
                "clear_events": now_counters["pcm_clear_events"],
                "cleared_chunks": now_counters["pcm_cleared_chunks"],
                "cleared_frames": now_counters["pcm_cleared_frames"],
                "discontinuities": now_counters["pcm_discontinuities"],
                "observer_errors": now_counters["pcm_observer_errors"],
                "clock_read_errors": now_counters[
                    "pcm_clock_read_errors"
                ],
                "consumer_acquires": now_counters[
                    "pcm_consumer_acquires"
                ],
                "consumer_releases": now_counters[
                    "pcm_consumer_releases"
                ],
            },
            "conservation": {
                "rendered_frames": rendered_frames,
                "consumed_frames": consumed_frames,
                "dropped_frames": dropped_frames,
                "queued_frames": queued_frames,
                "frames_balanced": (
                    rendered_frames
                    == consumed_frames + dropped_frames + queued_frames
                ),
                "rendered_source_frames": rendered_source,
                "consumed_source_frames": consumed_source,
                "dropped_source_frames": dropped_source,
                "source_frames_balanced": (
                    rendered_source
                    == consumed_source + dropped_source
                ),
                "rendered_silence_frames": rendered_silence,
                "consumed_silence_frames": consumed_silence,
                "dropped_silence_frames": dropped_silence,
                "silence_frames_balanced": (
                    rendered_silence
                    == consumed_silence + dropped_silence
                ),
                "chunks_emitted": now_counters["pcm_chunks_emitted"],
                "chunks_consumed": now_counters["pcm_chunks_consumed"],
                "chunks_dropped": now_counters["pcm_chunks_dropped"],
                "chunks_queued": len(self._pcm_queue),
                "chunks_balanced": (
                    now_counters["pcm_chunks_emitted"]
                    == now_counters["pcm_chunks_consumed"]
                    + sum(
                        1 for _ in self._pcm_queue
                    )
                    + (
                        now_counters["pcm_chunks_dropped"]
                        - now_counters["pcm_chunks_dropped_capture"]
                    )
                ),
            },
            "last_seq": self._pcm_seq,
            "last_delivered_seq": self._pcm_last_delivered_seq,
            "unreported_dropped_chunks": (
                self._pcm_unreported_dropped_chunks
            ),
            "unreported_dropped_frames": self._pcm_unreported_dropped_frames,
        }

    def _v17_detach_pcm_observer(self) -> None:
        if not self._auto_pcm_enabled:
            return
        claim = self._pcm_observer_claim
        self._pcm_observer_claim = None
        self._pcm_observer_installed = False
        if claim is None:
            # Never installed successfully (or already released): never
            # touch/detach an observer owned by someone else.
            return
        device = self._device
        release = getattr(device, "release_rendered_pcm_observer", None)
        if callable(release):
            try:
                release(claim)
            except Exception:
                pass

    def _v16_baseline_reset_locked(
        self, now: float, reason: str
    ) -> None:
        if not self._auto_enabled:
            return
        self._auto_baseline_s = now
        self._auto_next_deadline_s = now + self._auto_tick_interval_s
        self._auto_last_baseline_reason = reason
        self._auto_last_lateness_s = 0.0
        self._auto_output_backpressure = False
        self._counters["auto_baseline_resets"] += 1

    def _v16_output_can_accept_locked(self) -> bool:
        if len(self._output_queue) < self._output_capacity:
            return True
        return any(
            not bool(item.get("critical", False))
            for item in self._output_queue
        )

    def _v16_assign_seq_locked(
        self, item: Dict[str, object]
    ) -> Dict[str, object]:
        self._output_seq += 1
        item["seq"] = self._output_seq
        return item

    def _v16_enqueue_output_item_locked(
        self, item: Dict[str, object]
    ) -> bool:
        if not self._auto_enabled:
            return False
        item.setdefault("schema", OUTPUT_ITEM_SCHEMA)
        item["critical"] = bool(item.get("critical", False))
        if not item["critical"] and not self._v16_output_can_accept_locked():
            # Queue is full of critical terminal/transition items; never
            # drop them for a normal advance item. Auto scheduling pauses
            # via output backpressure until the consumer drains.
            self._counters["output_dropped_incoming"] += 1
            self._record_error_locked("output_backpressure_critical_full")
            self._cond.notify_all()
            return False
        self._v16_assign_seq_locked(item)
        if len(self._output_queue) >= self._output_capacity:
            # Prefer evicting oldest normal item.
            normal_index = next(
                (
                    idx
                    for idx, existing in enumerate(self._output_queue)
                    if not bool(existing.get("critical", False))
                ),
                None,
            )
            if normal_index is not None:
                del self._output_queue[normal_index]
                self._counters["output_dropped_oldest"] += 1
                if item["critical"]:
                    self._counters[
                        "output_evicted_normal_for_critical"
                    ] += 1
            elif item["critical"]:
                # Hard bound reached with only critical items; preserve the
                # newest critical item, mark evicted receipts explicitly
                # dropped, record the failure and fail closed.
                if self._output_queue:
                    evicted = self._output_queue.popleft()
                    for receipt in self._v16_top_receipts(evicted):
                        self._v16_mark_receipt_dropped_locked(receipt)
                self._counters["output_critical_evicted"] += 1
                self._record_error_locked("output_critical_overflow")
                self._v16_set_auto_fault_locked(
                    "output_critical_overflow",
                    "critical_output_queue_evicted_oldest",
                )
            else:
                self._counters["output_dropped_incoming"] += 1
                self._record_error_locked("output_normal_dropped_critical_full")
                self._cond.notify_all()
                return False
        self._output_queue.append(item)
        self._counters["output_items_emitted"] += 1
        depth = len(self._output_queue)
        if depth > self._output_peak:
            self._output_peak = depth
        self._cond.notify_all()
        return True

    @staticmethod
    def _v16_receipt_key(
        receipt: Mapping[str, object],
    ) -> Optional[Tuple[int, int]]:
        if (
            "generation" not in receipt
            or "playback_id" not in receipt
        ):
            return None
        try:
            generation = int(receipt.get("generation", 0) or 0)
            playback_id = int(receipt.get("playback_id", 0) or 0)
        except (TypeError, ValueError):
            return None
        if generation <= 0 or playback_id <= 0:
            return None
        return (generation, playback_id)

    @staticmethod
    def _v16_top_receipts(
        item: Mapping[str, object],
    ) -> List[Dict[str, object]]:
        result: List[Dict[str, object]] = []
        raw = item.get("terminal_receipts")
        if isinstance(raw, list):
            for receipt in raw:
                if isinstance(receipt, Mapping):
                    result.append(dict(receipt))
        return result

    @staticmethod
    def _v16_all_item_receipts(
        item: Mapping[str, object],
    ) -> List[Dict[str, object]]:
        result: List[Dict[str, object]] = []
        seen: set = set()
        for receipt in DeviceVoiceRuntime._v16_top_receipts(item):
            key = DeviceVoiceRuntime._v16_receipt_key(receipt)
            if key is None or key in seen:
                continue
            seen.add(key)
            result.append(receipt)
        transition = item.get("transition")
        if isinstance(transition, Mapping):
            embedded = transition.get("terminal_receipt")
            if isinstance(embedded, Mapping):
                receipt = dict(embedded)
                key = DeviceVoiceRuntime._v16_receipt_key(receipt)
                if key is not None and key not in seen:
                    seen.add(key)
                    result.append(receipt)
        return result

    def _v16_trim_receipt_ledger_locked(self) -> None:
        while len(self._output_receipt_ledger) > self._output_receipt_ledger_capacity:
            victim: Optional[Tuple[int, int]] = None
            for key, state in self._output_receipt_ledger.items():
                if state != "pending":
                    victim = key
                    break
            if victim is None:
                victim = next(iter(self._output_receipt_ledger))
            del self._output_receipt_ledger[victim]

    def _v16_claim_receipt_locked(
        self, receipt: Mapping[str, object]
    ) -> bool:
        key = self._v16_receipt_key(receipt)
        if key is None:
            return False
        if key in self._output_receipt_ledger:
            self._counters["output_receipts_deduplicated"] += 1
            return False
        self._output_receipt_ledger[key] = "pending"
        self._v16_trim_receipt_ledger_locked()
        return True

    def _v16_receipt_unread_locked(
        self, receipt: Mapping[str, object]
    ) -> bool:
        key = self._v16_receipt_key(receipt)
        if key is None:
            return False
        state = self._output_receipt_ledger.get(key)
        if state is None:
            self._output_receipt_ledger[key] = "pending"
            self._v16_trim_receipt_ledger_locked()
            return True
        return state == "pending"

    def _v16_mark_receipt_delivered_locked(
        self, receipt: Mapping[str, object]
    ) -> bool:
        key = self._v16_receipt_key(receipt)
        if key is None:
            return False
        state = self._output_receipt_ledger.get(key)
        if state == "delivered":
            return False
        if state == "dropped":
            return False
        self._output_receipt_ledger[key] = "delivered"
        self._counters["output_receipts_delivered"] += 1
        self._v16_trim_receipt_ledger_locked()
        return True

    def _v16_mark_receipt_dropped_locked(
        self, receipt: Mapping[str, object]
    ) -> bool:
        key = self._v16_receipt_key(receipt)
        if key is None:
            return False
        state = self._output_receipt_ledger.get(key)
        if state in ("dropped", "delivered"):
            return False
        self._output_receipt_ledger[key] = "dropped"
        self._counters["output_critical_receipts_dropped"] += 1
        self._v16_trim_receipt_ledger_locked()
        return True

    def _v16_mark_item_delivered_locked(
        self, item: Mapping[str, object]
    ) -> None:
        if not bool(item.get("critical", False)):
            return
        for receipt in self._v16_top_receipts(item):
            self._v16_mark_receipt_delivered_locked(receipt)

    def _v16_invalidate_output_locked(
        self,
        reason: str,
        *,
        old_generation: Optional[int] = None,
        new_generation: Optional[int] = None,
        purge_critical: bool,
    ) -> int:
        if not self._auto_enabled or not self._output_queue:
            return 0
        kept: Deque[Dict[str, object]] = deque()
        purged_critical: List[Dict[str, object]] = []
        dropped = 0
        for item in self._output_queue:
            critical = bool(item.get("critical", False))
            gen = item.get("generation")
            if not critical:
                dropped += 1
                continue
            purge = False
            if purge_critical:
                purge = (
                    old_generation is None
                    or gen == old_generation
                    or (
                        new_generation is not None
                        and gen != new_generation
                    )
                )
            if purge:
                dropped += 1
                purged_critical.append(item)
            else:
                kept.append(item)
        kept_receipt_keys: set = set()
        for item in kept:
            if not bool(item.get("critical", False)):
                continue
            for receipt in self._v16_all_item_receipts(item):
                key = self._v16_receipt_key(receipt)
                if key is not None:
                    kept_receipt_keys.add(key)
        preserved: "OrderedDict[Tuple[int, int], Dict[str, object]]" = (
            OrderedDict()
        )
        for item in purged_critical:
            for receipt in self._v16_all_item_receipts(item):
                key = self._v16_receipt_key(receipt)
                if key is None:
                    continue
                if key in kept_receipt_keys or key in preserved:
                    continue
                if not self._v16_receipt_unread_locked(receipt):
                    continue
                preserved[key] = receipt
        self._output_queue = kept
        if dropped:
            self._counters["output_stale_dropped"] += dropped
        now = self._auto_last_clock_s or 0.0
        wrapper_generation = (
            new_generation
            if new_generation is not None
            else self._generation
        )
        token_generation = (
            self._current_token.generation
            if self._current_token is not None
            else None
        )
        # Preserve each unread critical receipt as its own bounded critical
        # item. This avoids unbounded "splice" receipt lists across repeated
        # generation invalidations; queue capacity and critical hard-overflow
        # rules remain the sole bound (and fail explicitly when exceeded).
        for receipt in list(preserved.values()):
            error_code = receipt.get("error_code")
            summary: Dict[str, object] = {
                "kind": "terminal",
                "critical": True,
                "generation": wrapper_generation,
                "token_generation": token_generation,
                "device_clock_ms": self._auto_last_device_clock_ms,
                "monotonic_time_s": round(now, 6),
                "source_generation": receipt.get("generation"),
                "invalidated_reason": reason[:64],
                "terminal_receipts": [copy.deepcopy(receipt)],
                "error_codes": (
                    [str(error_code)[:64]]
                    if isinstance(error_code, str) and error_code
                    else []
                ),
                "lip_value": 0.0,
                "preserved_unread": True,
            }
            self._counters["output_receipts_preserved"] += 1
            self._v16_enqueue_output_item_locked(summary)
        return dropped

    def _v16_invalidate_for_terminal_request_locked(
        self, reason: str
    ) -> None:
        if not self._auto_enabled:
            return
        self._v16_invalidate_output_locked(
            reason, purge_critical=False
        )
        self._auto_output_backpressure = False
        self._v17_clear_pcm_locked(reason)
        self._v17_release_pcm_consumer_locked(reason)

    def _v16_sync_state_locked(
        self, now: Optional[float] = None
    ) -> None:
        if not self._auto_enabled:
            return
        if now is None:
            read_now, read_error = self._v16_clock_read()
            if read_now is not None:
                now = read_now
            else:
                now = self._auto_last_clock_s or 0.0
        gen = self._generation
        token_id = id(self._current_token) if self._current_token else None
        dev_state = self._device_state
        runtime_state = self._state
        handle_key = self._v16_playback_key_locked()
        first = self._auto_last_generation is None
        if first:
            self._auto_last_generation = gen
            self._auto_last_token_id = token_id
            self._auto_last_device_state = dev_state
            self._auto_last_runtime_state = runtime_state
            self._auto_last_handle_key = handle_key
            if (
                runtime_state == "running"
                and dev_state == "running"
                and self._current_token is not None
            ):
                self._v16_baseline_reset_locked(now, "initial")
            return
        did_reset = False
        if runtime_state != self._auto_last_runtime_state:
            old_runtime_state = self._auto_last_runtime_state
            self._auto_last_runtime_state = runtime_state
            if runtime_state in (
                "closing", "closed", "stopping", "stopped",
                "revoking", "revoked", "failed",
            ):
                self._v16_invalidate_output_locked(
                    "runtime_" + runtime_state,
                    purge_critical=False,
                )
                self._v17_clear_pcm_locked("runtime_" + runtime_state)
                self._v17_release_pcm_consumer_locked(
                    "runtime_" + runtime_state
                )
                self._auto_output_backpressure = False
                self._auto_safe_end_pending = False
                self._auto_safe_end_reason = None
            elif (
                runtime_state == "running"
                and old_runtime_state != "running"
                and dev_state == "running"
                and self._current_token is not None
            ):
                self._v16_baseline_reset_locked(now, "runtime_running")
                did_reset = True
        gen_changed = gen != self._auto_last_generation
        token_changed = token_id != self._auto_last_token_id
        if gen_changed or token_changed:
            old_generation = self._auto_last_generation
            reason = (
                "generation_changed" if gen_changed else "token_changed"
            )
            self._v16_invalidate_output_locked(
                reason,
                old_generation=(
                    old_generation if gen_changed else None
                ),
                new_generation=gen,
                purge_critical=True,
            )
            self._v17_clear_pcm_locked(reason)
            if gen_changed:
                self._counters["auto_generation_resets"] += 1
            self._auto_last_generation = gen
            self._auto_last_token_id = token_id
            self._auto_prev_initialized = False
            self._auto_prev_generation = None
            self._auto_prev_source_frames = 0
            self._auto_prev_consumed_frames = 0
            self._auto_last_device_clock_ms = 0
            if runtime_state == "running" and dev_state == "running":
                self._v16_baseline_reset_locked(now, reason)
                did_reset = True
        if dev_state != self._auto_last_device_state:
            old_dev_state = self._auto_last_device_state
            self._auto_last_device_state = dev_state
            if dev_state != "running":
                self._v16_invalidate_output_locked(
                    "device_" + str(dev_state),
                    purge_critical=False,
                )
                self._v17_clear_pcm_locked("device_" + str(dev_state))
                self._auto_output_backpressure = False
            elif (
                runtime_state == "running"
                and old_dev_state not in (None, "running")
                and not did_reset
            ):
                self._v16_baseline_reset_locked(now, "device_running")
                did_reset = True
        if handle_key != self._auto_last_handle_key:
            old_handle_key = self._auto_last_handle_key
            self._auto_last_handle_key = handle_key
            if (
                handle_key is not None
                and old_handle_key != handle_key
                and runtime_state == "running"
                and dev_state == "running"
            ):
                self._counters["auto_playback_resets"] += 1
                if old_handle_key is not None:
                    # A new handle replaced/was opened while an older handle
                    # was still tracked (including direct start_text_turn
                    # replacement with reused turn_id). Drop old queued PCM;
                    # natural completion changes handle -> None and preserves
                    # trailing PCM frames instead.
                    self._v17_clear_pcm_locked("new_playback_replaced")
                if not did_reset:
                    self._v16_baseline_reset_locked(now, "new_playback")

    def _v16_sanitize_event(self, event: object) -> Optional[Dict[str, object]]:
        if isinstance(event, Mapping):
            raw = dict(event)
        else:
            to_dict = getattr(event, "to_dict", None)
            if not callable(to_dict):
                return None
            try:
                raw = to_dict()
            except Exception:
                return None
            if not isinstance(raw, Mapping):
                return None
            raw = dict(raw)
        etype = raw.get("type")
        if not isinstance(etype, str) or not etype:
            return None
        safe: Dict[str, object] = {"type": etype[:64]}
        for key in (
            "at_ms",
            "state",
            "reason",
            "error_code",
            "playback_id",
            "turn_id",
            "segment_id",
            "seq",
            "binding_generation",
            "terminal",
            "consumed_frames",
            "consumed_bytes",
            "received_bytes",
            "position_ms",
            "playback_complete",
            "received_complete",
            "lip_value",
            "lip_ms",
        ):
            if key not in raw or raw.get(key) is None:
                continue
            value = raw.get(key)
            if isinstance(value, float):
                safe[key] = round(value, 6)
            elif isinstance(value, (str, int, bool)):
                safe[key] = value[:128] if isinstance(value, str) else value
        return safe

    def _v16_receipt_from_event(
        self, event: Mapping[str, object], generation: int
    ) -> Optional[Dict[str, object]]:
        if event.get("type") != "turn_receipt" or event.get("terminal") is not True:
            return None
        receipt: Dict[str, object] = {
            "generation": generation,
            "playback_id": int(event.get("playback_id", 0) or 0),
            "turn_id": str(event.get("turn_id") or ""),
            "state": str(event.get("state") or ""),
            "terminal": True,
            "reason": str(event.get("reason") or ""),
            "consumed_frames": int(event.get("consumed_frames", 0) or 0),
            "position_ms": round(
                float(event.get("position_ms", 0.0) or 0.0), 3
            ),
            "error_code": str(event.get("error_code") or ""),
        }
        return receipt

    def _v16_sanitize_terminal_receipt(
        self, receipt: object, generation: int
    ) -> Optional[Dict[str, object]]:
        if not isinstance(receipt, Mapping):
            return None
        try:
            return {
                "generation": int(
                    receipt.get("generation", generation) or generation
                ),
                "playback_id": int(receipt.get("playback_id", 0) or 0),
                "turn_id": str(receipt.get("turn_id") or ""),
                "state": str(receipt.get("state") or ""),
                "terminal": True,
                "reason": str(receipt.get("reason") or ""),
                "consumed_frames": int(
                    receipt.get("consumed_frames", 0) or 0
                ),
                "position_ms": round(
                    float(receipt.get("position_ms", 0.0) or 0.0), 3
                ),
                "error_code": str(receipt.get("error_code") or ""),
            }
        except (TypeError, ValueError):
            return None

    def _v16_device_diag_safe_locked(self) -> Dict[str, object]:
        try:
            diag = self._device.diagnostics()
        except BaseException:
            return {}
        return dict(diag) if isinstance(diag, Mapping) else {}

    def _v16_collect_receipts_from_diag_locked(
        self,
        diag: Mapping[str, object],
        *,
        now: float,
        reason: str,
        generation: Optional[int] = None,
        device_clock_ms: Optional[int] = None,
        lip_value: Optional[float] = None,
    ) -> int:
        receipts_raw = diag.get("terminal_receipts")
        if not isinstance(receipts_raw, list):
            return 0
        gen = self._generation if generation is None else generation
        clock_ms = (
            self._auto_last_device_clock_ms
            if device_clock_ms is None
            else device_clock_ms
        )
        new_receipts: List[Dict[str, object]] = []
        seen_in_batch: set = set()
        for raw in receipts_raw:
            receipt = self._v16_sanitize_terminal_receipt(raw, gen)
            if receipt is None:
                continue
            key = self._v16_receipt_key(receipt)
            if key is not None and key in seen_in_batch:
                continue
            if not self._v16_claim_receipt_locked(receipt):
                continue
            if key is not None:
                seen_in_batch.add(key)
            new_receipts.append(receipt)
            self._auto_last_device_clock_ms = clock_ms
            self._v17_clear_pcm_for_receipt_locked(receipt)
            self._v16_enqueue_output_item_locked(
                {
                    "kind": "terminal",
                    "critical": True,
                    "generation": gen,
                    "token_generation": (
                        self._current_token.generation
                        if self._current_token is not None
                        else None
                    ),
                    "device_clock_ms": clock_ms,
                    "monotonic_time_s": round(now, 6),
                    "reason": reason[:64],
                    "terminal_receipts": [copy.deepcopy(receipt)],
                    "error_codes": sorted(
                        {
                            str(code)[:64]
                            for code in [receipt.get("error_code")]
                            if isinstance(code, str) and code
                        }
                    ),
                    "lip_value": (
                        round(float(lip_value), 6)
                        if lip_value is not None
                        else 0.0
                    ),
                }
            )
        return len(new_receipts)

    def _v16_resolve_transition_receipt_locked(
        self,
        transition: Mapping[str, object],
        diag: Optional[Mapping[str, object]],
        used_keys: Optional[set] = None,
    ) -> Optional[Dict[str, object]]:
        raw = transition.get("terminal_receipt")
        if not isinstance(raw, Mapping):
            return None
        if "generation" in raw and "playback_id" in raw:
            return self._v16_sanitize_terminal_receipt(
                raw, self._generation
            )
        if not isinstance(diag, Mapping) or not isinstance(
            diag.get("terminal_receipts"), list
        ):
            return None
        try:
            target_state = str(raw.get("state") or "")
            target_reason = str(raw.get("reason") or "")
            target_consumed = int(raw.get("consumed_frames", 0) or 0)
        except (TypeError, ValueError):
            return None
        target_terminal = bool(raw.get("terminal", True))
        for candidate_raw in reversed(diag["terminal_receipts"]):  # type: ignore[union-attr]
            candidate = self._v16_sanitize_terminal_receipt(
                candidate_raw, self._generation
            )
            if candidate is None:
                continue
            key = self._v16_receipt_key(candidate)
            if key is None:
                continue
            if used_keys is not None and key in used_keys:
                continue
            ledger_state = self._output_receipt_ledger.get(key)
            if ledger_state in ("pending", "delivered", "dropped"):
                continue
            if (
                bool(candidate.get("terminal"))
                == target_terminal
                and str(candidate.get("state") or "") == target_state
                and str(candidate.get("reason") or "") == target_reason
                and int(candidate.get("consumed_frames", 0) or 0)
                == target_consumed
            ):
                if used_keys is not None:
                    used_keys.add(key)
                return candidate
        return None

    def _v16_enqueue_transition_locked(
        self,
        transition: Mapping[str, object],
        *,
        operation: str,
        outcome: str,
        error_code: Optional[str],
        now: float,
        device_clock_ms: int,
        receipt_override: Optional[Mapping[str, object]] = None,
    ) -> bool:
        if not self._auto_enabled:
            return False
        if not isinstance(transition, Mapping) or not transition:
            return False
        sanitized = _sanitize_transition(transition)
        if not isinstance(sanitized, Mapping):
            return False
        raw_receipt = transition.get("terminal_receipt")
        if receipt_override is not None:
            receipt = self._v16_sanitize_terminal_receipt(
                receipt_override, self._generation
            )
        elif (
            isinstance(raw_receipt, Mapping)
            and "generation" in raw_receipt
            and "playback_id" in raw_receipt
        ):
            receipt = self._v16_sanitize_terminal_receipt(
                raw_receipt, self._generation
            )
        else:
            # V14 normalized native-event transitions intentionally carry a
            # reduced receipt (no generation/playback_id). Never fabricate an
            # identity here; the canonical V13 receipt is resolved from the
            # device diagnostics snapshot by the observer.
            receipt = None
        receipt_is_new = False
        if receipt is not None:
            receipt_is_new = self._v16_claim_receipt_locked(receipt)
        if outcome in (
            "suppressed",
            "rejected_state",
            "stale_subscription",
            "stale_generation",
        ) and receipt is None and raw_receipt is None:
            return False
        terminal_receipts = (
            [receipt] if receipt is not None and receipt_is_new else []
        )
        error_codes: List[str] = []
        if isinstance(error_code, str) and error_code:
            error_codes.append(error_code[:64])
        failure_code = sanitized.get("failure_code")
        if isinstance(failure_code, str) and failure_code:
            if failure_code[:64] not in error_codes:
                error_codes.append(failure_code[:64])
        item: Dict[str, object] = {
            "kind": "transition",
            "critical": True,
            "generation": self._generation,
            "token_generation": (
                self._current_token.generation
                if self._current_token is not None
                else None
            ),
            "device_clock_ms": int(device_clock_ms),
            "monotonic_time_s": round(now, 6),
            "operation": operation[:64],
            "outcome": outcome[:64],
            "error_code": (
                str(error_code)[:64] if error_code else None
            ),
            "transition": copy.deepcopy(dict(sanitized)),
            "terminal_receipts": terminal_receipts,
            "error_codes": sorted(set(error_codes)),
        }
        return self._v16_enqueue_output_item_locked(item)

    def _v16_observe_task_locked(
        self,
        task: RuntimeTask,
        result: object,
        error: Optional[BaseException],
    ) -> None:
        if not self._auto_enabled:
            return
        now = self._auto_last_clock_s or 0.0
        error_code = (
            _safe_error_code(error) if error is not None else None
        )
        transitions: List[Tuple[Mapping[str, object], str, str, Optional[str]]] = []
        error_transition = (
            getattr(error, "transition", None)
            if error is not None
            else None
        )
        if isinstance(error_transition, Mapping):
            transitions.append(
                (
                    error_transition,
                    task.operation,
                    "device_error",
                    error_code,
                )
            )
        if error is None and isinstance(result, Mapping):
            if task.operation == "recover":
                transition = result.get("transition")
                if isinstance(transition, Mapping):
                    transitions.append(
                        (transition, "recover", "applied", None)
                    )
            elif task.operation in ("stop", "revoke", "close"):
                transition = result.get("device_transition")
                if isinstance(transition, Mapping):
                    transitions.append(
                        (
                            transition,
                            task.operation,
                            "applied",
                            result.get("device_error_code"),  # type: ignore[arg-type]
                        )
                    )
        if error is None and task.operation == "native_event":
            if isinstance(result, list):
                for item in result:
                    if not isinstance(item, Mapping):
                        continue
                    transition = item.get("transition")
                    if not isinstance(transition, Mapping):
                        continue
                    transitions.append(
                        (
                            transition,
                            str(item.get("operation") or "native_event"),
                            str(item.get("outcome") or ""),
                            (
                                str(item.get("error_code"))
                                if item.get("error_code")
                                else None
                            ),
                        )
                    )
        diag: Optional[Dict[str, object]] = None
        collect_ops = frozenset(
            {
                "set_voice_enabled",
                "finish_input",
                "interrupt_playback",
                "cancel_playback",
                "stop",
                "revoke",
                "close",
                "recover",
                "resubscribe_native",
                "native_event",
            }
        )
        op = task.operation
        need_playback_receipt_check = (
            (op == "start_text_turn" and (
                error is not None
                or bool(getattr(task, "_had_active_handle_before", False))
            ))
            or (
                op in ("append_text_segment", "end_text_input")
                and error is not None
            )
        )
        if transitions or op in collect_ops or need_playback_receipt_check:
            diag = self._v16_device_diag_safe_locked()
        clock_ms = self._auto_last_device_clock_ms
        if isinstance(diag, Mapping):
            clock = diag.get("clock")
            if isinstance(clock, Mapping):
                try:
                    clock_ms = int(
                        clock.get("device_clock_ms", 0) or 0
                    )
                except (TypeError, ValueError):
                    clock_ms = self._auto_last_device_clock_ms
        if diag is not None:
            self._auto_last_device_clock_ms = clock_ms
        if transitions:
            used_transition_keys: set = set()
            for transition, operation, outcome, code in transitions:
                resolved = self._v16_resolve_transition_receipt_locked(
                    transition, diag, used_transition_keys
                )
                self._v16_enqueue_transition_locked(
                    transition,
                    operation=operation,
                    outcome=outcome,
                    error_code=code,
                    now=now,
                    device_clock_ms=clock_ms,
                    receipt_override=resolved,
                )
        if (
            error is None
            and task.operation in ("interrupt_playback", "cancel_playback")
            and result is True
        ):
            reason = (
                "playback_cancelled"
                if task.operation == "cancel_playback"
                else "playback_interrupted"
            )
            self._v16_invalidate_output_locked(
                reason, purge_critical=False
            )
            self._v17_clear_pcm_locked(reason)
        if diag is not None:
            self._v16_collect_receipts_from_diag_locked(
                diag,
                now=now,
                reason=task.operation,
                device_clock_ms=clock_ms,
            )
        if error is None and task.operation == "set_voice_enabled":
            requested = task._args[0] if task._args else None
            if requested is False:
                self._v17_clear_pcm_locked("voice_disabled")
        if error is None and task.operation == "resubscribe_native":
            if self._state == "running" and self._device_state == "running":
                self._v16_baseline_reset_locked(now, "resubscribe_native")
        if error is None and task.operation == "recover":
            if self._state == "running" and self._device_state == "running":
                self._v16_baseline_reset_locked(now, "recover_success")

    def _v16_observe_bridge_results_locked(
        self, results: Sequence[Mapping[str, object]]
    ) -> None:
        if not self._auto_enabled or not results:
            return
        now = self._auto_last_clock_s or 0.0
        diag = self._v16_device_diag_safe_locked()
        clock_ms = 0
        if isinstance(diag, Mapping):
            clock = diag.get("clock")
            if isinstance(clock, Mapping):
                try:
                    clock_ms = int(clock.get("device_clock_ms", 0) or 0)
                except (TypeError, ValueError):
                    clock_ms = 0
        self._auto_last_device_clock_ms = clock_ms
        used_transition_keys: set = set()
        for item in results:
            if not isinstance(item, Mapping):
                continue
            transition = item.get("transition")
            if not isinstance(transition, Mapping):
                continue
            resolved = self._v16_resolve_transition_receipt_locked(
                transition, diag, used_transition_keys
            )
            self._v16_enqueue_transition_locked(
                transition,
                operation=str(item.get("operation") or "native_event"),
                outcome=str(item.get("outcome") or ""),
                error_code=(
                    str(item.get("error_code"))
                    if item.get("error_code")
                    else None
                ),
                now=now,
                device_clock_ms=clock_ms,
                receipt_override=resolved,
            )
        self._v16_collect_receipts_from_diag_locked(
            diag,
            now=now,
            reason="bridge_event",
            device_clock_ms=clock_ms,
        )

    def _v16_auto_prepare_locked(
        self, now: float
    ) -> Tuple[bool, Optional[float], Optional[float]]:
        """Return (due, wait_s, deadline_s) for the auto advance lane."""
        if not self._auto_enabled:
            return False, None, None
        if self._auto_fault_code is not None:
            return False, None, None
        if (
            self._state != "running"
            or self._device_state != "running"
            or self._current_token is None
            or self._bridge_failed
        ):
            return False, None, None
        if self._auto_next_deadline_s is None:
            self._v16_baseline_reset_locked(now, "runtime_running")
        deadline = self._auto_next_deadline_s
        if deadline is None:
            self._v16_baseline_reset_locked(now, "runtime_running")
            deadline = self._auto_next_deadline_s
            if deadline is None:
                return False, None, None
        overdue = now - deadline
        if overdue < 0.0:
            return False, max(0.0, -overdue), deadline
        if overdue > self._auto_long_pause_s:
            self._auto_max_lateness_s = max(
                self._auto_max_lateness_s, overdue
            )
            self._auto_last_lateness_s = overdue
            self._v16_set_auto_fault_locked(
                "auto_long_pause",
                "monotonic_gap_exceeds_%.3fs" % self._auto_long_pause_s,
            )
            return False, None, None
        missed_ticks = int(math.floor(overdue / self._auto_tick_interval_s)) + 1
        extra_missed = max(0, missed_ticks - 1)
        if extra_missed > self._auto_max_catchup_ticks:
            self._counters["auto_resync_skipped_ticks"] += missed_ticks
            self._auto_max_lateness_s = max(
                self._auto_max_lateness_s, overdue
            )
            self._auto_last_lateness_s = overdue
            self._auto_next_deadline_s = now + self._auto_tick_interval_s
            self._auto_output_backpressure = False
            return False, self._auto_tick_interval_s, self._auto_next_deadline_s
        if not self._v16_output_can_accept_locked():
            self._auto_output_backpressure = True
            self._auto_last_lateness_s = overdue
            self._auto_max_lateness_s = max(
                self._auto_max_lateness_s, overdue
            )
            self._counters["auto_backpressure_skipped_ticks"] += missed_ticks
            self._auto_next_deadline_s = now + self._auto_tick_interval_s
            self._record_error_locked("output_backpressure_critical_full")
            return False, self._auto_tick_interval_s, self._auto_next_deadline_s
        if self._auto_output_backpressure:
            self._auto_output_backpressure = False
            self._v16_baseline_reset_locked(
                now, "output_backpressure_cleared"
            )
            return False, self._auto_tick_interval_s, self._auto_next_deadline_s
        self._auto_last_lateness_s = overdue
        self._auto_max_lateness_s = max(
            self._auto_max_lateness_s, overdue
        )
        if extra_missed > 0:
            self._counters["auto_catchup_ticks"] += extra_missed
        return True, None, deadline

    def _v16_execute_auto_tick_worker(self) -> None:
        with self._cond:
            if not self._auto_enabled or self._auto_fault_code is not None:
                return
            token = self._current_token
            generation = self._generation
            deadline = self._auto_next_deadline_s
            if (
                token is None
                or deadline is None
                or self._state != "running"
                or self._device_state != "running"
            ):
                return
            prev_initialized = self._auto_prev_initialized
            prev_generation = self._auto_prev_generation
            prev_rendered_24k = self._auto_prev_rendered_24k
            prev_rendered_ticks = self._auto_prev_rendered_ticks
            prev_mapped = self._auto_prev_mapped_samples
            prev_source = self._auto_prev_source_frames
            prev_consumed = self._auto_prev_consumed_frames
            scheduled_latency = self._auto_last_lateness_s
        if (
            not prev_initialized
            or prev_generation != generation
        ):
            before_diag = self._v16_device_diag_safe_locked()
            self._v16_update_prev_from_diag_locked(
                before_diag, generation
            )
            with self._cond:
                prev_rendered_24k = self._auto_prev_rendered_24k
                prev_rendered_ticks = self._auto_prev_rendered_ticks
                prev_mapped = self._auto_prev_mapped_samples
                prev_source = self._auto_prev_source_frames
                prev_consumed = self._auto_prev_consumed_frames
        with self._cond:
            tick_handle = self._current_handle
            tick_playback_id = (
                int(tick_handle.playback_id)
                if tick_handle is not None
                else None
            )
            tick_turn_id = (
                str(tick_handle.turn_id)
                if tick_handle is not None
                else None
            )
            capture_active = bool(
                self._auto_pcm_enabled
                and self._pcm_observer_installed
                and self._state == "running"
                and self._device_state == "running"
                and self._auto_fault_code is None
            )
            if capture_active:
                self._pcm_tick_capture = []
        try:
            events = self._device.advance_output(
                self._auto_tick_ms, token=token
            )
        except Exception as exc:
            with self._cond:
                discarded_capture = (
                    list(self._pcm_tick_capture)
                    if self._pcm_tick_capture is not None
                    else []
                )
                self._pcm_tick_capture = None
                if discarded_capture:
                    self._v17_account_captured_drop_locked(
                        discarded_capture, "capture"
                    )
            self._v16_handle_auto_tick_exception(
                exc, generation=generation, deadline=deadline
            )
            return
        with self._cond:
            captured_pcm = (
                list(self._pcm_tick_capture)
                if self._pcm_tick_capture is not None
                else []
            )
            self._pcm_tick_capture = None
        after_diag = self._v16_device_diag_safe_locked()
        clock_ms = 0
        rendered_24k = 0
        rendered_ticks = 0
        mapped = 0
        source_consumed = 0
        consumed_metric = 0
        lip_value = 0.0
        if isinstance(after_diag, Mapping):
            clock_raw = after_diag.get("clock")
            if isinstance(clock_raw, Mapping):
                try:
                    clock_ms = int(clock_raw.get("device_clock_ms", 0) or 0)
                except (TypeError, ValueError):
                    clock_ms = 0
            session = after_diag.get("current_session")
            if isinstance(session, Mapping):
                try:
                    lip_value = round(
                        float(session.get("current_mouth", 0.0) or 0.0),
                        6,
                    )
                except (TypeError, ValueError):
                    lip_value = 0.0
                buffer_diag = session.get("buffer")
                if isinstance(buffer_diag, Mapping):
                    frames = buffer_diag.get("frames")
                    if isinstance(frames, Mapping):
                        try:
                            rendered_ticks = int(
                                frames.get("rendered_total", 0) or 0
                            )
                            mapped = int(
                                frames.get("mapped_output_samples_total", 0)
                                or 0
                            )
                        except (TypeError, ValueError):
                            rendered_ticks = 0
                            mapped = 0
                duplex = session.get("duplex")
                if isinstance(duplex, Mapping):
                    try:
                        rendered_24k = int(
                            duplex.get("rendered_24k_frames_total", 0)
                            or 0
                        )
                    except (TypeError, ValueError):
                        rendered_24k = 0
                    try:
                        source_consumed = int(
                            duplex.get(
                                "rendered_source_frames_total", 0
                            )
                            or 0
                        )
                    except (TypeError, ValueError):
                        source_consumed = 0
            metrics = after_diag.get("metrics")
            if isinstance(metrics, Mapping):
                try:
                    consumed_metric = int(
                        metrics.get("consumed_frames_total", 0) or 0
                    )
                except (TypeError, ValueError):
                    consumed_metric = 0
        rendered_24k_delta = max(0, rendered_24k - prev_rendered_24k)
        rendered_ticks_delta = max(
            0, rendered_ticks - prev_rendered_ticks
        )
        mapped_delta = max(0, mapped - prev_mapped)
        # Actual per-advance source frames consumed from the V13 render sink
        # (silence/underrun and idle ticks are zero). Terminal receipt
        # cumulative frames are a different scope and reported separately.
        consumed_delta = max(0, source_consumed - prev_source)
        safe_events: List[Dict[str, object]] = []
        terminal_receipts: List[Dict[str, object]] = []
        error_codes: List[str] = []
        normal_events: List[Dict[str, object]] = []
        for raw_event in events if isinstance(events, (list, tuple)) else []:
            safe = self._v16_sanitize_event(raw_event)
            if safe is None:
                continue
            safe_events.append(safe)
            if safe.get("type") == "turn_receipt" and safe.get("terminal"):
                receipt = self._v16_receipt_from_event(
                    safe, generation
                )
                if receipt is not None:
                    terminal_receipts.append(receipt)
                continue
            if safe.get("type") == "error":
                code = str(safe.get("error_code") or "error")[:64]
                if code not in error_codes:
                    error_codes.append(code)
                continue
            normal_events.append(safe)
        with self._cond:
            now_after, clock_error = self._v16_clock_read()
            if now_after is None:
                now_after = self._auto_last_clock_s or 0.0
            self._auto_prev_initialized = True
            self._auto_prev_generation = generation
            self._auto_prev_rendered_24k = rendered_24k
            self._auto_prev_rendered_ticks = rendered_ticks
            self._auto_prev_mapped_samples = mapped
            self._auto_prev_source_frames = source_consumed
            self._auto_prev_consumed_frames = consumed_metric
            self._auto_last_device_clock_ms = clock_ms
            if self._auto_next_deadline_s is not None:
                self._auto_next_deadline_s += self._auto_tick_interval_s
            self._auto_last_tick_s = now_after
            self._counters["auto_ticks_executed"] += 1
            self._update_shared_locked()
            if self._generation != generation:
                self._counters["output_stale_dropped"] += 1
                if captured_pcm:
                    self._v17_account_captured_drop_locked(
                        captured_pcm, "capture"
                    )
                self._cond.notify_all()
                return
            new_terminal_receipts: List[Dict[str, object]] = []
            for receipt in terminal_receipts:
                if self._v16_claim_receipt_locked(receipt):
                    new_terminal_receipts.append(receipt)
            terminal_receipts = new_terminal_receipts
            base_item: Dict[str, object] = {
                "generation": generation,
                "token_generation": token.generation,
                "device_clock_ms": clock_ms,
                "monotonic_time_s": round(now_after, 6),
                "scheduled_deadline_monotonic_s": (
                    round(deadline, 6)
                    if deadline is not None
                    else None
                ),
                "latency_s": round(
                    max(0.0, scheduled_latency), 6
                ),
                "rendered_ms": self._auto_tick_ms,
                "rendered_frames_24k_delta": rendered_24k_delta,
                "rendered_ticks_delta": rendered_ticks_delta,
                "mapped_source_frames_delta": mapped_delta,
                "consumed_frames_delta": consumed_delta,
                "terminal_consumed_frames_total": consumed_metric,
                "lip_value": lip_value,
                "events": normal_events,
                "event_count": len(safe_events),
            }
            advance_item = dict(base_item)
            advance_item.update(
                {
                    "kind": "advance",
                    "critical": False,
                }
            )
            advance_enqueued = self._v16_enqueue_output_item_locked(
                advance_item
            )
            advance_seq = (
                advance_item.get("seq") if advance_enqueued else None
            )
            terminal_seq: Optional[int] = None
            terminal_has_receipts = bool(terminal_receipts)
            if terminal_receipts or error_codes:
                terminal_item = {
                    "kind": "terminal",
                    "critical": True,
                    "generation": generation,
                    "token_generation": token.generation,
                    "device_clock_ms": clock_ms,
                    "monotonic_time_s": round(now_after, 6),
                    "terminal_receipts": terminal_receipts,
                    "error_codes": sorted(set(error_codes)),
                    "lip_value": lip_value,
                }
                terminal_enqueued = self._v16_enqueue_output_item_locked(
                    terminal_item
                )
                if terminal_enqueued:
                    terminal_seq = terminal_item.get("seq")
            interrupt_receipts = [
                receipt
                for receipt in terminal_receipts
                if self._v17_receipt_ends_old_playback(receipt)
            ]
            discard_captured = False
            if interrupt_receipts:
                # In-tick VAD barge-in/failed/cancelled ends the old playback:
                # clear queued old PCM AND discard this tick's captured batch
                # (including every frame of a long tick). They are counted as
                # dropped/conservation/discontinuity and never delivered;
                # natural completion (state=completed) keeps tail frames.
                self._v17_clear_pcm_locked(
                    "auto_tick_"
                    + str(interrupt_receipts[0].get("state") or "interrupt")
                )
                discard_captured = True
            if clock_error is not None:
                self._v16_set_auto_fault_locked(
                    clock_error, "clock_read_failed_after_tick"
                )
                discard_captured = True
            if captured_pcm and discard_captured:
                self._v17_account_captured_drop_locked(
                    captured_pcm, "capture"
                )
            elif captured_pcm and (
                self._auto_pcm_enabled
                and self._pcm_observer_installed
                and self._state == "running"
                and self._device_state == "running"
                and self._auto_fault_code is None
            ):
                self._v17_enqueue_captured_pcm_locked(
                    captured_pcm,
                    generation=generation,
                    token_generation=token.generation,
                    playback_id=tick_playback_id,
                    turn_id=tick_turn_id,
                    device_clock_ms=clock_ms,
                    monotonic_time_s=now_after,
                    scheduled_deadline_monotonic_s=deadline,
                    latency_s=max(0.0, scheduled_latency),
                    tick_lip_value=lip_value,
                    output_seq=advance_seq,
                    terminal_output_seq=(
                        terminal_seq if terminal_has_receipts else None
                    ),
                    terminal=terminal_has_receipts,
                    expected_frames=rendered_24k_delta,
                )
            elif captured_pcm:
                self._v17_account_captured_drop_locked(
                    captured_pcm, "capture"
                )
            self._cond.notify_all()

    def _v16_update_prev_from_diag_locked(
        self, diag: Mapping[str, object], generation: int
    ) -> None:
        rendered_24k = 0
        rendered_ticks = 0
        mapped = 0
        source_frames = 0
        consumed_metric = 0
        if isinstance(diag, Mapping):
            session = diag.get("current_session")
            if isinstance(session, Mapping):
                buffer_diag = session.get("buffer")
                if isinstance(buffer_diag, Mapping):
                    frames = buffer_diag.get("frames")
                    if isinstance(frames, Mapping):
                        try:
                            rendered_ticks = int(
                                frames.get("rendered_total", 0) or 0
                            )
                            mapped = int(
                                frames.get("mapped_output_samples_total", 0)
                                or 0
                            )
                        except (TypeError, ValueError):
                            rendered_ticks = 0
                            mapped = 0
                duplex = session.get("duplex")
                if isinstance(duplex, Mapping):
                    try:
                        rendered_24k = int(
                            duplex.get("rendered_24k_frames_total", 0)
                            or 0
                        )
                    except (TypeError, ValueError):
                        rendered_24k = 0
                    try:
                        source_frames = int(
                            duplex.get(
                                "rendered_source_frames_total", 0
                            )
                            or 0
                        )
                    except (TypeError, ValueError):
                        source_frames = 0
            metrics = diag.get("metrics")
            if isinstance(metrics, Mapping):
                try:
                    consumed_metric = int(
                        metrics.get("consumed_frames_total", 0) or 0
                    )
                except (TypeError, ValueError):
                    consumed_metric = 0
            clock_raw = diag.get("clock")
            if isinstance(clock_raw, Mapping):
                try:
                    self._auto_last_device_clock_ms = int(
                        clock_raw.get("device_clock_ms", 0) or 0
                    )
                except (TypeError, ValueError):
                    self._auto_last_device_clock_ms = 0
        with self._cond:
            self._auto_prev_initialized = True
            self._auto_prev_generation = generation
            self._auto_prev_rendered_24k = rendered_24k
            self._auto_prev_rendered_ticks = rendered_ticks
            self._auto_prev_mapped_samples = mapped
            self._auto_prev_source_frames = source_frames
            self._auto_prev_consumed_frames = consumed_metric

    def _v16_handle_auto_tick_exception(
        self, exc: BaseException, *, generation: int, deadline: Optional[float]
    ) -> None:
        code = _safe_error_code(exc)
        now = self._auto_last_clock_s or 0.0
        transition = getattr(exc, "transition", None)
        diag = self._v16_device_diag_safe_locked()
        clock_ms = self._auto_last_device_clock_ms
        if isinstance(diag, Mapping):
            clock_raw = diag.get("clock")
            if isinstance(clock_raw, Mapping):
                try:
                    clock_ms = int(
                        clock_raw.get("device_clock_ms", 0) or 0
                    )
                except (TypeError, ValueError):
                    clock_ms = self._auto_last_device_clock_ms
        with self._cond:
            self._auto_last_clock_s = now
            self._counters["auto_tick_errors"] += 1
            self._record_error_locked(code)
            self._auto_last_device_clock_ms = clock_ms
            self._update_shared_locked()
            if isinstance(transition, Mapping):
                self._v16_enqueue_transition_locked(
                    transition,
                    operation="advance_output",
                    outcome="device_error",
                    error_code=code,
                    now=now,
                    device_clock_ms=clock_ms,
                )
                receipt = transition.get("terminal_receipt")
                if isinstance(receipt, Mapping):
                    sanitized_receipt = self._v16_sanitize_terminal_receipt(
                        receipt, generation
                    )
                    if sanitized_receipt is not None:
                        self._v16_claim_receipt_locked(sanitized_receipt)
            self._v16_collect_receipts_from_diag_locked(
                diag,
                now=now,
                reason="auto_tick_error",
                device_clock_ms=clock_ms,
            )
            if (
                self._state != "running"
                or self._device_state != "running"
                or self._bridge_failed
            ):
                # Device/bridge failure uses existing V15 explicit recovery
                # path; auto drive stays paused until device runs again.
                self._auto_next_deadline_s = None
            else:
                self._v16_set_auto_fault_locked(
                    "auto_advance_failed", code
                )
            self._cond.notify_all()

    # ------------------------------------------------------------------ public lifecycle
    def _wait_worker_event(
        self, event: threading.Event, timeout_ms: Optional[int]
    ) -> bool:
        wait_s = 5.0 if timeout_ms is None else timeout_ms / 1000.0
        return bool(event.wait(wait_s))

    def _make_unowned_close_result_locked(
        self, *, duplicate: bool = False
    ) -> Dict[str, object]:
        thread = self._worker_thread
        exited = not bool(thread is not None and thread.is_alive())
        return {
            "schema": RUNTIME_RESULT_SCHEMA,
            "operation": "close",
            "ok": True,
            "closed": True,
            "state": "closed",
            "duplicate": duplicate,
            "cleanup_ok": True,
            "resources_owned": False,
            "device_touched": False,
            "device_error_code": None,
            "device_transition": None,
            "bridge_close": {},
            "pending_rejected": self._terminal_pending_rejected["close"],
            "worker_exited": exited,
            "worker": {
                "thread_name": WORKER_THREAD_NAME,
                "single_owner": True,
                "exited": exited,
                "alive": not exited,
            },
        }

    def _request_boot_terminal(
        self,
        operation: str,
        timeout_ms: Optional[int],
        *,
        reason: Optional[str] = None,
    ) -> Dict[str, object]:
        with self._cond:
            existing = self._boot_terminal_op
            if existing is not None and existing != operation:
                if existing == "close":
                    raise VoiceRuntimeError(
                        "runtime_closed",
                        operation + "_after_close",
                        operation=operation,
                    )
                raise VoiceRuntimeError(
                    "runtime_control_in_progress",
                    "boot_terminal_already_pending",
                    operation=operation,
                )
            duplicate = existing == operation
            self._boot_terminal_op = operation
            self._boot_terminal_reason = reason
            self._boot_cancel_requested = True
            if self._boot_cancel_reason is None:
                self._boot_cancel_reason = operation + "_during_start"
            if operation == "close":
                self._close_requested = True
            self._v16_invalidate_for_terminal_request_locked(
                operation + "_requested"
            )
            counter_key = {
                "close": "pending_rejected_close",
                "stop": "pending_rejected_stop",
                "revoke": "pending_rejected_revoke",
            }[operation]
            cleared = self._clear_queues_locked(
                include_controls=True,
                code="runtime_" + ("closed" if operation == "close" else operation + "ped"),
                detail="pending_cleared_by_boot_" + operation,
                counter_key=counter_key,
                preserve_ops=frozenset(),
                exclude_task=None,
                return_count=True,
            )
            if operation in self._terminal_pending_rejected:
                self._terminal_pending_rejected[operation] += int(cleared)
            self._cond.notify_all()
        if not self._wait_worker_event(self._worker_done, timeout_ms):
            raise VoiceRuntimeError(
                "runtime_timeout",
                "external_start_call_still_running",
                operation=operation,
                dispatched=True,
            )
        self._join_worker(1.0)
        with self._cond:
            result = self._boot_terminal_results.get(operation)
            if result is None:
                if operation == "close":
                    if self._owns_resources:
                        owner_result: Optional[Dict[str, object]] = None
                    else:
                        owner_result = self._make_unowned_close_result_locked()
                else:
                    owner_result = None
            else:
                owner_result = copy.deepcopy(result)
        if owner_result is None and operation == "close":
            # Worker finished/failed without a boot close result while this
            # instance still owns resources; no worker is alive now.
            if self._owns_resources:
                owner_result = self._close_without_worker(duplicate=duplicate)
                return owner_result
            with self._cond:
                owner_result = self._make_unowned_close_result_locked(
                    duplicate=duplicate
                )
                self._state = "closed"
                self._enabled = False
                self._close_result = copy.deepcopy(owner_result)
                self._cached_diagnostics = self._compose_diagnostics_locked(
                    None, None
                )
        if owner_result is None:
            raise VoiceRuntimeError(
                "runtime_failed",
                "start_failed_before_" + operation,
                operation=operation,
            )
        result = self._mark_worker_exit_result(owner_result)
        if duplicate:
            result["duplicate"] = True
        with self._cond:
            if operation == "close":
                self._state = "closed"
                self._enabled = False
                self._close_result = copy.deepcopy(result)
                if self._owns_resources:
                    self._release_ownership()
                if self._cached_diagnostics is None:
                    self._cached_diagnostics = self._compose_diagnostics_locked(
                        None, None
                    )
            elif operation == "stop":
                self._stop_result = copy.deepcopy(result)
            elif operation == "revoke":
                self._revoke_result = copy.deepcopy(result)
            self._update_shared_locked()
            self._cond.notify_all()
        return copy.deepcopy(result)

    # ------------------------------------------------------------------ public lifecycle
    def start(self, *, timeout_ms: Optional[int] = None) -> Dict[str, object]:
        timeout_ms = self._validate_timeout(timeout_ms)
        with self._cond:
            self._check_reentrant_locked()
            if self._state == "running":
                raise VoiceRuntimeError(
                    "runtime_already_started", "runtime_already_started"
                )
            if self._state == "starting":
                raise VoiceRuntimeError(
                    "runtime_starting", "runtime_starting"
                )
            if self._state == "closed":
                raise VoiceRuntimeError("runtime_closed", "start_after_close")
            if self._state in ("stopped", "revoked"):
                raise VoiceRuntimeError(
                    "runtime_stopped", "start_after_terminal_" + self._state
                )
            if self._state != "created":
                raise VoiceRuntimeError(
                    "runtime_not_ready", "start_not_allowed_" + self._state
                )
            boot_device_was_active = bool(
                self._device.state == "running"
                and self._device.token is not None
            )
            boot_bridge_was_active = bool(self._bridge.started)
            self._claim_ownership()
            self._state = "starting"
            self._enabled = False
            self._worker_exited = False
            self._worker_exiting = False
            self._worker_done.clear()
            self._init_done.clear()
            self._init_error = None
            self._start_result = None
            self._boot_cancel_requested = False
            self._boot_cancel_reason = None
            self._boot_terminal_op = None
            self._boot_terminal_reason = None
            self._boot_terminal_results = {}
            self._start_cleanup_summary = {}
            self._device_adopted = False
            self._bridge_adopted = False
            self._boot_device_was_active = boot_device_was_active
            self._boot_bridge_was_active = boot_bridge_was_active
            thread = threading.Thread(
                target=self._worker_main,
                name=WORKER_THREAD_NAME,
                daemon=True,
            )
            self._worker_thread = thread
            try:
                thread.start()
            except BaseException:
                self._state = "failed"
                self._worker_thread = None
                self._release_ownership()
                raise
        if timeout_ms is None:
            self._init_done.wait()
            timed_out = False
        else:
            timed_out = not self._init_done.wait(timeout_ms / 1000.0)
        if timed_out:
            with self._cond:
                if not self._init_done.is_set():
                    self._boot_cancel_requested = True
                    if self._boot_cancel_reason is None:
                        self._boot_cancel_reason = "start_timeout"
                    self._cond.notify_all()
                    raise VoiceRuntimeError(
                        "runtime_start_timeout",
                        "startup_timed_out_cancelled",
                        operation="start",
                        dispatched=True,
                    )
        with self._cond:
            error = self._init_error
            result = self._start_result
        if error is not None:
            if not isinstance(error, VoiceRuntimeError):
                self._join_worker(5.0)
            else:
                self._join_worker(5.0)
            raise error
        if result is None:
            self._join_worker(5.0)
            raise VoiceRuntimeError(
                "runtime_start_failed",
                "missing_start_result",
                operation="start",
            )
        return copy.deepcopy(result)

    def stop(self, *, timeout_ms: Optional[int] = None) -> Dict[str, object]:
        timeout_ms = self._validate_timeout(timeout_ms)
        duplicate = False
        with self._cond:
            self._check_reentrant_locked()
            st = self._state
            if st == "stopped" and self._stop_result is not None:
                duplicate_result = copy.deepcopy(self._stop_result)
                duplicate_result["duplicate"] = True
                return duplicate_result
            if st == "starting":
                boot_op = "stop"
            elif st == "stopping" and self._stop_task is not None:
                task = self._stop_task
                duplicate = True
                boot_op = None
            elif st in ("closed", "closing"):
                raise VoiceRuntimeError("runtime_closed", "stop_after_close")
            elif st in ("revoking", "revoked"):
                raise VoiceRuntimeError("runtime_revoked", "stop_after_revoke")
            elif st == "created":
                raise VoiceRuntimeError("runtime_not_started", "stop")
            elif st == "failed":
                raise VoiceRuntimeError(
                    "runtime_not_ready", "stop_not_allowed_failed"
                )
            elif st != "running":
                raise VoiceRuntimeError("runtime_not_ready", "stop_" + st)
            else:
                self._state = "stopping"
                self._v16_invalidate_for_terminal_request_locked(
                    "stop_requested"
                )
                cleared = self._clear_queues_locked(
                    include_controls=True,
                    code="runtime_stopped",
                    detail="pending_cleared_by_stop",
                    counter_key="pending_rejected_stop",
                    preserve_ops=frozenset({"close"}),
                    exclude_task=None,
                    return_count=True,
                )
                self._terminal_pending_rejected["stop"] += int(cleared)
                task = self._make_task_locked(
                    "stop", (), {}, timeout_ms=None,
                    priority_class="control", cancelable=False,
                )
                self._stop_task = task
                self._enqueue_urgent_locked(task)
                boot_op = None
                self._cond.notify_all()
        if boot_op == "stop":
            return self._request_boot_terminal("stop", timeout_ms)
        result = self._wait_task(task, timeout_ms)
        self._join_worker(5.0)
        result = self._mark_worker_exit_result(result)
        if duplicate:
            result = copy.deepcopy(result)
            result["duplicate"] = True
        with self._cond:
            if self._stop_result is not None:
                self._stop_result["worker_exited"] = result.get(
                    "worker_exited"
                )
                if isinstance(self._stop_result.get("worker"), dict):
                    self._stop_result["worker"]["exited"] = result.get(
                        "worker_exited"
                    )
                    self._stop_result["worker"]["alive"] = not bool(
                        result.get("worker_exited")
                    )
        return copy.deepcopy(result)

    def revoke(
        self, reason: str = "host_revoked", *, timeout_ms: Optional[int] = None
    ) -> Dict[str, object]:
        timeout_ms = self._validate_timeout(timeout_ms)
        if not isinstance(reason, str) or not reason:
            raise ValueError("reason must be a non-empty string")
        duplicate = False
        with self._cond:
            self._check_reentrant_locked()
            st = self._state
            if st == "revoked" and self._revoke_result is not None:
                duplicate_result = copy.deepcopy(self._revoke_result)
                duplicate_result["duplicate"] = True
                return duplicate_result
            if st == "starting":
                boot_op = "revoke"
            elif st == "revoking" and self._revoke_task is not None:
                task = self._revoke_task
                duplicate = True
                boot_op = None
            elif st in ("closed", "closing"):
                raise VoiceRuntimeError("runtime_closed", "revoke_after_close")
            elif st == "created":
                raise VoiceRuntimeError("runtime_not_started", "revoke")
            elif st == "failed":
                raise VoiceRuntimeError(
                    "runtime_not_ready", "revoke_not_allowed_failed"
                )
            elif st in ("stopped",):
                raise VoiceRuntimeError("runtime_stopped", "revoke_after_stop")
            elif st not in ("running", "stopping"):
                raise VoiceRuntimeError("runtime_not_ready", "revoke_" + st)
            else:
                boot_op = None
                if st == "stopping" and self._stop_task is not None:
                    if self._stop_task._status == "queued":
                        self._remove_queued_task_locked(self._stop_task)
                        self._fail_task_locked(
                            self._stop_task,
                            VoiceRuntimeError(
                                "runtime_revoked",
                                "stop_superseded_by_revoke",
                                operation="stop",
                                task_id=self._stop_task.task_id,
                            ),
                            status="rejected",
                        )
                        self._counters["pending_rejected_revoke"] += 1
                        self._terminal_pending_rejected["revoke"] += 1
                self._state = "revoking"
                self._v16_invalidate_for_terminal_request_locked(
                    "revoke_requested"
                )
                cleared = self._clear_queues_locked(
                    include_controls=True,
                    code="runtime_revoked",
                    detail="pending_cleared_by_revoke",
                    counter_key="pending_rejected_revoke",
                    preserve_ops=frozenset({"close"}),
                    exclude_task=self._stop_task
                    if self._stop_task is not None
                    and self._stop_task._status == "running"
                    else None,
                    return_count=True,
                )
                self._terminal_pending_rejected["revoke"] += int(cleared)
                task = self._make_task_locked(
                    "revoke",
                    (),
                    {"reason": reason},
                    timeout_ms=None,
                    priority_class="control",
                    cancelable=False,
                )
                self._revoke_task = task
                self._enqueue_urgent_locked(task)
                self._cond.notify_all()
        if boot_op == "revoke":
            return self._request_boot_terminal(
                "revoke", timeout_ms, reason=reason
            )
        result = self._wait_task(task, timeout_ms)
        self._join_worker(5.0)
        result = self._mark_worker_exit_result(result)
        if duplicate:
            result = copy.deepcopy(result)
            result["duplicate"] = True
        with self._cond:
            if self._revoke_result is not None:
                self._revoke_result["worker_exited"] = result.get(
                    "worker_exited"
                )
                if isinstance(self._revoke_result.get("worker"), dict):
                    self._revoke_result["worker"]["exited"] = result.get(
                        "worker_exited"
                    )
                    self._revoke_result["worker"]["alive"] = not bool(
                        result.get("worker_exited")
                    )
        return copy.deepcopy(result)

    def close(self, *, timeout_ms: Optional[int] = None) -> Dict[str, object]:
        timeout_ms = self._validate_timeout(timeout_ms)
        duplicate = False
        creator = False
        boot_close = False
        with self._cond:
            self._check_reentrant_locked()
            st = self._state
            if st == "closed" and self._close_result is not None:
                duplicate_result = copy.deepcopy(self._close_result)
                duplicate_result["duplicate"] = True
                return duplicate_result
            if st == "starting" or (
                self._boot_terminal_op == "close" and not self._worker_done.is_set()
            ):
                boot_close = True
                task = None
                queued_close = False
            elif st == "closing" and self._close_task is not None:
                task = self._close_task
                duplicate = True
                queued_close = True
            else:
                thread = self._worker_thread
                worker_alive = bool(thread is not None and thread.is_alive())
                can_queue = (
                    st in ("running", "stopping", "stopped", "revoking", "revoked")
                    and worker_alive
                    and not self._worker_exiting
                )
                if can_queue:
                    self._state = "closing"
                    self._v16_invalidate_for_terminal_request_locked(
                        "close_requested"
                    )
                    self._close_requested = True
                    cleared = self._clear_queues_locked(
                        include_controls=True,
                        code="runtime_closed",
                        detail="pending_cleared_by_close",
                        counter_key="pending_rejected_close",
                        preserve_ops=frozenset(),
                        exclude_task=None,
                        return_count=True,
                    )
                    self._terminal_pending_rejected["close"] += int(cleared)
                    task = self._make_task_locked(
                        "close", (), {}, timeout_ms=None,
                        priority_class="control", cancelable=False,
                    )
                    self._close_task = task
                    self._enqueue_urgent_locked(task)
                    creator = True
                    queued_close = True
                    self._cond.notify_all()
                elif not self._owns_resources:
                    # Never acquired ownership / failed before taking over:
                    # closing this instance must not touch another owner's
                    # device or bridge.
                    self._state = "closing"
                    self._v16_invalidate_for_terminal_request_locked(
                        "close_requested"
                    )
                    self._close_requested = True
                    cleared = self._clear_queues_locked(
                        include_controls=True,
                        code="runtime_closed",
                        detail="pending_cleared_by_close",
                        counter_key="pending_rejected_close",
                        preserve_ops=frozenset(),
                        exclude_task=None,
                        return_count=True,
                    )
                    self._terminal_pending_rejected["close"] += int(cleared)
                    task = None
                    queued_close = False
                    creator = True
                    self._cond.notify_all()
                else:
                    self._state = "closing"
                    self._v16_invalidate_for_terminal_request_locked(
                        "close_requested"
                    )
                    self._close_requested = True
                    cleared = self._clear_queues_locked(
                        include_controls=True,
                        code="runtime_closed",
                        detail="pending_cleared_by_close",
                        counter_key="pending_rejected_close",
                        preserve_ops=frozenset(),
                        exclude_task=None,
                        return_count=True,
                    )
                    self._terminal_pending_rejected["close"] += int(cleared)
                    task = None
                    queued_close = False
                    creator = True
                    self._cond.notify_all()
        if boot_close:
            return self._request_boot_terminal("close", timeout_ms)
        if queued_close:
            if task is None:
                raise VoiceRuntimeError(
                    "runtime_failed", "close_task_missing", operation="close"
                )
            result = self._wait_task(task, timeout_ms)
            self._join_worker(5.0)
            result = self._mark_worker_exit_result(result)
            if duplicate or not creator:
                result = copy.deepcopy(result)
                result["duplicate"] = True
            with self._cond:
                if self._close_result is not None:
                    self._close_result["worker_exited"] = result.get(
                        "worker_exited"
                    )
                    if isinstance(self._close_result.get("worker"), dict):
                        self._close_result["worker"]["exited"] = result.get(
                            "worker_exited"
                        )
                        self._close_result["worker"]["alive"] = not bool(
                            result.get("worker_exited")
                        )
                self._release_ownership()
            return copy.deepcopy(result)
        # Caller-side final cleanup path (no active worker).
        self._join_worker(5.0)
        if not self._owns_resources:
            with self._cond:
                result = self._make_unowned_close_result_locked(
                    duplicate=duplicate
                )
                self._state = "closed"
                self._enabled = False
                self._owns_resources = False
                self._close_result = copy.deepcopy(result)
                self._cached_diagnostics = self._compose_diagnostics_locked(
                    None, None
                )
                self._update_shared_locked()
                self._cond.notify_all()
            return copy.deepcopy(result)
        return self._close_without_worker(duplicate=duplicate)

    def _join_worker(self, timeout_s: float) -> None:
        with self._cond:
            thread = self._worker_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout_s)

    def _mark_worker_exit_result(
        self, result: Dict[str, object]
    ) -> Dict[str, object]:
        copy_result = copy.deepcopy(result)
        with self._cond:
            thread = self._worker_thread
            exited = not bool(thread is not None and thread.is_alive())
        copy_result["worker_exited"] = exited
        worker_info = copy_result.get("worker")
        if isinstance(worker_info, dict):
            worker_info["exited"] = exited
            worker_info["alive"] = not exited
        return copy_result

    def _close_without_worker(self, *, duplicate: bool) -> Dict[str, object]:
        device_error_code: Optional[str] = None
        device_transition: Optional[Dict[str, object]] = None
        bridge_close: Dict[str, object] = self._bridge_close_summary()
        device_cleanup_ok = True
        transition: Optional[Dict[str, object]] = None
        try:
            transition = self._device.close()
        except DeviceVoiceError as exc:
            device_error_code = exc.code
            transition = exc.transition
            if transition is None:
                device_transition = None
                device_cleanup_ok = exc.code != "cleanup_failed"
            else:
                device_cleanup_ok = bool(
                    transition.get("cleanup_ok", True)
                )
        except BaseException as exc:
            device_error_code = _safe_error_code(exc)
            device_cleanup_ok = False
        sanitized = _sanitize_transition(transition)
        if isinstance(sanitized, Mapping):
            device_transition = dict(sanitized)
        bridge_cleanup_ok = bool(
            bridge_close.get(
                "cleanup_ok", not bool(bridge_close.get("cleanup_errors"))
            )
        )
        cleanup_ok = (
            device_cleanup_ok
            and bridge_cleanup_ok
            and device_error_code != "cleanup_failed"
        )
        with self._cond:
            thread = self._worker_thread
            worker_alive = bool(thread is not None and thread.is_alive())
            result: Dict[str, object] = {
                "schema": RUNTIME_RESULT_SCHEMA,
                "operation": "close",
                "ok": True,
                "closed": True,
                "state": "closed",
                "duplicate": False,
                "resources_owned": True,
                "device_touched": True,
                "device_adopted": self._device_adopted,
                "bridge_adopted": self._bridge_adopted,
                "cleanup_ok": cleanup_ok,
                "device_error_code": device_error_code,
                "device_transition": device_transition,
                "bridge_close": copy.deepcopy(bridge_close),
                "pending_rejected": self._terminal_pending_rejected["close"],
                "worker": {
                    "thread_name": WORKER_THREAD_NAME,
                    "single_owner": True,
                    "exited": not worker_alive,
                    "alive": worker_alive,
                },
                "worker_exited": not worker_alive,
            }
            self._state = "closed"
            self._enabled = False
            self._worker_exited = not worker_alive
            self._counters["closes"] += 1
            if not cleanup_ok:
                self._record_error_locked("close_cleanup_failed")
            self._update_shared_locked()
            self._close_result = copy.deepcopy(result)
            self._cached_diagnostics = self._build_full_diagnostics_now()
            self._release_ownership()
            self._cond.notify_all()
        if duplicate:
            result["duplicate"] = True
            self._close_result["duplicate"] = True
        return copy.deepcopy(result)

    # ------------------------------------------------------------------ public submission / sync API
    def submit(
        self,
        operation: str,
        /,
        *args: object,
        timeout_ms: Optional[int] = None,
        **kwargs: object,
    ) -> RuntimeTask:
        timeout_ms = self._validate_timeout(timeout_ms)
        with self._cond:
            self._check_reentrant_locked()
            if not isinstance(operation, str) or operation not in _ALL_OPS:
                self._counters["rejected_unknown_operation"] += 1
                raise VoiceRuntimeError(
                    "runtime_unknown_operation",
                    "unknown_operation",
                    operation=str(operation)[:64],
                )
            if operation in _CONTROL_OPS:
                raise VoiceRuntimeError(
                    "runtime_control_method_required",
                    "use dedicated lifecycle method",
                    operation=operation,
                )
            if self._auto_enabled and operation == "advance_output":
                self._counters["manual_advance_rejected"] += 1
                raise VoiceRuntimeError(
                    "runtime_auto_advance_enabled",
                    "manual_advance_forbidden_in_auto_mode",
                    operation=operation,
                )
            if self._state != "running":
                raise self._lifecycle_rejection_locked(operation)
            if self._bridge_failed and operation not in _CONTROL_OPS:
                self._counters["rejected_native_failed"] += 1
                raise VoiceRuntimeError(
                    self._native_failure_code or "event_reliability_lost",
                    "explicit_recovery_required",
                    operation=operation,
                )
            is_event = operation in _EVENT_OPS
            queued = len(self._event_queue) + len(self._normal_queue)
            if queued >= self._max_pending_commands:
                self._counters["rejected_queue_full"] += 1
                self._counters["queue_full_backpressure"] += 1
                raise VoiceRuntimeError(
                    "runtime_queue_full",
                    "bounded_command_queue_full",
                    operation=operation,
                )
            bound_kwargs = dict(kwargs)
            bound_args = tuple(args)
            if operation in _TOKEN_OPS and "token" not in bound_kwargs:
                bound_kwargs["token"] = self._current_token
            if operation in ("interrupt_playback", "cancel_playback"):
                supplied = bound_kwargs.get("handle", None)
                if supplied is None:
                    if self._current_handle is None:
                        bound_kwargs["handle"] = None
                        bound_kwargs["_v15_no_handle_target"] = True
                    else:
                        bound_kwargs["handle"] = self._current_handle
            elif operation in _HANDLE_OPS and "handle" not in bound_kwargs:
                bound_kwargs["handle"] = self._current_handle
            if (
                operation in _REQUIRED_HANDLE_OPS
                and bound_kwargs.get("handle") is None
            ):
                raise VoiceRuntimeError(
                    "runtime_no_active_handle",
                    "no_current_playback_handle",
                    operation=operation,
                )
            if operation == "push_input":
                pcm = bound_args[0] if bound_args else None
                if isinstance(pcm, bytes):
                    frozen_pcm: object = pcm
                elif isinstance(pcm, (bytearray, memoryview)):
                    try:
                        frozen_pcm = bytes(pcm)
                    except (BufferError, TypeError, ValueError):
                        raise VoiceRuntimeError(
                            "invalid_audio_payload",
                            "pcm_snapshot_failed",
                            operation=operation,
                        ) from None
                else:
                    raise VoiceRuntimeError(
                        "invalid_audio_payload",
                        "pcm_must_be_bytes_like",
                        operation=operation,
                    )
                if not bound_args:
                    raise VoiceRuntimeError(
                        "invalid_audio_payload",
                        "pcm_argument_missing",
                        operation=operation,
                    )
                bound_args = (frozen_pcm,) + bound_args[1:]
            if operation == "native_event":
                if not bound_args:
                    raise VoiceRuntimeError(
                        "invalid_native_event_argument",
                        "raw_argument_missing",
                        operation=operation,
                    )
                raw = bound_args[0]
                if not isinstance(raw, Mapping):
                    raise VoiceRuntimeError(
                        "invalid_native_event_argument",
                        "raw_event_must_be_object",
                        operation=operation,
                    )
                bound_args = (
                    _freeze_native_raw(raw),
                ) + bound_args[1:]
            task = self._make_task_locked(
                operation,
                bound_args,
                bound_kwargs,
                timeout_ms=timeout_ms,
                priority_class="event" if is_event else "normal",
                cancelable=True,
            )
            if is_event:
                self._event_queue.append(task)
            else:
                self._normal_queue.append(task)
            depth = len(self._event_queue) + len(self._normal_queue)
            if depth > self._queue_peak:
                self._queue_peak = depth
            self._counters["submitted"] += 1
            self._cond.notify_all()
            return task

    def _sync_submit(
        self,
        operation: str,
        /,
        *args: object,
        timeout_ms: Optional[int] = None,
        **kwargs: object,
    ) -> object:
        task = self.submit(
            operation, *args, timeout_ms=timeout_ms, **kwargs
        )
        return self._wait_task(task, timeout_ms)

    def push_input(
        self, pcm: object, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> int:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self._sync_submit(
            "push_input", pcm, timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_push_input(
        self, pcm: object, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self.submit(
            "push_input", pcm, timeout_ms=timeout_ms, **kw
        )

    def advance_output(
        self,
        ms: int,
        *,
        token: Optional[DeviceToken] = None,
        device_clock_ms: Optional[int] = None,
        clock_ms: Optional[int] = None,
        timeout_ms: Optional[int] = None,
    ) -> List[object]:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        if device_clock_ms is not None:
            kw["device_clock_ms"] = device_clock_ms
        if clock_ms is not None:
            kw["clock_ms"] = clock_ms
        return self._sync_submit(
            "advance_output", ms, timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_advance_output(
        self,
        ms: int,
        *,
        token: Optional[DeviceToken] = None,
        device_clock_ms: Optional[int] = None,
        clock_ms: Optional[int] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        if device_clock_ms is not None:
            kw["device_clock_ms"] = device_clock_ms
        if clock_ms is not None:
            kw["clock_ms"] = clock_ms
        return self.submit(
            "advance_output", ms, timeout_ms=timeout_ms, **kw
        )

    def finish_input(
        self, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> List[object]:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self._sync_submit(
            "finish_input", timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_finish_input(
        self, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self.submit("finish_input", timeout_ms=timeout_ms, **kw)

    def drain_events(
        self, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> List[object]:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self._sync_submit(
            "drain_events", timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_drain_events(
        self, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self.submit("drain_events", timeout_ms=timeout_ms, **kw)

    def cancel_input(
        self, *, token: Optional[DeviceToken] = None,
        reason: str = "runtime_cancel_input",
        timeout_ms: Optional[int] = None,
    ) -> int:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self._sync_submit(
            "cancel_input", reason, timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_cancel_input(
        self, *, token: Optional[DeviceToken] = None,
        reason: str = "runtime_cancel_input",
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self.submit(
            "cancel_input", reason, timeout_ms=timeout_ms, **kw
        )

    def begin_input_turn(
        self, turn_id: str, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> List[object]:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self._sync_submit(
            "begin_input_turn", turn_id, timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_begin_input_turn(
        self, turn_id: str, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self.submit(
            "begin_input_turn", turn_id, timeout_ms=timeout_ms, **kw
        )

    def set_voice_enabled(
        self, enabled: bool, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> None:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        self._sync_submit(
            "set_voice_enabled", enabled, timeout_ms=timeout_ms, **kw
        )

    def submit_set_voice_enabled(
        self, enabled: bool, *, token: Optional[DeviceToken] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        return self.submit(
            "set_voice_enabled", enabled, timeout_ms=timeout_ms, **kw
        )

    def start_text_turn(
        self,
        turn_id: Optional[str] = None,
        *,
        token: Optional[DeviceToken] = None,
        arm_barge_in: bool = False,
        timeout_ms: Optional[int] = None,
    ) -> DevicePlaybackHandle:
        kw: Dict[str, object] = {"arm_barge_in": arm_barge_in}
        if token is not None:
            kw["token"] = token
        return self._sync_submit(
            "start_text_turn", turn_id, timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_start_text_turn(
        self,
        turn_id: Optional[str] = None,
        *,
        token: Optional[DeviceToken] = None,
        arm_barge_in: bool = False,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {"arm_barge_in": arm_barge_in}
        if token is not None:
            kw["token"] = token
        return self.submit(
            "start_text_turn", turn_id, timeout_ms=timeout_ms, **kw
        )

    def append_text_segment(
        self,
        text: str,
        segment_id: Optional[str] = None,
        *,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> object:
        kw: Dict[str, object] = {}
        if handle is not None:
            kw["handle"] = handle
        return self._sync_submit(
            "append_text_segment",
            text,
            segment_id,
            timeout_ms=timeout_ms,
            **kw,
        )

    def submit_append_text_segment(
        self,
        text: str,
        segment_id: Optional[str] = None,
        *,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if handle is not None:
            kw["handle"] = handle
        return self.submit(
            "append_text_segment",
            text,
            segment_id,
            timeout_ms=timeout_ms,
            **kw,
        )

    def end_text_input(
        self,
        *,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> bool:
        kw: Dict[str, object] = {}
        if handle is not None:
            kw["handle"] = handle
        return self._sync_submit(
            "end_text_input", timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_end_text_input(
        self,
        *,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if handle is not None:
            kw["handle"] = handle
        return self.submit("end_text_input", timeout_ms=timeout_ms, **kw)

    def interrupt_playback(
        self,
        reason: str = "runtime_interrupt",
        *,
        token: Optional[DeviceToken] = None,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> bool:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        if handle is not None:
            kw["handle"] = handle
        return self._sync_submit(
            "interrupt_playback", reason, timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_interrupt_playback(
        self,
        reason: str = "runtime_interrupt",
        *,
        token: Optional[DeviceToken] = None,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        if handle is not None:
            kw["handle"] = handle
        return self.submit(
            "interrupt_playback", reason, timeout_ms=timeout_ms, **kw
        )

    def cancel_playback(
        self,
        reason: str = "runtime_cancel",
        *,
        token: Optional[DeviceToken] = None,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> bool:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        if handle is not None:
            kw["handle"] = handle
        return self._sync_submit(
            "cancel_playback", reason, timeout_ms=timeout_ms, **kw
        )  # type: ignore[return-value]

    def submit_cancel_playback(
        self,
        reason: str = "runtime_cancel",
        *,
        token: Optional[DeviceToken] = None,
        handle: Optional[DevicePlaybackHandle] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        kw: Dict[str, object] = {}
        if token is not None:
            kw["token"] = token
        if handle is not None:
            kw["handle"] = handle
        return self.submit(
            "cancel_playback", reason, timeout_ms=timeout_ms, **kw
        )

    def native_event(
        self,
        raw: Mapping[str, object],
        *,
        timeout_ms: Optional[int] = None,
    ) -> List[Dict[str, object]]:
        return self._sync_submit(
            "native_event", raw, timeout_ms=timeout_ms
        )  # type: ignore[return-value]

    def submit_native_event(
        self,
        raw: Mapping[str, object],
        *,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        return self.submit("native_event", raw, timeout_ms=timeout_ms)

    def _aux_control_in_progress_locked(self, operation: str) -> bool:
        if (
            self._in_flight_task is not None
            and self._in_flight_task.operation == operation
        ):
            return True
        return any(
            task.operation == operation for task in self._aux_queue
        )

    def submit_recover(
        self,
        *,
        route_id: Optional[str] = None,
        timeout_ms: Optional[int] = None,
    ) -> RuntimeTask:
        timeout_ms = self._validate_timeout(timeout_ms)
        with self._cond:
            self._check_reentrant_locked()
            if self._state != "running":
                raise self._lifecycle_rejection_locked("recover")
            if self._aux_control_in_progress_locked("recover"):
                self._counters["control_in_progress_rejected"] += 1
                raise VoiceRuntimeError(
                    "runtime_control_in_progress",
                    "recover_already_pending",
                    operation="recover",
                )
            if len(self._aux_queue) >= self._max_control_pending:
                self._counters["control_queue_rejected"] += 1
                raise VoiceRuntimeError(
                    "runtime_control_queue_full",
                    "bounded_control_queue_full",
                    operation="recover",
                )
            task = self._make_task_locked(
                "recover",
                (),
                {"route_id": route_id},
                timeout_ms=timeout_ms,
                priority_class="control",
                cancelable=False,
            )
            self._enqueue_aux_locked(task)
            self._cond.notify_all()
            return task

    def recover(
        self,
        *,
        route_id: Optional[str] = None,
        timeout_ms: Optional[int] = None,
    ) -> Dict[str, object]:
        timeout_ms = self._validate_timeout(timeout_ms)
        task = self.submit_recover(
            route_id=route_id, timeout_ms=timeout_ms
        )
        return self._wait_task(task, timeout_ms)  # type: ignore[return-value]

    def submit_resubscribe_native(
        self, *, timeout_ms: Optional[int] = None
    ) -> RuntimeTask:
        timeout_ms = self._validate_timeout(timeout_ms)
        with self._cond:
            self._check_reentrant_locked()
            if self._state != "running":
                raise self._lifecycle_rejection_locked(
                    "resubscribe_native"
                )
            if self._aux_control_in_progress_locked("resubscribe_native"):
                self._counters["control_in_progress_rejected"] += 1
                raise VoiceRuntimeError(
                    "runtime_control_in_progress",
                    "resubscribe_native_already_pending",
                    operation="resubscribe_native",
                )
            if len(self._aux_queue) >= self._max_control_pending:
                self._counters["control_queue_rejected"] += 1
                raise VoiceRuntimeError(
                    "runtime_control_queue_full",
                    "bounded_control_queue_full",
                    operation="resubscribe_native",
                )
            task = self._make_task_locked(
                "resubscribe_native",
                (),
                {},
                timeout_ms=timeout_ms,
                priority_class="control",
                cancelable=False,
            )
            self._enqueue_aux_locked(task)
            self._cond.notify_all()
            return task

    def resubscribe_native(
        self, *, timeout_ms: Optional[int] = None
    ) -> Dict[str, object]:
        timeout_ms = self._validate_timeout(timeout_ms)
        task = self.submit_resubscribe_native(timeout_ms=timeout_ms)
        return self._wait_task(task, timeout_ms)  # type: ignore[return-value]

    def wait_until_idle(self, *, timeout_ms: Optional[int] = None) -> bool:
        timeout_ms = self._validate_timeout(timeout_ms)
        if threading.current_thread() is self._worker_thread:
            raise VoiceRuntimeError(
                "runtime_reentrant", "wait_until_idle_from_worker"
            )
        deadline = (
            None
            if timeout_ms is None
            else time.monotonic() + timeout_ms / 1000.0
        )
        with self._cond:
            while True:
                if (
                    self._in_flight_task is None
                    and not self._urgent_queue
                    and not self._aux_queue
                    and not self._event_queue
                    and not self._normal_queue
                ):
                    return True
                if deadline is None:
                    self._cond.wait(0.05)
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(min(remaining, 0.05))

    @property
    def output_pending(self) -> int:
        with self._cond:
            return len(self._output_queue)

    @property
    def auto_enabled(self) -> bool:
        return bool(self._auto_enabled)

    @property
    def auto_state(self) -> str:
        with self._cond:
            return self._v16_auto_state_locked()

    @property
    def auto_pcm_output(self) -> bool:
        return bool(self._auto_pcm_enabled)

    @property
    def pcm_pending_chunks(self) -> int:
        with self._cond:
            return len(self._pcm_queue)

    @property
    def pcm_consumer_active(self) -> bool:
        with self._cond:
            return self._pcm_consumer is not None

    def acquire_pcm_consumer(self) -> RuntimePcmConsumer:
        """Acquire the single-owner V17 bounded PCM output consumer."""

        with self._cond:
            self._check_reentrant_locked()
            if not self._auto_pcm_enabled:
                raise VoiceRuntimeError(
                    "runtime_pcm_output_disabled",
                    "auto_pcm_output_not_enabled",
                    operation="acquire_pcm_consumer",
                )
            if self._state in ("closed", "closing"):
                raise VoiceRuntimeError(
                    "runtime_closed",
                    "pcm_consumer_after_close",
                    operation="acquire_pcm_consumer",
                )
            if self._state in ("stopped", "revoked", "failed"):
                raise VoiceRuntimeError(
                    "runtime_stopped",
                    "pcm_consumer_after_terminal_" + self._state,
                    operation="acquire_pcm_consumer",
                )
            if self._pcm_consumer is not None:
                raise VoiceRuntimeError(
                    "runtime_pcm_consumer_owned",
                    "single_pcm_consumer_already_active",
                    operation="acquire_pcm_consumer",
                )
            token = self._pcm_next_consumer_token
            self._pcm_next_consumer_token += 1
            consumer = RuntimePcmConsumer(self, token)
            self._pcm_consumer = consumer
            self._counters["pcm_consumer_acquires"] += 1
            self._cond.notify_all()
            return consumer

    def poll_output(
        self,
        *,
        timeout_ms: Optional[int] = None,
        max_items: int = 1,
    ) -> List[Dict[str, object]]:
        """Consume bounded auto-drive output items (oldest first)."""
        timeout_ms = self._validate_timeout(timeout_ms)
        if (
            not isinstance(max_items, int)
            or isinstance(max_items, bool)
            or max_items <= 0
            or max_items > 256
        ):
            raise ValueError("max_items must be an integer in [1, 256]")
        deadline = (
            None
            if timeout_ms is None
            else time.monotonic() + timeout_ms / 1000.0
        )
        with self._cond:
            self._check_reentrant_locked()
            if not self._auto_enabled:
                raise VoiceRuntimeError(
                    "runtime_auto_disabled",
                    "auto_advance_not_enabled",
                    operation="poll_output",
                )
            while True:
                if self._output_queue:
                    terminal_state = self._state in (
                        "closing", "closed", "stopping", "stopped",
                        "revoking", "revoked", "failed",
                    )
                    items: List[Dict[str, object]] = []
                    while self._output_queue:
                        item = self._output_queue.popleft()
                        if not bool(item.get("critical", False)) and (
                            terminal_state
                            or item.get("generation") != self._generation
                        ):
                            self._counters["output_stale_dropped"] += 1
                            continue
                        self._counters["output_items_consumed"] += 1
                        self._v16_mark_item_delivered_locked(item)
                        items.append(copy.deepcopy(item))
                        if len(items) >= max_items:
                            break
                    if (
                        self._auto_output_backpressure
                        and self._v16_output_can_accept_locked()
                    ):
                        now_clear, clock_err = self._v16_clock_read()
                        if now_clear is not None and clock_err is None:
                            self._auto_last_clock_s = max(
                                now_clear,
                                self._auto_last_clock_s or now_clear,
                            )
                            self._auto_output_backpressure = False
                            self._v16_baseline_reset_locked(
                                now_clear, "output_backpressure_cleared"
                            )
                    self._cond.notify_all()
                    if items:
                        return items
                    continue
                if timeout_ms == 0:
                    return []
                auto_state = self._v16_auto_state_locked()
                if auto_state in (
                    "suspended",
                    "closed",
                    "stopped",
                    "revoked",
                    "failed",
                    "inactive",
                    "disabled",
                ):
                    return []
                if deadline is None:
                    self._cond.wait()
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    return []
                self._cond.wait(min(remaining, 0.05))

    def resume_auto(self) -> Dict[str, object]:
        """Explicitly clear a V16 auto-drive fault and reset the baseline."""
        with self._cond:
            self._check_reentrant_locked()
            if not self._auto_enabled:
                raise VoiceRuntimeError(
                    "runtime_auto_disabled",
                    "auto_advance_not_enabled",
                    operation="resume_auto",
                )
            st = self._state
            if st in ("created",):
                raise VoiceRuntimeError(
                    "runtime_not_started",
                    "start_required",
                    operation="resume_auto",
                )
            if st in ("closed", "closing"):
                raise VoiceRuntimeError(
                    "runtime_closed",
                    "resume_auto_after_close",
                    operation="resume_auto",
                )
            if st in ("stopped", "revoked"):
                raise VoiceRuntimeError(
                    "runtime_stopped",
                    "resume_auto_after_terminal_" + st,
                    operation="resume_auto",
                )
            if st != "running":
                raise VoiceRuntimeError(
                    "runtime_not_ready",
                    "resume_auto_" + st,
                    operation="resume_auto",
                )
            now, clock_error = self._v16_clock_read()
            if now is None or clock_error is not None:
                self._v16_set_auto_fault_locked(
                    clock_error or "auto_clock_invalid",
                    "resume_auto_invalid_clock",
                )
                raise VoiceRuntimeError(
                    "auto_clock_invalid", "monotonic_clock_invalid"
                )
            cleared = self._auto_fault_code
            self._auto_fault_code = None
            self._auto_fault_detail = None
            self._auto_output_backpressure = False
            self._auto_last_clock_s = now
            self._v16_sync_state_locked(now)
            self._v16_baseline_reset_locked(now, "explicit_resume_auto")
            self._auto_prev_initialized = False
            self._auto_next_deadline_s = now + self._auto_tick_interval_s
            self._cond.notify_all()
            return {
                "schema": AUTO_DIAGNOSTICS_SCHEMA,
                "operation": "resume_auto",
                "ok": True,
                "enabled": True,
                "state": self._v16_auto_state_locked(),
                "fault_cleared": cleared,
                "baseline_monotonic_s": round(now, 6),
                "next_deadline_monotonic_s": round(
                    self._auto_next_deadline_s, 6
                ),
                "tick_ms": self._auto_tick_ms,
            }

    def diagnostics(
        self, *, timeout_ms: Optional[int] = None
    ) -> Dict[str, object]:
        timeout_ms = self._validate_timeout(timeout_ms)
        if threading.current_thread() is self._worker_thread:
            with self._cond:
                cached = self._cached_diagnostics
                if cached is not None:
                    return copy.deepcopy(cached)
                return self._compose_diagnostics_locked(None, None)
        queued_task: Optional[RuntimeTask] = None
        with self._cond:
            self._check_reentrant_locked()
            st = self._state
            thread = self._worker_thread
            worker_alive = bool(thread is not None and thread.is_alive())
            if st == "created":
                pass
            elif st == "running":
                self._counters["diagnostics_requests"] += 1
                for existing in self._aux_queue:
                    if existing.operation == "diagnostics":
                        self._counters["diagnostics_coalesced"] += 1
                        self._counters["control_coalesced"] += 1
                        queued_task = existing
                        self._cond.notify_all()
                        break
                if queued_task is None:
                    if len(self._aux_queue) >= self._max_control_pending:
                        self._counters["control_queue_rejected"] += 1
                        raise VoiceRuntimeError(
                            "runtime_control_queue_full",
                            "bounded_control_queue_full",
                            operation="diagnostics",
                        )
                    task = self._make_task_locked(
                        "diagnostics",
                        (),
                        {},
                        timeout_ms=timeout_ms,
                        priority_class="control",
                        cancelable=False,
                    )
                    self._enqueue_aux_locked(task)
                    self._cond.notify_all()
                    queued_task = task
            elif (
                st in ("closed", "stopped", "revoked", "failed")
                or not worker_alive
                or self._worker_exiting
            ):
                if self._cached_diagnostics is not None:
                    return copy.deepcopy(self._cached_diagnostics)
                if not worker_alive and self._owns_resources:
                    return self._build_full_diagnostics_now()
                return self._compose_diagnostics_locked(None, None)
            else:
                cached = self._cached_diagnostics
                if cached is not None:
                    return copy.deepcopy(cached)
                return self._compose_diagnostics_locked(None, None)
        if st == "created":
            if self._owns_resources and not self._worker_exiting:
                return self._build_full_diagnostics_now()
            return self._compose_diagnostics_locked(None, None)
        if queued_task is None:
            return self._compose_diagnostics_locked(None, None)
        result = self._wait_task(queued_task, timeout_ms)
        return result  # type: ignore[return-value]

    # ------------------------------------------------------------------ task queue helpers
    def _make_task_locked(
        self,
        operation: str,
        args: Tuple[object, ...],
        kwargs: Dict[str, object],
        *,
        timeout_ms: Optional[int],
        priority_class: str,
        cancelable: bool,
    ) -> RuntimeTask:
        task_id = self._next_task_id
        self._next_task_id += 1
        return RuntimeTask(
            self,
            task_id,
            operation,
            args,
            kwargs,
            timeout_ms=timeout_ms,
            priority_class=priority_class,
            cancelable=cancelable,
        )

    def _update_control_peak_locked(self) -> None:
        depth = len(self._urgent_queue) + len(self._aux_queue)
        if depth > self._control_peak:
            self._control_peak = depth
            self._counters["control_peak"] = depth

    def _enqueue_urgent_locked(self, task: RuntimeTask) -> None:
        priority = _CONTROL_PRIORITY.get(task.operation, 99)
        index = 0
        while index < len(self._urgent_queue):
            existing = self._urgent_queue[index]
            existing_key = (
                _CONTROL_PRIORITY.get(existing.operation, 99),
                existing.task_id,
            )
            if (priority, task.task_id) < existing_key:
                break
            index += 1
        self._urgent_queue.insert(index, task)
        self._counters["submitted"] += 1
        self._update_control_peak_locked()

    def _enqueue_aux_locked(self, task: RuntimeTask) -> None:
        self._aux_queue.append(task)
        self._counters["submitted"] += 1
        self._update_control_peak_locked()

    def _remove_queued_task_locked(self, task: RuntimeTask) -> bool:
        for queue in (self._normal_queue, self._event_queue):
            try:
                queue.remove(task)
                return True
            except ValueError:
                pass
        for index, existing in enumerate(self._urgent_queue):
            if existing is task:
                del self._urgent_queue[index]
                return True
        try:
            self._aux_queue.remove(task)
            return True
        except ValueError:
            pass
        return False

    def _fail_task_locked(
        self,
        task: RuntimeTask,
        error: BaseException,
        *,
        status: str,
    ) -> None:
        task._args = ()
        task._kwargs = {}
        task._status = status
        task._error = error
        task._finished_at = time.monotonic()
        task._done_event.set()
        self._record_task_summary_locked(task)
        self._record_error_locked(_safe_error_code(error))

    def _clear_queues_locked(
        self,
        *,
        include_controls: bool,
        code: str,
        detail: str,
        counter_key: str,
        preserve_ops: frozenset[str],
        exclude_task: Optional[RuntimeTask],
        return_count: bool = False,
    ) -> object:
        removed: List[RuntimeTask] = []
        for queue in (self._normal_queue, self._event_queue):
            while queue:
                removed.append(queue.popleft())
        if include_controls:
            kept_urgent: List[RuntimeTask] = []
            for task in self._urgent_queue:
                if task is exclude_task or task.operation in preserve_ops:
                    kept_urgent.append(task)
                else:
                    removed.append(task)
            self._urgent_queue = kept_urgent
            kept_aux: Deque[RuntimeTask] = deque()
            for task in self._aux_queue:
                if task is exclude_task or task.operation in preserve_ops:
                    kept_aux.append(task)
                else:
                    removed.append(task)
            self._aux_queue = kept_aux
        now = time.monotonic()
        for task in removed:
            if task._status != "queued":
                continue
            task._args = ()
            task._kwargs = {}
            task._status = "rejected"
            task._dispatched = False
            task._error = VoiceRuntimeError(
                code,
                detail,
                operation=task.operation,
                task_id=task.task_id,
            )
            task._finished_at = now
            task._done_event.set()
            self._record_task_summary_locked(task)
        count = len(removed)
        if count:
            self._counters[counter_key] = (
                self._counters.get(counter_key, 0) + count
            )
            self._record_error_locked(code)
        return count if return_count else None

    def _cancel_task(self, task: RuntimeTask) -> bool:
        with self._cond:
            if task._status != "queued" or not task._cancelable:
                return False
            if not self._remove_queued_task_locked(task):
                return False
            task._args = ()
            task._kwargs = {}
            task._status = "cancelled"
            task._error = VoiceRuntimeError(
                "runtime_cancelled",
                "cancelled_before_dispatch",
                operation=task.operation,
                task_id=task.task_id,
            )
            task._finished_at = time.monotonic()
            task._done_event.set()
            self._counters["cancelled"] += 1
            self._counters["task_cancellations"] += 1
            self._record_task_summary_locked(task)
            self._cond.notify_all()
            return True

    def _expire_task_locked(self, task: RuntimeTask) -> VoiceRuntimeError:
        error = VoiceRuntimeError(
            "runtime_timeout",
            "timed_out_before_dispatch",
            operation=task.operation,
            task_id=task.task_id,
            dispatched=False,
        )
        task._args = ()
        task._kwargs = {}
        task._status = "timed_out"
        task._error = error
        task._finished_at = time.monotonic()
        task._done_event.set()
        self._counters["timed_out_queued"] += 1
        self._counters["task_timeouts"] += 1
        self._record_task_summary_locked(task)
        return error

    def _wait_task(
        self, task: RuntimeTask, timeout_ms: Optional[int]
    ) -> object:
        timeout_ms = self._validate_timeout(timeout_ms)
        if (
            threading.current_thread() is self._worker_thread
            and not task._done_event.is_set()
        ):
            with self._cond:
                self._check_reentrant_locked()
            raise VoiceRuntimeError(
                "runtime_reentrant",
                "result_wait_from_worker",
                operation=task.operation,
                task_id=task.task_id,
            )
        if timeout_ms is None:
            task._done_event.wait()
        else:
            deadline = time.monotonic() + timeout_ms / 1000.0
            while not task._done_event.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                task._done_event.wait(remaining)
            if not task._done_event.is_set():
                with self._cond:
                    if task._done_event.is_set():
                        pass
                    elif task._status == "queued" and task._cancelable:
                        if self._remove_queued_task_locked(task):
                            error = self._expire_task_locked(task)
                            self._cond.notify_all()
                            raise error
                    if not task._done_event.is_set():
                        raise VoiceRuntimeError(
                            "runtime_timeout",
                            (
                                "dispatched_operation_not_cancelled"
                                if task._dispatched
                                else "queued_control_not_cancelled"
                            ),
                            operation=task.operation,
                            task_id=task.task_id,
                            dispatched=task._dispatched,
                        )
        with self._cond:
            error = task._error
            result = task._result
            status = task._status
        if error is not None:
            raise error
        if status == "failed":
            raise VoiceRuntimeError(
                "runtime_failed",
                "task_failed_without_error",
                operation=task.operation,
                task_id=task.task_id,
                dispatched=True,
            )
        return result

    def _pop_next_action_locked(
        self, *, auto_ready: bool
    ) -> Tuple[Optional[RuntimeTask], bool]:
        while True:
            while self._urgent_queue:
                task = self._urgent_queue.pop(0)
                if self._prepare_task_locked(task):
                    self._counters["urgent_processed"] += 1
                    return task, False
            event_pending = bool(self._event_queue)
            aux_pending = bool(self._aux_queue)
            normal_pending = bool(self._normal_queue)
            auto_pending = bool(auto_ready and self._auto_enabled)
            if (
                not event_pending
                and not aux_pending
                and not normal_pending
                and not auto_pending
            ):
                return None, False
            other_pending = aux_pending or normal_pending or auto_pending
            if event_pending and (
                not other_pending
                or self._event_streak < self._event_burst_limit
            ):
                task = self._event_queue.popleft()
                if other_pending:
                    self._event_streak += 1
                else:
                    self._event_streak = 0
                if self._prepare_task_locked(task):
                    return task, False
                continue
            lanes: List[str] = []
            if aux_pending:
                lanes.append("aux")
            if normal_pending:
                lanes.append("normal")
            if auto_pending:
                lanes.append("auto")
            if not lanes:
                if event_pending:
                    task = self._event_queue.popleft()
                    self._event_streak = 0
                    if self._prepare_task_locked(task):
                        return task, False
                    continue
                return None, False
            order = ["aux", "normal", "auto"]
            chosen: Optional[str] = None
            if self._yield_last in order:
                start_index = order.index(self._yield_last)
                for offset in range(1, 4):
                    candidate = order[(start_index + offset) % 3]
                    if candidate in lanes:
                        chosen = candidate
                        break
            if chosen is None:
                chosen = lanes[0]
            self._event_streak = 0
            if chosen == "auto":
                self._yield_last = "auto"
                return None, True
            if chosen == "aux":
                task = self._aux_queue.popleft()
                self._yield_last = "aux"
                if self._prepare_task_locked(task):
                    self._counters["aux_processed"] += 1
                    return task, False
                continue
            task = self._normal_queue.popleft()
            self._yield_last = "normal"
            if self._prepare_task_locked(task):
                return task, False

    def _prepare_task_locked(self, task: RuntimeTask) -> bool:
        now = time.monotonic()
        if task._status != "queued":
            self._counters["skipped_cancelled"] += 1
            return False
        if (
            task._cancelable
            and task._deadline is not None
            and now >= task._deadline
        ):
            error = VoiceRuntimeError(
                "runtime_timeout",
                "expired_before_dispatch",
                operation=task.operation,
                task_id=task.task_id,
                dispatched=False,
            )
            task._args = ()
            task._kwargs = {}
            task._status = "timed_out"
            task._error = error
            task._finished_at = now
            task._done_event.set()
            self._counters["timed_out_queued"] += 1
            self._counters["skipped_expired"] += 1
            self._counters["task_timeouts"] += 1
            self._record_task_summary_locked(task)
            self._record_error_locked("runtime_timeout")
            return False
        task._status = "running"
        task._dispatched = True
        task._started_at = now
        task._had_active_handle_before = self._current_handle is not None
        self._in_flight_task = task
        self._counters["dispatched"] += 1
        return True

    def _complete_task_locked(
        self,
        task: RuntimeTask,
        *,
        result: object = None,
        error: Optional[BaseException] = None,
    ) -> None:
        task._args = ()
        task._kwargs = {}
        task._finished_at = time.monotonic()
        if error is None:
            task._status = "completed"
            task._result = result
            task._error = None
            self._counters["completed"] += 1
        else:
            task._status = "failed"
            task._error = error
            self._counters["failed"] += 1
            self._record_error_locked(_safe_error_code(error))
        if task.operation in _CONTROL_OPS:
            self._counters["controls_processed"] += 1
        elif task.operation in _EVENT_OPS:
            self._counters["events_processed"] += 1
        else:
            self._counters["normal_processed"] += 1
        if task.operation == "native_event" and error is None:
            if isinstance(result, list):
                self._counters["native_events_applied"] += len(result)
        self._record_task_summary_locked(task)
        if self._in_flight_task is task:
            self._in_flight_task = None
        self._update_shared_locked()
        self._v16_observe_task_locked(task, result, error)
        task._done_event.set()
        self._cond.notify_all()

    def _handle_bridge_failure(self, exc: BaseException) -> None:
        code = _safe_error_code(exc)
        with self._cond:
            self._bridge_failed = True
            self._native_failure_code = code
            self._counters["bridge_failures"] += 1
            self._record_error_locked(code)
            self._update_shared_locked()
            if self._auto_enabled:
                self._v17_clear_pcm_locked("bridge_failure")
                self._v16_collect_receipts_from_diag_locked(
                    self._v16_device_diag_safe_locked(),
                    now=self._auto_last_clock_s or 0.0,
                    reason="bridge_failure",
                )
            self._clear_queues_locked(
                include_controls=False,
                code=code,
                detail="native_failure_pending_cleared",
                counter_key="native_failures_pending_cleared",
                preserve_ops=frozenset(),
                exclude_task=None,
            )
            self._cond.notify_all()

    # ------------------------------------------------------------------ worker lifecycle
    def _worker_main(self) -> None:
        initialized = False
        try:
            initialized = self._worker_init()
            if initialized:
                self._worker_loop()
        except BaseException as exc:
            try:
                self._worker_crash(exc)
            except BaseException:
                pass
        finally:
            try:
                self._worker_finalize(initialized=initialized)
            except BaseException:
                with self._cond:
                    self._state = "failed"
                    self._worker_exited = True
                    self._worker_exiting = True
                    self._enabled = False
                    self._worker_done.set()
                    self._init_done.set()
                    self._cond.notify_all()

    def _boot_cleanup(self) -> Dict[str, object]:
        device = self._device
        cleanup_errors: List[str] = []
        with self._cond:
            op = self._boot_terminal_op
            reason = self._boot_terminal_reason
            device_adopted = (
                self._device_adopted or self._boot_device_was_active
            )
            bridge_was_active = (
                self._bridge_adopted or self._boot_bridge_was_active
            )
        device_transition: Optional[Dict[str, object]] = None
        device_error_code: Optional[str] = None
        device_cleanup_ok = True
        try:
            if device is not None:
                if op == "close":
                    if device.state != "closed" or not device.closed:
                        try:
                            device_transition = _sanitize_transition(
                                device.close()
                            )  # type: ignore[assignment]
                        except DeviceVoiceError as exc:
                            device_error_code = _safe_error_code(exc)
                            device_transition = _sanitize_transition(
                                exc.transition
                            )  # type: ignore[assignment]
                            if device_error_code == "cleanup_failed":
                                device_cleanup_ok = False
                        except BaseException as exc:
                            device_error_code = _safe_error_code(exc)
                            device_cleanup_ok = False
                            cleanup_errors.append(device_error_code)
                elif op == "revoke":
                    token = None
                    try:
                        token = device.token
                    except BaseException:
                        token = None
                    if token is not None and device.state != "closed":
                        try:
                            device_transition = _sanitize_transition(
                                device.revoke(
                                    str(reason or "host_revoked")
                                )
                            )  # type: ignore[assignment]
                        except DeviceVoiceError as exc:
                            device_error_code = _safe_error_code(exc)
                            device_transition = _sanitize_transition(
                                exc.transition
                            )  # type: ignore[assignment]
                            if device_error_code == "cleanup_failed":
                                device_cleanup_ok = False
                        except BaseException as exc:
                            device_error_code = _safe_error_code(exc)
                            device_cleanup_ok = False
                            cleanup_errors.append(device_error_code)
                elif op == "stop":
                    token = None
                    try:
                        token = device.token
                    except BaseException:
                        token = None
                    if token is not None and device.state in (
                        "running", "interrupted", "error", "stopped"
                    ):
                        try:
                            device_transition = _sanitize_transition(
                                device.stop(token)
                            )  # type: ignore[assignment]
                        except DeviceVoiceError as exc:
                            device_error_code = _safe_error_code(exc)
                            device_transition = _sanitize_transition(
                                exc.transition
                            )  # type: ignore[assignment]
                            if device_error_code == "cleanup_failed":
                                device_cleanup_ok = False
                        except BaseException as exc:
                            device_error_code = _safe_error_code(exc)
                            device_cleanup_ok = False
                            cleanup_errors.append(device_error_code)
                elif not device_adopted and device.state != "closed":
                    # Timeout/startup failure: clean up owned non-active
                    # device; never close a pre-existing active adopted one.
                    try:
                        device_transition = _sanitize_transition(
                            device.close()
                        )  # type: ignore[assignment]
                    except DeviceVoiceError as exc:
                        device_error_code = _safe_error_code(exc)
                        device_transition = _sanitize_transition(
                            exc.transition
                        )  # type: ignore[assignment]
                        if device_error_code == "cleanup_failed":
                            device_cleanup_ok = False
                    except BaseException as exc:
                        device_error_code = _safe_error_code(exc)
                        device_cleanup_ok = False
                        cleanup_errors.append(device_error_code)
        except BaseException as exc:
            device_error_code = _safe_error_code(exc)
            device_cleanup_ok = False
            cleanup_errors.append(device_error_code)
        try:
            if op in ("close", "stop", "revoke") or not bridge_was_active:
                bridge_close = self._bridge_close_summary()
            else:
                bridge_close = {}
        except BaseException as exc:
            code = _safe_error_code(exc)
            cleanup_errors.append(code)
            bridge_close = {
                "cleanup_ok": False,
                "cleanup_errors": 1,
                "error_code": code,
            }
        if isinstance(device_transition, Mapping):
            device_cleanup_ok = bool(
                device_transition.get("cleanup_ok", True)
            ) and device_cleanup_ok
        if device_error_code == "cleanup_failed":
            device_cleanup_ok = False
        bridge_cleanup_ok = bool(
            bridge_close.get(
                "cleanup_ok", not bool(bridge_close.get("cleanup_errors"))
            )
        )
        cleanup_ok = (
            device_cleanup_ok
            and bridge_cleanup_ok
            and device_error_code != "cleanup_failed"
            and not cleanup_errors
        )
        return {
            "device_transition": copy.deepcopy(device_transition),
            "device_error_code": device_error_code,
            "bridge_close": copy.deepcopy(bridge_close),
            "cleanup_ok": cleanup_ok,
            "cleanup_errors": list(cleanup_errors),
            "device_adopted": bool(device_adopted),
        }

    def _build_boot_terminal_result(
        self, operation: str, summary: Mapping[str, object]
    ) -> Dict[str, object]:
        state = {
            "close": "closed",
            "stop": "stopped",
            "revoke": "revoked",
        }[operation]
        result: Dict[str, object] = {
            "schema": RUNTIME_RESULT_SCHEMA,
            "operation": operation,
            "ok": True,
            "state": state,
            "duplicate": False,
            "cleanup_ok": bool(summary.get("cleanup_ok", False)),
            "device_error_code": summary.get("device_error_code"),
            "device_transition": copy.deepcopy(
                summary.get("device_transition")
            ),
            "bridge_close": copy.deepcopy(summary.get("bridge_close")),
            "pending_rejected": self._terminal_pending_rejected.get(
                operation, 0
            ),
            "worker_exited": False,
            "worker": {
                "thread_name": WORKER_THREAD_NAME,
                "single_owner": True,
                "exited": False,
                "alive": True,
            },
        }
        if operation == "close":
            result["closed"] = True
            result["worker"]["clock_owner"] = (
                "worker_executes_monotonic_wallclock_advance"
                if self._auto_enabled
                else "worker_executes_host_advance_commands"
            )
        return result

    def _worker_init(self) -> bool:
        device = self._device
        bridge = self._bridge

        def cancellation_reason() -> Optional[str]:
            with self._cond:
                if (
                    self._boot_cancel_requested
                    or self._close_requested
                    or self._boot_terminal_op is not None
                ):
                    return self._boot_cancel_reason or (
                        "close_during_start"
                        if self._close_requested
                        else "start_cancelled"
                    )
            return None

        def check_cancel() -> None:
            reason = cancellation_reason()
            if reason is not None:
                raise VoiceRuntimeError(
                    "runtime_start_cancelled",
                    reason,
                    operation="start",
                    dispatched=True,
                )

        try:
            with self._cond:
                self._worker_started_wall = time.time()
            check_cancel()
            if self._auto_pcm_enabled:
                claim_fn = getattr(
                    device, "claim_rendered_pcm_observer", None
                )
                release_fn = getattr(
                    device, "release_rendered_pcm_observer", None
                )
                if not callable(claim_fn) or not callable(release_fn):
                    raise VoiceRuntimeError(
                        "runtime_pcm_observer_unsupported",
                        "device_missing_pcm_observer_claim_api",
                        operation="start",
                        dispatched=True,
                    )
                try:
                    claim = claim_fn(self._v17_on_rendered_pcm)
                except DeviceVoiceError as exc:
                    if exc.code == "pcm_observer_owned":
                        raise VoiceRuntimeError(
                            "runtime_pcm_observer_owned",
                            "rendered_pcm_observer_already_installed",
                            operation="start",
                            dispatched=True,
                        ) from exc
                    raise VoiceRuntimeError(
                        "runtime_pcm_observer_install_failed",
                        _safe_error_code(exc),
                        operation="start",
                        dispatched=True,
                    ) from exc
                except Exception as exc:
                    raise VoiceRuntimeError(
                        "runtime_pcm_observer_install_failed",
                        _safe_error_code(exc),
                        operation="start",
                        dispatched=True,
                    ) from exc
                if claim is None:
                    raise VoiceRuntimeError(
                        "runtime_pcm_observer_install_failed",
                        "observer_claim_missing",
                        operation="start",
                        dispatched=True,
                    )
                with self._cond:
                    self._pcm_observer_claim = claim
                    self._pcm_observer_installed = True
            if device.state in ("initialized", "stopped"):
                transition = device.start()
                self._device_adopted = False
            elif device.state == "running" and device.token is not None:
                transition = None
                self._device_adopted = True
            else:
                raise VoiceRuntimeError(
                    "runtime_device_not_startable",
                    "device_state_" + device.state,
                    operation="start",
                )
            check_cancel()
            if device.token is None:
                raise VoiceRuntimeError(
                    "runtime_no_device_token",
                    "device_start_no_token",
                    operation="start",
                )
            if bridge.closed:
                raise VoiceRuntimeError(
                    "runtime_bridge_closed",
                    "bridge_already_closed",
                    operation="start",
                )
            if bridge.started:
                handshake = None
                self._bridge_adopted = True
            else:
                handshake = bridge.start()
                self._bridge_adopted = False
            check_cancel()
            if handshake is None:
                bridge_diag = bridge.diagnostics()
                raw_handshake = bridge_diag.get("handshake")
                handshake = (
                    copy.deepcopy(raw_handshake)
                    if isinstance(raw_handshake, Mapping)
                    else {}
                )
            sanitized_transition = _sanitize_transition(transition)
            with self._cond:
                if (
                    self._boot_cancel_requested
                    or self._close_requested
                    or self._boot_terminal_op is not None
                ):
                    raise VoiceRuntimeError(
                        "runtime_start_cancelled",
                        self._boot_cancel_reason
                        or (
                            "close_during_start"
                            if self._close_requested
                            else "start_cancelled"
                        ),
                        operation="start",
                        dispatched=True,
                    )
                self._started_at = time.monotonic()
                self._bridge_failed = False
                self._native_failure_code = None
                self._update_shared_locked()
                result: Dict[str, object] = {
                    "schema": RUNTIME_RESULT_SCHEMA,
                    "operation": "start",
                    "ok": True,
                    "state": "running",
                    "device_state": self._device_state,
                    "generation": self._generation,
                    "route_id": self._route_id,
                    "duplicate": False,
                    "cleanup_ok": True,
                    "device_adopted": self._device_adopted,
                    "bridge_adopted": self._bridge_adopted,
                    "device_transition": sanitized_transition,
                    "bridge_handshake": copy.deepcopy(handshake),
                    "bridge_native_mode": bridge.native_mode,
                    "token": self._token_dict(self._current_token),
                    "worker": {
                        "thread_name": WORKER_THREAD_NAME,
                        "single_owner": True,
                        "alive": True,
                        "clock_owner": (
                            "worker_executes_monotonic_wallclock_advance"
                            if self._auto_enabled
                            else "worker_executes_host_advance_commands"
                        ),
                        "auto_advance": bool(self._auto_enabled),
                        "auto_pcm_output": bool(self._auto_pcm_enabled),
                        "auto_tick_ms": self._auto_tick_ms,
                        "output_capacity": self._output_capacity,
                        "pcm_capacity_chunks": self._pcm_capacity,
                        "pcm_latency_limit_ms": self._pcm_latency_limit_ms,
                    },
                }
                self._start_result = copy.deepcopy(result)
                self._state = "running"
                self._enabled = True
                self._init_error = None
                self._init_done.set()
                self._cond.notify_all()
            return True
        except BaseException as exc:
            with self._cond:
                boot_op = self._boot_terminal_op
            summary = self._boot_cleanup()
            with self._cond:
                cleanup_error = None
                if boot_op == "close":
                    result = self._build_boot_terminal_result(
                        "close", summary
                    )
                    self._boot_terminal_results["close"] = copy.deepcopy(
                        result
                    )
                    self._close_result = copy.deepcopy(result)
                    self._state = "closed"
                    self._init_error = VoiceRuntimeError(
                        "runtime_closed",
                        "closed_during_start",
                        operation="start",
                        dispatched=True,
                    )
                    cleanup_error = self._init_error
                elif boot_op == "stop":
                    result = self._build_boot_terminal_result(
                        "stop", summary
                    )
                    self._boot_terminal_results["stop"] = copy.deepcopy(
                        result
                    )
                    self._stop_result = copy.deepcopy(result)
                    self._state = "stopped"
                    self._init_error = VoiceRuntimeError(
                        "runtime_stopped",
                        "stopped_during_start",
                        operation="start",
                        dispatched=True,
                    )
                    cleanup_error = self._init_error
                elif boot_op == "revoke":
                    result = self._build_boot_terminal_result(
                        "revoke", summary
                    )
                    self._boot_terminal_results["revoke"] = copy.deepcopy(
                        result
                    )
                    self._revoke_result = copy.deepcopy(result)
                    self._state = "revoked"
                    self._init_error = VoiceRuntimeError(
                        "runtime_revoked",
                        "revoked_during_start",
                        operation="start",
                        dispatched=True,
                    )
                    cleanup_error = self._init_error
                else:
                    self._state = "failed"
                    self._init_error = exc
                    cleanup_error = exc
                self._start_cleanup_summary = copy.deepcopy(summary)
                self._enabled = False
                self._started_at = None
                self._start_result = None
                self._counters["start_failures"] += 1
                if cleanup_error is not None:
                    self._record_error_locked(
                        _safe_error_code(cleanup_error)
                    )
                self._update_shared_locked()
                self._cond.notify_all()
                self._init_done.set()
            return False

    def _worker_loop(self) -> None:
        while True:
            do_poll = False
            wait_s = 0.0
            safety_action: Optional[
                Tuple[DeviceToken, DevicePlaybackHandle, str]
            ] = None
            with self._cond:
                if self._exit_flag:
                    break
                urgent_present = bool(self._urgent_queue)
                if not urgent_present:
                    safety_action = self._v16_take_auto_safety_action_locked()
                if safety_action is not None:
                    has_queued = False
                else:
                    has_queued = bool(
                        self._urgent_queue
                        or self._aux_queue
                        or self._event_queue
                        or self._normal_queue
                    )
                    if self._terminal_task_executed and not has_queued:
                        self._worker_exiting = True
                        break
                    do_poll = (
                        not urgent_present
                        and not self._bridge_failed
                        and self._state == "running"
                    )
                    if not has_queued:
                        wait_s = self._idle_poll_s
                        if (
                            self._auto_enabled
                            and self._auto_fault_code is None
                            and self._state == "running"
                            and self._device_state == "running"
                            and self._auto_next_deadline_s is not None
                        ):
                            now_phase_a, clock_error_a = self._v16_clock_read()
                            if now_phase_a is not None and clock_error_a is None:
                                next_deadline = self._auto_next_deadline_s
                                if next_deadline is not None:
                                    if self._auto_last_clock_s is not None and (
                                        now_phase_a < self._auto_last_clock_s
                                    ):
                                        wait_s = 0.0
                                    else:
                                        remaining_auto = (
                                            next_deadline - now_phase_a
                                        )
                                        if remaining_auto <= 0.0:
                                            wait_s = 0.0
                                        else:
                                            wait_s = min(
                                                wait_s, remaining_auto
                                            )
                            else:
                                wait_s = 0.0
                        if wait_s > 0.0:
                            self._counters["idle_waits"] += 1
                            self._cond.wait(wait_s)
                    else:
                        wait_s = 0.0
            if safety_action is not None:
                try:
                    self._v16_execute_auto_safety_action_worker(
                        safety_action
                    )
                except Exception as exc:
                    with self._cond:
                        self._record_error_locked(_safe_error_code(exc))
                        self._cond.notify_all()
                continue
            if do_poll:
                self._poll_bridge_nonblocking()
            auto_ready = False
            with self._cond:
                if self._exit_flag:
                    break
                if self._auto_enabled:
                    if self._auto_fault_code is None:
                        now_phase_b, clock_error_b = self._v16_clock_read()
                        if (
                            now_phase_b is None
                            or clock_error_b is not None
                        ):
                            self._v16_set_auto_fault_locked(
                                clock_error_b or "auto_clock_invalid",
                                "invalid_monotonic_clock_read",
                            )
                            self._v16_sync_state_locked()
                            auto_ready = False
                        elif (
                            self._auto_last_clock_s is not None
                            and now_phase_b < self._auto_last_clock_s
                        ):
                            self._v16_set_auto_fault_locked(
                                "auto_clock_regression",
                                "monotonic_clock_went_backwards",
                            )
                            self._v16_sync_state_locked()
                            auto_ready = False
                        else:
                            self._auto_last_clock_s = now_phase_b
                            self._v16_sync_state_locked(now_phase_b)
                            auto_ready, _auto_wait, _auto_deadline = (
                                self._v16_auto_prepare_locked(now_phase_b)
                            )
                    else:
                        self._v16_sync_state_locked()
                        auto_ready = False
                urgent_present = bool(self._urgent_queue)
                has_queued = bool(
                    self._urgent_queue
                    or self._aux_queue
                    or self._event_queue
                    or self._normal_queue
                )
                if self._terminal_task_executed and not has_queued:
                    self._worker_exiting = True
                    break
                if not has_queued and not auto_ready:
                    continue
                task, run_auto = self._pop_next_action_locked(
                    auto_ready=auto_ready
                )
                if task is None and not run_auto:
                    if self._terminal_task_executed and not has_queued:
                        self._worker_exiting = True
                        break
                    continue
            if run_auto:
                self._v16_execute_auto_tick_worker()
                self._v16_process_auto_safety_actions_worker()
            elif task is not None:
                self._run_task(task)
                self._v16_process_auto_safety_actions_worker()

    def _poll_bridge_nonblocking(self) -> None:
        with self._cond:
            if self._bridge_failed:
                return
            if self._state != "running":
                return
        bridge = self._bridge
        if bridge is None or bridge.closed or not bridge.started:
            return
        try:
            results = bridge.pump(wait_ms=0)
        except BaseException as exc:
            if isinstance(exc, DeviceEventBridgeError) and (
                exc.code in _BRIDGE_FAILURE_CODES
            ):
                self._handle_bridge_failure(exc)
            elif isinstance(exc, DeviceEventBridgeError):
                with self._cond:
                    self._record_error_locked(_safe_error_code(exc))
            else:
                self._handle_bridge_failure(exc)
            return
        if results:
            with self._cond:
                self._counters["bridge_poll_events"] += len(results)
                self._update_shared_locked()
                self._v16_observe_bridge_results_locked(results)
                self._cond.notify_all()

    def _run_task(self, task: RuntimeTask) -> None:
        try:
            result = self._execute_operation(task)
            self._v16_process_auto_safety_actions_worker()
        except Exception as exc:
            if isinstance(exc, DeviceEventBridgeError) and (
                exc.code in _BRIDGE_FAILURE_CODES
            ):
                self._handle_bridge_failure(exc)
            elif (
                not isinstance(exc, (DeviceVoiceError, DeviceEventBridgeError))
                and not isinstance(exc, VoiceRuntimeError)
                and task.operation == "native_event"
            ):
                # Unexpected bridge-side failure: fail closed at runtime level.
                self._handle_bridge_failure(exc)
            with self._cond:
                self._complete_task_locked(task, error=exc)
        else:
            with self._cond:
                self._complete_task_locked(task, result=result)

    def _execute_operation(self, task: RuntimeTask) -> object:
        op = task.operation
        args = task._args
        kw = task._kwargs
        device = self._device
        if op == "native_event":
            bridge = self._bridge
            if bridge is None:
                raise VoiceRuntimeError(
                    "runtime_bridge_missing", "native_event",
                    operation=op, task_id=task.task_id
                )
            raw = args[0] if args else {}
            bridge.inject_raw_event(raw)  # type: ignore[arg-type]
            results = bridge.pump(wait_ms=self._event_timeout_ms)
            return results
        if op == "push_input":
            return device.push_input(args[0], token=kw["token"])  # type: ignore[arg-type]
        if op == "advance_output":
            return device.advance_output(
                args[0],  # type: ignore[arg-type]
                token=kw["token"],  # type: ignore[arg-type]
                device_clock_ms=kw.get("device_clock_ms"),  # type: ignore[arg-type]
                clock_ms=kw.get("clock_ms"),  # type: ignore[arg-type]
            )
        if op == "finish_input":
            return device.finish_input(token=kw["token"])  # type: ignore[arg-type]
        if op == "drain_events":
            return device.drain_events(kw["token"])  # type: ignore[arg-type]
        if op == "cancel_input":
            return device.cancel_input(
                kw["token"],  # type: ignore[arg-type]
                reason=args[0] if args else "runtime_cancel_input",  # type: ignore[arg-type]
            )
        if op == "begin_input_turn":
            return device.begin_input_turn(
                args[0], token=kw["token"]  # type: ignore[arg-type]
            )
        if op == "set_voice_enabled":
            result = device.set_voice_enabled(
                args[0], token=kw["token"]  # type: ignore[arg-type]
            )
            if self._auto_enabled and args and args[0] is False:
                with self._cond:
                    if (
                        self._state == "running"
                        and self._device_state == "running"
                        and not self._bridge_failed
                        and self._current_token is not None
                        and self._current_handle is not None
                    ):
                        self._v16_request_safe_end_locked("voice_disabled")
            return result
        if op == "start_text_turn":
            turn_id = args[0] if args else None
            return device.start_text_turn(
                turn_id,  # type: ignore[arg-type]
                token=kw["token"],  # type: ignore[arg-type]
                arm_barge_in=bool(kw.get("arm_barge_in", False)),
            )
        if op == "append_text_segment":
            text = args[0]
            segment_id = args[1] if len(args) > 1 else None
            return device.append_text_segment(
                text, segment_id, handle=kw["handle"]  # type: ignore[arg-type]
            )
        if op == "end_text_input":
            return device.end_text_input(handle=kw["handle"])  # type: ignore[arg-type]
        if op == "interrupt_playback":
            if kw.get("_v15_no_handle_target"):
                return False
            return device.interrupt_playback(
                kw["token"],  # type: ignore[arg-type]
                args[0] if args else "runtime_interrupt",  # type: ignore[arg-type]
                handle=kw.get("handle"),  # type: ignore[arg-type]
            )
        if op == "cancel_playback":
            if kw.get("_v15_no_handle_target"):
                return False
            return device.cancel_playback(
                kw["token"],  # type: ignore[arg-type]
                args[0] if args else "runtime_cancel",  # type: ignore[arg-type]
                handle=kw.get("handle"),  # type: ignore[arg-type]
            )
        if op == "stop":
            return self._execute_stop(task)
        if op == "revoke":
            return self._execute_revoke(task)
        if op == "close":
            return self._execute_close(task)
        if op == "recover":
            return self._execute_recover(task)
        if op == "resubscribe_native":
            return self._execute_resubscribe_native(task)
        if op == "diagnostics":
            diag = self._build_full_diagnostics_worker()
            with self._cond:
                self._cached_diagnostics = copy.deepcopy(diag)
            return diag
        raise VoiceRuntimeError(
            "runtime_unknown_operation",
            "unknown_operation",
            operation=op,
            task_id=task.task_id,
        )

    def _execute_recover(self, task: RuntimeTask) -> Dict[str, object]:
        bridge = self._bridge
        if bridge is None:
            raise VoiceRuntimeError(
                "runtime_bridge_missing", "recover",
                operation="recover", task_id=task.task_id
            )
        route_id = task._kwargs.get("route_id")
        transition = bridge.recover(route_id=route_id)  # type: ignore[arg-type]
        with self._cond:
            self._bridge_failed = False
            self._native_failure_code = None
            self._counters["recoveries"] += 1
            self._update_shared_locked()
            self._clear_queues_locked(
                include_controls=False,
                code="stale_generation",
                detail="pending_before_recovery",
                counter_key="pending_rejected_recovery",
                preserve_ops=frozenset(),
                exclude_task=None,
            )
            result: Dict[str, object] = {
                "schema": RUNTIME_RESULT_SCHEMA,
                "operation": "recover",
                "ok": True,
                "state": self._device_state,
                "generation": self._generation,
                "route_id": self._route_id,
                "duplicate": False,
                "cleanup_ok": (
                    bool(transition.get("cleanup_ok", True))
                    if isinstance(transition, Mapping)
                    else bool(self._device_state == "running")
                ),
                "transition": _sanitize_transition(transition),
                "token": self._token_dict(self._current_token),
            }
            self._cond.notify_all()
            return result

    def _execute_resubscribe_native(
        self, task: RuntimeTask
    ) -> Dict[str, object]:
        bridge = self._bridge
        if bridge is None:
            raise VoiceRuntimeError(
                "runtime_bridge_missing", "resubscribe_native",
                operation="resubscribe_native", task_id=task.task_id
            )
        summary = bridge.resubscribe()
        with self._cond:
            self._bridge_failed = False
            self._native_failure_code = None
            self._counters["resubscribes"] += 1
            self._update_shared_locked()
            self._clear_queues_locked(
                include_controls=False,
                code="stale_generation",
                detail="pending_before_resubscribe",
                counter_key="pending_rejected_recovery",
                preserve_ops=frozenset(),
                exclude_task=None,
            )
            result: Dict[str, object] = {
                "schema": RUNTIME_RESULT_SCHEMA,
                "operation": "resubscribe_native",
                "ok": True,
                "state": self._device_state,
                "generation": self._generation,
                "route_id": self._route_id,
                "resubscribed": bool(summary.get("resubscribed", True)),
                "duplicate": False,
                "cleanup_ok": True,
                "bridge_handshake": copy.deepcopy(summary),
            }
            self._cond.notify_all()
            return result

    def _bridge_close_summary(self) -> Dict[str, object]:
        bridge = self._bridge
        if bridge is None:
            return {}
        if bridge.closed:
            diag = bridge.diagnostics()
            helper = diag.get("helper") if isinstance(diag, Mapping) else {}
            if not isinstance(helper, Mapping):
                helper = {}
            return {
                "closed": True,
                "cleanup_ok": bool(helper.get("cleanup_ok", True)),
                "cleanup_errors": int(helper.get("cleanup_errors", 0) or 0),
                "helper_exited": bool(helper.get("helper_exited", True)),
                "helper_exit_code": helper.get("helper_exit_code"),
                "helper_forced_kill": bool(
                    helper.get("helper_forced_kill", False)
                ),
                "pipes_closed": bool(helper.get("pipes_closed", True)),
                "duplicate": True,
            }
        try:
            return bridge.close()
        except BaseException as exc:
            return {
                "cleanup_ok": False,
                "cleanup_errors": 1,
                "error_code": _safe_error_code(exc),
            }

    def _execute_stop(self, task: RuntimeTask) -> Dict[str, object]:
        device = self._device
        device_transition: Optional[Dict[str, object]] = None
        device_error_code: Optional[str] = None
        token = None
        try:
            token = device.token
        except BaseException:
            token = None
        if token is not None and device.state in (
            "running", "interrupted", "error", "stopped"
        ):
            try:
                device_transition = _sanitize_transition(
                    device.stop(token)
                )  # type: ignore[assignment]
            except DeviceVoiceError as exc:
                device_error_code = _safe_error_code(exc)
                device_transition = _sanitize_transition(exc.transition)  # type: ignore[assignment]
            except BaseException as exc:
                device_error_code = _safe_error_code(exc)
        bridge_close = self._bridge_close_summary()
        bridge_cleanup_ok = bool(
            bridge_close.get(
                "cleanup_ok", not bool(bridge_close.get("cleanup_errors"))
            )
        )
        device_cleanup_ok = True
        if isinstance(device_transition, Mapping):
            device_cleanup_ok = bool(
                device_transition.get("cleanup_ok", True)
            )
        if device_error_code == "cleanup_failed":
            device_cleanup_ok = False
        cleanup_ok = (
            device_cleanup_ok
            and bridge_cleanup_ok
            and device_error_code != "cleanup_failed"
        )
        with self._cond:
            self._counters["stops"] += 1
            if not cleanup_ok:
                self._record_error_locked("stop_cleanup_failed")
            self._stopped_at = time.monotonic()
            if self._state == "stopping":
                self._state = "stopped"
            self._terminal_task_executed = True
            self._update_shared_locked()
            result: Dict[str, object] = {
                "schema": RUNTIME_RESULT_SCHEMA,
                "operation": "stop",
                "ok": True,
                "state": "stopped",
                "duplicate": False,
                "cleanup_ok": cleanup_ok,
                "device_error_code": device_error_code,
                "device_transition": copy.deepcopy(device_transition),
                "bridge_close": copy.deepcopy(bridge_close),
                "pending_rejected": self._terminal_pending_rejected["stop"],
                "worker_exited": False,
                "worker": {
                    "thread_name": WORKER_THREAD_NAME,
                    "single_owner": True,
                },
            }
            self._stop_result = copy.deepcopy(result)
            self._cond.notify_all()
            return result

    def _execute_revoke(self, task: RuntimeTask) -> Dict[str, object]:
        device = self._device
        reason = task._kwargs.get("reason", "host_revoked")
        device_transition: Optional[Dict[str, object]] = None
        device_error_code: Optional[str] = None
        try:
            device_transition = _sanitize_transition(
                device.revoke(str(reason))
            )  # type: ignore[assignment]
        except DeviceVoiceError as exc:
            device_error_code = _safe_error_code(exc)
            device_transition = _sanitize_transition(exc.transition)  # type: ignore[assignment]
        except BaseException as exc:
            device_error_code = _safe_error_code(exc)
        bridge_close = self._bridge_close_summary()
        bridge_cleanup_ok = bool(
            bridge_close.get(
                "cleanup_ok", not bool(bridge_close.get("cleanup_errors"))
            )
        )
        device_cleanup_ok = True
        if isinstance(device_transition, Mapping):
            device_cleanup_ok = bool(
                device_transition.get("cleanup_ok", True)
            )
        if device_error_code == "cleanup_failed":
            device_cleanup_ok = False
        cleanup_ok = (
            device_cleanup_ok
            and bridge_cleanup_ok
            and device_error_code != "cleanup_failed"
        )
        with self._cond:
            self._counters["revokes"] += 1
            if not cleanup_ok:
                self._record_error_locked("revoke_cleanup_failed")
            self._stopped_at = time.monotonic()
            if self._state == "revoking":
                self._state = "revoked"
            self._terminal_task_executed = True
            self._update_shared_locked()
            result: Dict[str, object] = {
                "schema": RUNTIME_RESULT_SCHEMA,
                "operation": "revoke",
                "ok": True,
                "state": "revoked",
                "duplicate": False,
                "cleanup_ok": cleanup_ok,
                "device_error_code": device_error_code,
                "device_transition": copy.deepcopy(device_transition),
                "bridge_close": copy.deepcopy(bridge_close),
                "pending_rejected": self._terminal_pending_rejected["revoke"],
                "worker_exited": False,
                "worker": {
                    "thread_name": WORKER_THREAD_NAME,
                    "single_owner": True,
                },
            }
            self._revoke_result = copy.deepcopy(result)
            self._cond.notify_all()
            return result

    def _execute_close(self, task: RuntimeTask) -> Dict[str, object]:
        device = self._device
        device_transition: Optional[Dict[str, object]] = None
        device_error_code: Optional[str] = None
        try:
            device_transition = _sanitize_transition(
                device.close()
            )  # type: ignore[assignment]
        except DeviceVoiceError as exc:
            device_error_code = _safe_error_code(exc)
            device_transition = _sanitize_transition(exc.transition)  # type: ignore[assignment]
        except BaseException as exc:
            device_error_code = _safe_error_code(exc)
        bridge_close = self._bridge_close_summary()
        bridge_cleanup_ok = bool(
            bridge_close.get(
                "cleanup_ok", not bool(bridge_close.get("cleanup_errors"))
            )
        )
        device_cleanup_ok = True
        if isinstance(device_transition, Mapping):
            device_cleanup_ok = bool(
                device_transition.get("cleanup_ok", True)
            )
        if device_error_code == "cleanup_failed":
            device_cleanup_ok = False
        cleanup_ok = (
            device_cleanup_ok
            and bridge_cleanup_ok
            and device_error_code != "cleanup_failed"
        )
        with self._cond:
            self._counters["closes"] += 1
            if not cleanup_ok:
                self._record_error_locked("close_cleanup_failed")
            self._stopped_at = time.monotonic()
            self._state = "closed"
            self._enabled = False
            self._exit_flag = True
            self._update_shared_locked()
            result: Dict[str, object] = {
                "schema": RUNTIME_RESULT_SCHEMA,
                "operation": "close",
                "ok": True,
                "closed": True,
                "state": "closed",
                "duplicate": False,
                "cleanup_ok": cleanup_ok,
                "device_error_code": device_error_code,
                "device_transition": copy.deepcopy(device_transition),
                "bridge_close": copy.deepcopy(bridge_close),
                "pending_rejected": self._terminal_pending_rejected["close"],
                "worker_exited": False,
                "worker": {
                    "thread_name": WORKER_THREAD_NAME,
                    "single_owner": True,
                    "clock_owner": (
                        "worker_executes_monotonic_wallclock_advance"
                        if self._auto_enabled
                        else "worker_executes_host_advance_commands"
                    ),
                },
            }
            self._close_result = copy.deepcopy(result)
            self._cond.notify_all()
            return result

    def _worker_crash(self, exc: BaseException) -> None:
        crash_detail = "worker_base_exception_" + type(exc).__name__[:32]
        with self._cond:
            self._counters["worker_crash"] += 1
            self._record_error_locked(_safe_error_code(exc))
            self._state = "failed"
            self._enabled = False
            self._worker_exiting = True
            task = self._in_flight_task
            if task is not None and not task._done_event.is_set():
                crash_error = VoiceRuntimeError(
                    "runtime_worker_crashed",
                    crash_detail,
                    operation=task.operation,
                    task_id=task.task_id,
                    dispatched=task._dispatched,
                )
                self._complete_task_locked(task, error=crash_error)
            self._clear_queues_locked(
                include_controls=True,
                code="runtime_worker_exited",
                detail="worker_crash_pending_cleared",
                counter_key="worker_crash_pending_cleared",
                preserve_ops=frozenset(),
                exclude_task=None,
            )
            self._update_shared_locked()
            self._pcm_tick_capture = None
            self._v17_clear_pcm_locked("worker_crash")
            self._v17_release_pcm_consumer_locked("worker_crash")
            self._cond.notify_all()
        self._v17_detach_pcm_observer()
        try:
            if self._bridge is not None and not self._bridge.closed:
                self._bridge.close()
        except BaseException:
            pass
        try:
            if self._device is not None and not self._device.closed:
                self._device.close()
        except BaseException:
            pass

    def _worker_finalize(self, *, initialized: bool) -> None:
        try:
            self._v17_detach_pcm_observer()
            # Reject anything still queued (including if init failed before loop).
            with self._cond:
                self._pcm_tick_capture = None
                self._v17_clear_pcm_locked("worker_finalize")
                self._v17_release_pcm_consumer_locked("worker_finalize")
                if self._init_error is not None:
                    self._init_done.set()
                if not self._worker_exited:
                    self._clear_queues_locked(
                        include_controls=True,
                        code="runtime_worker_exited",
                        detail="worker_exited_pending_cleared",
                        counter_key="worker_exited_pending_cleared",
                        preserve_ops=frozenset(),
                        exclude_task=None,
                    )
                    self._worker_exited = True
            try:
                final_diag = self._build_full_diagnostics_worker()
            except BaseException:
                final_diag = None
            with self._cond:
                if final_diag is not None:
                    self._cached_diagnostics = copy.deepcopy(final_diag)
                elif self._cached_diagnostics is None:
                    self._cached_diagnostics = (
                        self._compose_diagnostics_locked(None, None)
                    )
                self._worker_exiting = True
                self._enabled = False
                if self._state not in (
                    "closed", "stopped", "revoked", "failed"
                ):
                    self._state = "failed"
                if self._owns_resources and self._state in (
                    "closed", "failed"
                ):
                    self._release_ownership()
                stored_results: List[Dict[str, object]] = []
                for stored in (
                    self._close_result,
                    self._stop_result,
                    self._revoke_result,
                ):
                    if isinstance(stored, dict):
                        stored_results.append(stored)
                for stored in self._boot_terminal_results.values():
                    if isinstance(stored, dict):
                        stored_results.append(stored)
                for stored in stored_results:
                    stored["worker_exited"] = True
                    worker_info = stored.get("worker")
                    if isinstance(worker_info, dict):
                        worker_info["exited"] = True
                        worker_info["alive"] = False
                self._update_shared_locked()
                self._worker_done.set()
                self._init_done.set()
                self._cond.notify_all()
        except BaseException:
            with self._cond:
                self._state = "failed"
                self._worker_exited = True
                self._worker_exiting = True
                self._enabled = False
                if self._owns_resources:
                    self._release_ownership()
                self._worker_done.set()
                self._init_done.set()
                self._cond.notify_all()

    # ------------------------------------------------------------------ diagnostics helpers
    def _v16_auto_diagnostics_locked(self) -> Dict[str, object]:
        state = self._v16_auto_state_locked()
        return {
            "schema": AUTO_DIAGNOSTICS_SCHEMA,
            "enabled": bool(self._auto_enabled),
            "state": state,
            "active": state == "running",
            "manual_advance_allowed": not self._auto_enabled,
            "resume_required": self._auto_fault_code is not None,
            "fault_code": self._auto_fault_code,
            "fault_detail": self._auto_fault_detail,
            "last_fault": (
                copy.deepcopy(self._auto_last_fault)
                if self._auto_last_fault is not None
                else None
            ),
            "tick_ms": self._auto_tick_ms,
            "max_catchup_ticks": self._auto_max_catchup_ticks,
            "long_pause_ms": int(round(self._auto_long_pause_s * 1000)),
            "clock_source": (
                "injected_monotonic_fn"
                if self._monotonic_injected
                else "time.monotonic"
            ),
            "baseline_monotonic_s": (
                round(self._auto_baseline_s, 6)
                if self._auto_baseline_s is not None
                else None
            ),
            "next_deadline_monotonic_s": (
                round(self._auto_next_deadline_s, 6)
                if self._auto_next_deadline_s is not None
                else None
            ),
            "last_clock_monotonic_s": (
                round(self._auto_last_clock_s, 6)
                if self._auto_last_clock_s is not None
                else None
            ),
            "last_tick_monotonic_s": (
                round(self._auto_last_tick_s, 6)
                if self._auto_last_tick_s is not None
                else None
            ),
            "last_generation": self._auto_last_generation,
            "last_device_clock_ms": self._auto_last_device_clock_ms,
            "last_baseline_reason": self._auto_last_baseline_reason,
            "last_lateness_s": round(self._auto_last_lateness_s, 6),
            "max_lateness_s": round(self._auto_max_lateness_s, 6),
            "output_backpressure": bool(self._auto_output_backpressure),
            "ticks_executed": self._counters["auto_ticks_executed"],
            "catchup_ticks": self._counters["auto_catchup_ticks"],
            "resync_skipped_ticks": self._counters[
                "auto_resync_skipped_ticks"
            ],
            "backpressure_skipped_ticks": self._counters[
                "auto_backpressure_skipped_ticks"
            ],
            "tick_errors": self._counters["auto_tick_errors"],
            "baseline_resets": self._counters["auto_baseline_resets"],
            "generation_resets": self._counters[
                "auto_generation_resets"
            ],
            "playback_resets": self._counters["auto_playback_resets"],
            "clock_faults": self._counters["auto_clock_faults"],
            "faults": self._counters["auto_faults"],
            "manual_advance_rejected": self._counters[
                "manual_advance_rejected"
            ],
        }

    def _v16_output_diagnostics_locked(self) -> Dict[str, object]:
        current = len(self._output_queue)
        critical_current = sum(
            1 for item in self._output_queue if bool(item.get("critical"))
        )
        normal_current = current - critical_current
        dropped_total = (
            self._counters["output_dropped_oldest"]
            + self._counters["output_dropped_incoming"]
            + self._counters["output_critical_evicted"]
            + self._counters["output_stale_dropped"]
        )
        return {
            "schema": OUTPUT_DIAGNOSTICS_SCHEMA,
            "enabled": bool(self._auto_enabled),
            "item_schema": OUTPUT_ITEM_SCHEMA,
            "policy": {
                "overflow": (
                    "drop_oldest_normal_evict_normal_for_critical; "
                    "all-critical-full pauses auto backpressure; "
                    "critical hard-overflow explicit fail-closed"
                ),
                "raw_content_stored": False,
                "critical_preserved": True,
                "stale_normal_invalidated_on_generation_cancel_revoke_close": True,
                "manual_advance_forbidden_in_auto_mode": bool(
                    self._auto_enabled
                ),
                "explicit_consume_api": "poll_output(timeout_ms,max_items)",
            },
            "queue": {
                "capacity": self._output_capacity,
                "current": current,
                "normal_current": normal_current,
                "critical_current": critical_current,
                "peak": self._output_peak,
                "watermark": self._output_peak,
                "utilization": round(
                    current / float(self._output_capacity), 6
                ),
            },
            "emitted": self._counters["output_items_emitted"],
            "consumed": self._counters["output_items_consumed"],
            "dropped_total": dropped_total,
            "dropped_oldest_normal": self._counters[
                "output_dropped_oldest"
            ],
            "dropped_incoming_normal": self._counters[
                "output_dropped_incoming"
            ],
            "evicted_normal_for_critical": self._counters[
                "output_evicted_normal_for_critical"
            ],
            "stale_dropped": self._counters["output_stale_dropped"],
            "critical_evicted": self._counters[
                "output_critical_evicted"
            ],
            "faults": self._counters["output_faults"],
            "last_seq": self._output_seq,
            "receipts": {
                "identity": "(generation, playback_id)",
                "states": ["pending", "delivered", "dropped"],
                "ledger_capacity": self._output_receipt_ledger_capacity,
                "tracked": len(self._output_receipt_ledger),
                "pending": sum(
                    1
                    for state in self._output_receipt_ledger.values()
                    if state == "pending"
                ),
                "delivered": sum(
                    1
                    for state in self._output_receipt_ledger.values()
                    if state == "delivered"
                ),
                "dropped": sum(
                    1
                    for state in self._output_receipt_ledger.values()
                    if state == "dropped"
                ),
                "preserved_total": self._counters[
                    "output_receipts_preserved"
                ],
                "delivered_total": self._counters[
                    "output_receipts_delivered"
                ],
                "dropped_overflow_total": self._counters[
                    "output_critical_receipts_dropped"
                ],
                "deduplicated_total": self._counters[
                    "output_receipts_deduplicated"
                ],
            },
        }

    def _compose_diagnostics_locked(
        self,
        device_diag: Optional[Mapping[str, object]],
        bridge_diag: Optional[Mapping[str, object]],
    ) -> Dict[str, object]:
        thread = self._worker_thread
        worker_alive = bool(
            thread is not None and thread.is_alive() and not self._worker_exited
        )
        queue_depth = len(self._event_queue) + len(self._normal_queue)
        bridge = self._bridge
        return {
            "schema": RUNTIME_DIAGNOSTICS_SCHEMA,
            "default_enabled": DEFAULT_DEVICE_VOICE_RUNTIME_ENABLED,
            "enabled": self._enabled and self._state == "running",
            "state": self._state,
            "worker": {
                "thread_name": WORKER_THREAD_NAME,
                "single_owner": True,
                "alive": worker_alive,
                "exited": self._worker_exited,
                "daemon": bool(thread is not None and thread.daemon),
                "clock_owner": (
                    "worker_executes_monotonic_wallclock_advance"
                    if self._auto_enabled
                    else "worker_executes_host_advance_commands"
                ),
                "idle_poll_ms": self._idle_poll_ms,
                "busy_wait": False,
            },
            "config": {
                "max_pending_commands": self._max_pending_commands,
                "max_control_pending": self._max_control_pending,
                "idle_poll_ms": self._idle_poll_ms,
                "event_timeout_ms": self._event_timeout_ms,
                "event_burst_limit": self._event_burst_limit,
                "max_recent_tasks": self._max_recent_tasks,
                "max_recent_errors": self._max_recent_errors,
                "max_output_pending": self._output_capacity,
                "auto_advance": bool(self._auto_enabled),
                "auto_pcm_output": bool(self._auto_pcm_enabled),
                "max_pcm_pending": self._pcm_capacity,
                "max_pcm_latency_ms": self._pcm_latency_limit_ms,
                "auto_tick_ms": self._auto_tick_ms,
                "auto_max_catchup_ticks": self._auto_max_catchup_ticks,
                "auto_long_pause_ms": int(
                    round(self._auto_long_pause_s * 1000)
                ),
                "auto_clock_source": (
                    "injected_monotonic_fn"
                    if self._monotonic_injected
                    else "time.monotonic"
                ),
                "native_mode": bridge.native_mode if bridge is not None else None,
                "helper_configured": True,
                "raw_content_stored_in_diagnostics": False,
            },
            "policy": {
                "control_order": [
                    "urgent:close", "urgent:revoke", "urgent:stop",
                    "aux_fifo:diagnostics/recover/resubscribe_native",
                ],
                "urgent_channel_bounded": True,
                "aux_control_capacity": self._max_control_pending,
                "aux_controls_fifo": True,
                "diagnostics_coalesce_queued": True,
                "recover_resubscribe_single_in_progress": True,
                "fair_scheduler": "event_burst_then_aux_normal_round_robin_yield",
                "event_priority_over_normal": True,
                "fairness_event_burst_limit": self._event_burst_limit,
                "completion_unit": "one_worker_task_atomic",
                "event_order_boundary": (
                    "urgent lifecycle controls > native events (bounded burst) "
                    "> aux controls/normal (alternating yield); in-flight task "
                    "completes atomically before next boundary"
                ),
                "cross_process_token_reconstruction": False,
                "auto_resume_playback": False,
                "manual_advance_allowed": not self._auto_enabled,
                "drive_mode": (
                    "monotonic_wallclock_auto_advance"
                    if self._auto_enabled
                    else "manual_host_advance"
                ),
                "auto_priority": (
                    "urgent controls > native events (bounded burst) > "
                    "aux controls/normal commands/auto advance fair rotation; "
                    "bridge poll before auto tick"
                ),
                "auto_fairness_lanes": ["aux", "normal", "auto"],
                "auto_output_overflow": (
                    "drop_oldest_normal; evict normal for critical; "
                    "pause auto when all-critical full"
                ),
                "auto_no_burst_catchup": True,
                "pcm_output_offline_only": True,
                "pcm_output_hardware_playback": False,
                "pcm_output_single_consumer": True,
                "pcm_output_overflow": "drop_oldest_bounded",
                "pcm_output_raw_content_stored": False,
            },
            "queue": {
                "capacity": self._max_pending_commands,
                "normal_current": len(self._normal_queue),
                "event_current": len(self._event_queue),
                "current": queue_depth,
                "peak": max(self._queue_peak, queue_depth),
                "controls_current": (
                    len(self._urgent_queue) + len(self._aux_queue)
                ),
                "aux_controls_current": len(self._aux_queue),
                "urgent_controls_current": len(self._urgent_queue),
                "controls_peak": self._control_peak,
                "aux_control_capacity": self._max_control_pending,
                "in_flight": (
                    self._in_flight_task.operation
                    if self._in_flight_task is not None
                    else None
                ),
                "event_streak": self._event_streak,
                "yield_last": self._yield_last,
            },
            "snapshot": {
                "device_state": self._device_state,
                "generation": self._generation,
                "route_id": self._route_id,
                "device_failure_code": self._device_failure_code,
                "native_failure_code": self._native_failure_code,
                "bridge_failed": self._bridge_failed,
                "has_token": self._current_token is not None,
                "token_state": self._token_dict(self._current_token),
                "has_handle": self._current_handle is not None,
                "active_handle": self._active_handle,
                "current_mouth": self._current_mouth,
                "buffered_samples": self._buffered_samples,
                "voice_enabled": self._voice_enabled,
                "device_revoked": self._device_revoked,
                "device_closed": self._device_closed,
            },
            "counters": dict(self._counters),
            "recent_tasks": [dict(item) for item in self._recent_tasks],
            "recent_errors": list(self._recent_errors),
            "auto": self._v16_auto_diagnostics_locked(),
            "output": self._v16_output_diagnostics_locked(),
            "pcm": self._v17_pcm_diagnostics_locked(),
            "pending_rejected": dict(self._terminal_pending_rejected),
            "device": (
                copy.deepcopy(dict(device_diag))
                if isinstance(device_diag, Mapping)
                else None
            ),
            "bridge": (
                copy.deepcopy(dict(bridge_diag))
                if isinstance(bridge_diag, Mapping)
                else None
            ),
        }

    def _build_full_diagnostics_worker(self) -> Dict[str, object]:
        device_diag = self._device.diagnostics()
        bridge_diag = (
            self._bridge.diagnostics()
            if self._bridge is not None
            else None
        )
        with self._cond:
            return self._compose_diagnostics_locked(device_diag, bridge_diag)

    def _build_full_diagnostics_now(self) -> Dict[str, object]:
        try:
            device_diag = self._device.diagnostics()
        except Exception:
            device_diag = None
        try:
            bridge_diag = (
                self._bridge.diagnostics()
                if self._bridge is not None
                else None
            )
        except Exception:
            bridge_diag = None
        with self._cond:
            return self._compose_diagnostics_locked(
                device_diag, bridge_diag
            )

    def __enter__(self) -> "DeviceVoiceRuntime":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        try:
            self.close(timeout_ms=5000)
        except Exception:
            pass


__all__ = [
    "DEFAULT_DEVICE_VOICE_RUNTIME_ENABLED",
    "DEFAULT_EVENT_BURST_LIMIT",
    "DEFAULT_EVENT_TIMEOUT_MS",
    "DEFAULT_IDLE_POLL_MS",
    "DEFAULT_MAX_PENDING_COMMANDS",
    "RUNTIME_DIAGNOSTICS_SCHEMA",
    "RUNTIME_RESULT_SCHEMA",
    "RUNTIME_TASK_SCHEMA",
    "RuntimeTask",
    "VoiceRuntimeError",
    "DeviceVoiceRuntime",
]
