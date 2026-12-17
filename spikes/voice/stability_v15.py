#!/usr/bin/env python3
"""V15 offline monotonic wall-clock stability CLI/API.

Drives the single-owner V15 DeviceVoiceRuntime with real V13 synthetic audio
progress and intermittent Swift-normalized offline native notifications
(route change, same-name reconnect, AVAudioEngine configuration rebuild and
interrupt/resume pair) on a real ``time.monotonic`` schedule.  It records
actual UTC start/end, monotonic elapsed time, CPU/RSS/FD/thread resources,
queue peaks, progress, receipts, errors and cleanup, plus explicit pass
conditions.  No live listener, hardware, device enumeration, network,
credential or permission is used; only the compiled Swift offline helper is
driven through its bounded async stream.  The report is sanitized (no paths,
raw audio, credentials or raw native event names).

Only a short wall-clock smoke run is executed during development; the 1800 s
run is left for independent local verification.  This CLI never claims the
long run has already been performed.
"""

from __future__ import annotations

import argparse
from collections import deque
import json
import math
import os
from pathlib import Path
import resource
import sys
import threading
import time
from typing import Deque, Dict, List, Optional, Sequence, Tuple

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DEVICE_EVENT_RAW_SCHEMA,
)
from device_voice import DeviceVoiceSession
from device_voice_runtime import (
    WORKER_THREAD_NAME,
    DeviceVoiceRuntime,
    _safe_error_code,
)
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from stability_v11 import (
    BoundedNullAsrTransport,
    BoundedSyntheticTransport,
    STABILITY_INPUT_AMP,
    _utc_now_iso,
)
from streaming_asr import AsrConfig


V15_STABILITY_SCHEMA = "v15.voice-runtime-stability-report.v1"
_EXPECTED_CONSUMING_KINDS = frozenset(
    {
        "route_changed",
        "same_name_reconnect",
        "configuration_changed",
        "system_interrupt",
        "device_lost",
        "stream_disconnected",
        "format_changed",
        "format_unsupported",
    }
)


def _maxrss_kib() -> float:
    raw = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return raw / 1024.0 if sys.platform == "darwin" else raw


def _open_fd_count() -> Optional[int]:
    try:
        return len(os.listdir("/dev/fd"))
    except Exception:
        return None


def _strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _resolve_cycle_seconds(
    seconds: float, cycle_seconds: Optional[float]
) -> float:
    if cycle_seconds is None:
        if seconds >= 60.0:
            return 12.0
        return max(0.05, min(1.0, seconds / 8.0))
    if (
        not isinstance(cycle_seconds, (int, float))
        or isinstance(cycle_seconds, bool)
        or not math.isfinite(float(cycle_seconds))
        or float(cycle_seconds) <= 0.0
    ):
        raise ValueError("cycle_seconds must be a positive finite number")
    return float(cycle_seconds)


def _raw(**fields: object) -> Dict[str, object]:
    result: Dict[str, object] = {"schema": DEVICE_EVENT_RAW_SCHEMA}
    result.update(fields)
    return result


def _receipt_consumed(result: object) -> int:
    if not isinstance(result, dict):
        return 0
    transition = result.get("transition")
    if not isinstance(transition, dict):
        return 0
    receipt = transition.get("terminal_receipt")
    if not isinstance(receipt, dict):
        return 0
    consumed = receipt.get("consumed_frames")
    return int(consumed) if isinstance(consumed, int) else 0


def run_v15_stability(
    *,
    seconds: float,
    cycle_seconds: Optional[float] = None,
    tick_ms: int = 20,
    helper_path: Optional[str] = None,
    source_seed: int = 15,
    max_pending_commands: int = 16,
    idle_poll_ms: int = 10,
    max_cpu_ratio: float = 0.8,
    max_rss_delta_kib: float = 64.0 * 1024.0,
) -> Dict[str, object]:
    """Run a real monotonic wall-clock V15 runtime stability session."""

    if (
        not isinstance(seconds, (int, float))
        or isinstance(seconds, bool)
        or not math.isfinite(float(seconds))
        or float(seconds) <= 0.0
    ):
        raise ValueError("seconds must be a positive finite number")
    seconds = float(seconds)
    resolved_cycle = _resolve_cycle_seconds(seconds, cycle_seconds)
    if not _strict_int(tick_ms) or tick_ms <= 0 or tick_ms > 500:
        raise ValueError("tick_ms must be an integer in [1, 500]")
    if not _strict_int(max_pending_commands) or max_pending_commands <= 0:
        raise ValueError("max_pending_commands must be a positive integer")
    if not _strict_int(idle_poll_ms) or idle_poll_ms <= 0 or idle_poll_ms > 500:
        raise ValueError("idle_poll_ms must be an integer in [1, 500]")
    if not _strict_int(source_seed):
        raise ValueError("source_seed must be an integer")
    if (
        not isinstance(max_cpu_ratio, (int, float))
        or isinstance(max_cpu_ratio, bool)
        or not math.isfinite(float(max_cpu_ratio))
        or not (0.0 < float(max_cpu_ratio) <= 1.0)
    ):
        raise ValueError("max_cpu_ratio must be in (0, 1]")
    if (
        not isinstance(max_rss_delta_kib, (int, float))
        or isinstance(max_rss_delta_kib, bool)
        or not math.isfinite(float(max_rss_delta_kib))
        or float(max_rss_delta_kib) <= 0.0
    ):
        raise ValueError("max_rss_delta_kib must be positive")

    path = (
        Path(helper_path)
        if helper_path is not None
        else DEFAULT_DEVICE_EVENT_HELPER_PATH
    )
    source = synthetic_voice_pcm(
        16000,
        sample_rate=16000,
        seed=source_seed,
        amp=STABILITY_INPUT_AMP,
        env_hz=(2.3, 4.7),
    )
    source_len = len(source)
    options = {
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "input_clock_ppm": 0,
        "startup_fill_samples": 320,
        "max_queue_samples": 640,
        "max_events": 128,
        "max_lipsync_history": 64,
        "max_segment_receipts": 32,
        "max_turn_receipts": 8,
        "max_asr_results": 8,
    }
    device = DeviceVoiceSession(
        device_id="v15-stability-device",
        session_id="v15-stability-session",
        scope_id="v15-stability-scope",
        tts_transport_factory=lambda: BoundedSyntheticTransport(
            chunk_ms=10, segment_ms=200
        ),
        asr_transport_factory=lambda: BoundedNullAsrTransport(),
        session_options=options,
    )
    runtime = DeviceVoiceRuntime(
        device,
        helper_path=path,
        max_pending_commands=max_pending_commands,
        idle_poll_ms=idle_poll_ms,
        event_timeout_ms=1500,
        event_burst_limit=8,
    )

    errors: Deque[Dict[str, object]] = deque(maxlen=16)
    normalized_kinds: Dict[str, int] = {}
    origins: Dict[str, int] = {}
    tick_seconds = tick_ms / 1000.0
    advance_ms = max(1, tick_ms // 2)
    push_bytes_per_tick = advance_ms * 32
    next_tick = 0.0
    next_action = 0.0
    loop_start = 0.0
    started_utc = _utc_now_iso()
    started_wall = time.monotonic()
    start_cpu = resource.getrusage(resource.RUSAGE_SELF)
    start_maxrss = _maxrss_kib()
    start_fd = _open_fd_count()
    start_thread_count = len(threading.enumerate())
    close_result: Dict[str, object] = {}
    close_error: Optional[str] = None
    start_error: Optional[str] = None
    native_sequence = 0
    cycle_index = 0
    cycle_actions = 0
    native_notifications = 0
    max_progress_gap_s: Optional[float] = None
    max_notification_gap_s: Optional[float] = None
    last_progress_at: Optional[float] = None
    last_notification_at: Optional[float] = None
    native_applied = 0
    native_held = 0
    native_suppressed = 0
    native_rejected = 0
    action_receipts_consuming = 0
    action_receipt_zero = 0
    action_receipt_consumed_total = 0
    action_receipt_min_consumed: Optional[int] = None
    ticks = 0
    processed_output_events = 0
    advance_calls = 0
    advance_ms_total = 0
    push_accepted_total = 0
    push_calls = 0
    turn_seq = 0
    loop_elapsed = 0.0
    try:
        runtime.start(timeout_ms=5000)
        loop_start = time.monotonic()
        last_progress_at = loop_start
        next_tick = loop_start
        next_action = loop_start + resolved_cycle

        def record_error(
            stage: str, operation: str, exc: BaseException
        ) -> None:
            errors.append(
                {
                    "stage": stage,
                    "operation": operation[:48],
                    "error_type": type(exc).__name__[:64],
                    "error_code": _safe_error_code(exc),
                }
            )

        def do_push(data: bytes) -> int:
            nonlocal push_accepted_total, push_calls
            accepted = int(
                runtime.push_input(data, timeout_ms=2000)
            )
            push_calls += 1
            push_accepted_total += accepted
            return accepted

        def do_advance(ms: int) -> List[object]:
            nonlocal advance_calls, advance_ms_total
            result = runtime.advance_output(ms, timeout_ms=2000)
            advance_calls += 1
            advance_ms_total += ms
            return list(result)

        source_pos_holder = [0]

        def next_bytes(nbytes: int) -> bytes:
            chunk = bytearray()
            remaining = nbytes
            while remaining > 0:
                take = min(remaining, source_len - source_pos_holder[0])
                start = source_pos_holder[0]
                chunk.extend(source[start:start + take])
                source_pos_holder[0] = (start + take) % source_len
                remaining -= take
            return bytes(chunk)

        def next_chunk() -> bytes:
            return next_bytes(push_bytes_per_tick)

        def start_active_turn() -> None:
            nonlocal turn_seq
            if runtime.device_state != "running":
                return
            if runtime.current_handle is not None:
                return
            turn_seq += 1
            handle = runtime.start_text_turn(
                "v15-s%d" % turn_seq, timeout_ms=2000
            )
            runtime.append_text_segment(
                "SYNTH_V15_STABILITY",
                "seg-%d" % turn_seq,
                timeout_ms=2000,
            )
            runtime.end_text_input(handle=handle, timeout_ms=2000)

        def ensure_playback_ready() -> bool:
            if runtime.device_state != "running":
                return False
            if runtime.current_handle is None:
                start_active_turn()
                if runtime.current_handle is None:
                    return False
                # 320 samples (20 ms at 16 kHz mono PCM16LE) satisfies the
                # configured startup fill and makes the two 10 ms advances
                # consume real source frames before a native notification.
                do_push(next_bytes(640))
                do_advance(10)
                if runtime.current_mouth <= 0.0 and runtime.current_handle is not None:
                    do_advance(10)
            elif runtime.current_mouth <= 0.0:
                do_advance(10)
            return runtime.current_handle is not None

        def send_raw(fields: Dict[str, object]) -> List[Dict[str, object]]:
            nonlocal native_sequence, native_notifications
            nonlocal native_applied, native_held, native_suppressed
            nonlocal native_rejected
            nonlocal action_receipts_consuming, action_receipt_zero
            nonlocal action_receipt_consumed_total, action_receipt_min_consumed
            nonlocal max_notification_gap_s, last_notification_at
            native_sequence += 1
            payload = dict(fields)
            payload.setdefault("sequence", native_sequence)
            payload.setdefault("observedMs", native_sequence * 10)
            results = runtime.native_event(
                _raw(**payload), timeout_ms=3000
            )
            notify_at = time.monotonic()
            gap_start = (
                last_notification_at
                if last_notification_at is not None
                else loop_start
            )
            notify_gap = max(0.0, notify_at - gap_start)
            if (
                max_notification_gap_s is None
                or notify_gap > max_notification_gap_s
            ):
                max_notification_gap_s = notify_gap
            last_notification_at = notify_at
            native_notifications += 1
            if not results:
                errors.append(
                    {
                        "stage": "native_event",
                        "operation": "native_event",
                        "error_type": "EmptyEventResult",
                        "error_code": "empty_native_result",
                    }
                )
            for item in results:
                kind = str(item.get("kind"))
                outcome = str(item.get("outcome"))
                if outcome in ("applied", "held"):
                    native_applied += 1
                    if outcome == "held":
                        native_held += 1
                elif outcome == "suppressed":
                    native_suppressed += 1
                else:
                    native_rejected += 1
                if outcome in ("applied", "held"):
                    normalized_kinds[kind] = (
                        normalized_kinds.get(kind, 0) + 1
                    )
                origin = item.get("origin")
                if isinstance(origin, str):
                    origins[origin] = origins.get(origin, 0) + 1
                consumed = _receipt_consumed(item)
                if consumed > 0:
                    action_receipts_consuming += 1
                    action_receipt_consumed_total += consumed
                    if (
                        action_receipt_min_consumed is None
                        or consumed < action_receipt_min_consumed
                    ):
                        action_receipt_min_consumed = consumed
                elif (
                    kind in _EXPECTED_CONSUMING_KINDS
                    and outcome in ("applied", "held")
                ):
                    action_receipt_zero += 1
            return results

        def cycle_action() -> None:
            nonlocal cycle_index, cycle_actions
            cycle_actions += 1
            current = cycle_index
            cycle_index += 1
            name = "Synthetic V15 Route %d" % current
            if ensure_playback_ready():
                send_raw(
                    {
                        "source": "coreaudio",
                        "kind": "property_changed",
                        "selector": "default_output",
                        "deviceUID": "synthetic-v15-%d-a" % current,
                        "deviceName": name,
                        "alive": True,
                        "streamActive": True,
                    }
                )
            if ensure_playback_ready():
                send_raw(
                    {
                        "source": "coreaudio",
                        "kind": "property_changed",
                        "selector": "default_output",
                        "deviceUID": "synthetic-v15-%d-b" % current,
                        "deviceName": name,
                        "alive": True,
                        "streamActive": True,
                    }
                )
            if ensure_playback_ready():
                send_raw(
                    {
                        "source": "av_audio_engine",
                        "kind": "configuration_changed",
                    }
                )
            if ensure_playback_ready():
                send_raw({"source": "appkit", "kind": "will_sleep"})
                send_raw({"source": "appkit", "kind": "did_wake"})

        while True:
            now = time.monotonic()
            elapsed = now - loop_start
            if elapsed >= seconds:
                loop_elapsed = elapsed
                break
            if now < next_tick:
                sleep_for = min(next_tick - now, seconds - elapsed)
                if sleep_for > 0.0:
                    time.sleep(sleep_for)
                now = time.monotonic()
                if now - loop_start >= seconds:
                    loop_elapsed = now - loop_start
                    break
            if now >= next_action:
                try:
                    cycle_action()
                except Exception as exc:
                    record_error("cycle_action", "native_event", exc)
                next_action += resolved_cycle
                if next_action <= now:
                    next_action = now + resolved_cycle
            if runtime.device_state != "running":
                error_code = runtime.failure_code or runtime.state
                errors.append(
                    {
                        "stage": "loop",
                        "operation": "device_state",
                        "error_type": "RuntimeState",
                        "error_code": str(error_code)[:64],
                    }
                )
                break
            try:
                start_active_turn()
                do_push(next_chunk())
                events = do_advance(advance_ms)
                processed_output_events += len(events)
                ticks += 1
                progress_at = time.monotonic()
                progress_gap = max(
                    0.0,
                    progress_at
                    - (
                        last_progress_at
                        if last_progress_at is not None
                        else loop_start
                    ),
                )
                if (
                    max_progress_gap_s is None
                    or progress_gap > max_progress_gap_s
                ):
                    max_progress_gap_s = progress_gap
                last_progress_at = progress_at
            except Exception as exc:
                record_error("tick", "advance_output", exc)
            next_tick += tick_seconds
            after_tick = time.monotonic()
            if next_tick <= after_tick:
                next_tick = after_tick + tick_seconds
        loop_elapsed = max(loop_elapsed, time.monotonic() - loop_start)
    except Exception as exc:
        start_error = _safe_error_code(exc)
        errors.append(
            {
                "stage": "startup",
                "operation": "start",
                "error_type": type(exc).__name__[:64],
                "error_code": start_error,
            }
        )
    finally:
        try:
            if runtime.state in (
                "running",
                "stopping",
                "stopped",
                "revoking",
                "revoked",
                "closing",
                "created",
                "failed",
            ):
                close_result = runtime.close(timeout_ms=5000)
        except Exception as exc:
            close_error = _safe_error_code(exc)
            errors.append(
                {
                    "stage": "cleanup",
                    "operation": "close",
                    "error_type": type(exc).__name__[:64],
                    "error_code": close_error,
                }
            )
    ended_utc = _utc_now_iso()
    ended_wall = time.monotonic()
    wall_elapsed = max(0.0, ended_wall - started_wall)
    end_cpu = resource.getrusage(resource.RUSAGE_SELF)
    end_maxrss = _maxrss_kib()
    end_fd = _open_fd_count()
    final_threads = list(threading.enumerate())
    end_thread_count = len(final_threads)
    worker_thread_present = any(
        thread.name == WORKER_THREAD_NAME and thread.is_alive()
        for thread in final_threads
    )
    cpu_user = max(0.0, float(end_cpu.ru_utime - start_cpu.ru_utime))
    cpu_system = max(0.0, float(end_cpu.ru_stime - start_cpu.ru_stime))
    cpu_ratio = (
        (cpu_user + cpu_system) / wall_elapsed if wall_elapsed > 0 else 0.0
    )
    rss_delta = max(0.0, end_maxrss - start_maxrss)
    fd_delta = (
        end_fd - start_fd if end_fd is not None and start_fd is not None else None
    )
    try:
        diagnostics = runtime.diagnostics(timeout_ms=2000)
    except Exception:
        diagnostics = {}
    device_diag = diagnostics.get("device", {}) if isinstance(diagnostics, dict) else {}
    bridge_diag = diagnostics.get("bridge", {}) if isinstance(diagnostics, dict) else {}
    runtime_diag = diagnostics if isinstance(diagnostics, dict) else {}
    if not isinstance(device_diag, dict):
        device_diag = {}
    if not isinstance(bridge_diag, dict):
        bridge_diag = {}
    if not isinstance(runtime_diag, dict):
        runtime_diag = {}
    device_counters = device_diag.get("counters", {})
    device_metrics = device_diag.get("metrics", {})
    if not isinstance(device_counters, dict):
        device_counters = {}
    if not isinstance(device_metrics, dict):
        device_metrics = {}
    bridge_counters = bridge_diag.get("counters", {})
    if not isinstance(bridge_counters, dict):
        bridge_counters = {}
    runtime_counters = runtime_diag.get("counters", {})
    runtime_queue = runtime_diag.get("queue", {})
    runtime_snapshot = runtime_diag.get("snapshot", {})
    if not isinstance(runtime_counters, dict):
        runtime_counters = {}
    if not isinstance(runtime_queue, dict):
        runtime_queue = {}
    if not isinstance(runtime_snapshot, dict):
        runtime_snapshot = {}
    bridge_close = close_result.get("bridge_close", {})
    if not isinstance(bridge_close, dict):
        bridge_close = {}
    device_transition = close_result.get("device_transition", {})
    if not isinstance(device_transition, dict):
        device_transition = {}
    consumed_total = int(device_metrics.get("consumed_frames_total", 0) or 0)
    accepted_samples = int(
        device_metrics.get("accepted_samples_pushed_total", 0) or 0
    )
    lip_reset_events = int(device_counters.get("lip_reset_events", 0) or 0)
    rebuild_total = (
        int(device_counters.get("route_switches", 0) or 0)
        + int(device_counters.get("reconnects", 0) or 0)
        + int(device_counters.get("interrupt_starts", 0) or 0)
        + int(device_counters.get("format_changes", 0) or 0)
    )
    cleanup = {
        "runtime_closed": bool(runtime.closed),
        "close_cleanup_ok": bool(close_result.get("cleanup_ok", False)),
        "close_error": close_error,
        "worker_thread_exited": bool(
            close_result.get("worker_exited", False)
        ),
        "worker_thread_alive_after": bool(runtime.worker_thread_alive),
        "worker_thread_present_after": worker_thread_present,
        "helper_exited": bool(bridge_close.get("helper_exited", False)),
        "helper_exit_code": bridge_close.get("helper_exit_code"),
        "helper_forced_kill": bool(
            bridge_close.get("helper_forced_kill", False)
        ),
        "pipes_closed": bool(bridge_close.get("pipes_closed", False)),
        "helper_cleanup_ok": bool(
            bridge_close.get("cleanup_ok", False)
        ),
        "helper_cleanup_errors": int(
            bridge_close.get("cleanup_errors", 0) or 0
        ),
        "child_process_cleanup_ok": (
            bool(bridge_close.get("helper_exited", False))
            and bool(bridge_close.get("pipes_closed", False))
            and bool(bridge_close.get("cleanup_ok", False))
            and not bool(bridge_close.get("helper_forced_kill", False))
            and bridge_close.get("helper_exit_code") == 0
        ),
        "device_closed": bool(device_diag.get("closed", False)),
        "device_cleanup_errors": int(
            device_counters.get("cleanup_errors", 0) or 0
        ),
        "duplicate_close": bool(runtime.close(timeout_ms=1000).get("duplicate", False))
        if runtime.closed
        else False,
    }
    thread_delta = end_thread_count - start_thread_count
    nominal_ticks = max(1, int(math.floor(seconds / tick_seconds)))
    min_ticks_required = max(
        1,
        min(
            int(math.floor(nominal_ticks * 0.4)),
            max(1, int(math.floor(loop_elapsed * 20.0))),
        ),
    )
    expected_cycles_min = max(
        0, int(math.floor(seconds / resolved_cycle + 1e-9)) - 1
    )
    expected_notifications_min = expected_cycles_min * 5
    progress_gap_limit_s = max(2.0, tick_seconds * 20.0)
    notification_gap_limit_s = max(2.0, resolved_cycle * 1.5 + 1.0)
    actual_tick_rate_hz = (
        ticks / loop_elapsed if loop_elapsed > 0.0 else 0.0
    )
    pass_conditions = {
        "wall_elapsed_at_least_requested": loop_elapsed >= seconds,
        "ticks_duration_density": (
            ticks >= 1 and ticks >= min_ticks_required
        ),
        "advance_progress_density": (
            advance_calls >= ticks
            and advance_ms_total >= ticks * advance_ms
        ),
        "progress_without_long_stall": (
            max_progress_gap_s is not None
            and max_progress_gap_s <= progress_gap_limit_s
        ),
        "real_consumed_frames": consumed_total > 0,
        "audio_input_accepted": accepted_samples > 0 and push_accepted_total > 0,
        "cycle_schedule_progress": (
            cycle_actions >= max(1, expected_cycles_min)
        ),
        "native_notifications_applied": (
            native_notifications >= max(
                1, expected_notifications_min
            )
            and native_applied == native_notifications
            and native_suppressed == 0
            and native_rejected == 0
        ),
        "notification_schedule_gap_bounded": (
            max_notification_gap_s is not None
            and max_notification_gap_s <= notification_gap_limit_s
        ),
        "rebuilds_observed": rebuild_total >= 1,
        "active_playback_consuming_receipts": (
            action_receipts_consuming >= 1
            and action_receipt_consumed_total > 0
            and action_receipt_zero == 0
        ),
        "lip_reset_observed": lip_reset_events >= 1,
        "no_errors": len(errors) == 0 and close_error is None and start_error is None,
        "runtime_queue_bounded": (
            int(runtime_queue.get("current", 0) or 0) == 0
            and int(runtime_queue.get("peak", 0) or 0)
            <= max_pending_commands
            and int(runtime_counters.get("queue_full_backpressure", 0) or 0) == 0
            and not bool(runtime_snapshot.get("bridge_failed", False))
        ),
        "no_bridge_reliability_loss": (
            int(bridge_counters.get("reliability_losses", 0) or 0) == 0
            and int(bridge_counters.get("queue_overflow_drops", 0) or 0) == 0
            and int(runtime_counters.get("bridge_failures", 0) or 0) == 0
            and runtime.native_failure_code is None
        ),
        "cleanup_ok": (
            cleanup["runtime_closed"]
            and cleanup["close_cleanup_ok"]
            and cleanup["worker_thread_exited"]
            and not cleanup["worker_thread_alive_after"]
            and not cleanup["worker_thread_present_after"]
            and cleanup["helper_exited"]
            and cleanup["helper_exit_code"] == 0
            and not cleanup["helper_forced_kill"]
            and cleanup["pipes_closed"]
            and cleanup["helper_cleanup_ok"]
            and cleanup["helper_cleanup_errors"] == 0
            and cleanup["device_closed"]
            and cleanup["device_cleanup_errors"] == 0
            and cleanup["child_process_cleanup_ok"]
        ),
        "threads_reclaimed": (
            thread_delta <= 0 and not worker_thread_present
        ),
        "fds_bounded": fd_delta is None or fd_delta <= 2,
        "rss_bounded": rss_delta <= float(max_rss_delta_kib),
        "cpu_bounded": cpu_ratio <= float(max_cpu_ratio),
    }
    failed_conditions = [
        key for key, value in pass_conditions.items() if not value
    ]
    report: Dict[str, object] = {
        "schema": V15_STABILITY_SCHEMA,
        "ok": not failed_conditions,
        "started_utc": started_utc,
        "ended_utc": ended_utc,
        "requested_seconds": seconds,
        "cycle_seconds": resolved_cycle,
        "tick_ms": tick_ms,
        "advance_ms": advance_ms,
        "monotonic_elapsed_s": round(wall_elapsed, 6),
        "loop_elapsed_s": round(loop_elapsed, 6),
        "resources": {
            "cpu_user_s": round(cpu_user, 6),
            "cpu_system_s": round(cpu_system, 6),
            "cpu_ratio": round(cpu_ratio, 6),
            "max_cpu_ratio": round(float(max_cpu_ratio), 6),
            "maxrss_start_kib": round(start_maxrss, 3),
            "maxrss_end_kib": round(end_maxrss, 3),
            "maxrss_delta_kib": round(rss_delta, 3),
            "max_rss_delta_kib": float(max_rss_delta_kib),
            "fd_start": start_fd,
            "fd_end": end_fd,
            "fd_delta": fd_delta,
            "thread_count_start": start_thread_count,
            "thread_count_end": end_thread_count,
            "thread_count_delta": thread_delta,
            "worker_thread_present_after": worker_thread_present,
        },
        "progress": {
            "ticks": ticks,
            "advance_calls": advance_calls,
            "advance_ms_total": advance_ms_total,
            "processed_output_events": processed_output_events,
            "push_calls": push_calls,
            "push_accepted_samples": push_accepted_total,
            "accepted_samples_pushed_metric": accepted_samples,
            "consumed_frames_total": consumed_total,
            "cycle_actions": cycle_actions,
            "expected_cycles_min": expected_cycles_min,
            "expected_native_notifications_min": expected_notifications_min,
            "native_notifications": native_notifications,
            "native_applied": native_applied,
            "native_held": native_held,
            "native_suppressed": native_suppressed,
            "native_rejected": native_rejected,
            "normalized_kinds": normalized_kinds,
            "origins": origins,
            "receipts_consuming": action_receipts_consuming,
            "receipts_consumed_frames_total": action_receipt_consumed_total,
            "receipts_min_consumed_frames": action_receipt_min_consumed,
            "receipt_expected_zero": action_receipt_zero,
            "rebuilds_total": rebuild_total,
            "lip_reset_events": lip_reset_events,
            "turns_started": int(device_counters.get("turns_started", 0) or 0),
            "turns_completed": int(
                device_counters.get("turns_completed", 0) or 0
            ),
            "turns_interrupted": int(
                device_counters.get("turns_interrupted", 0) or 0
            ),
            "nominal_ticks": nominal_ticks,
            "min_ticks_required": min_ticks_required,
            "actual_tick_rate_hz": round(actual_tick_rate_hz, 3),
            "nominal_tick_rate_hz": round(1.0 / tick_seconds, 3),
            "max_progress_gap_s": (
                round(max_progress_gap_s, 6)
                if max_progress_gap_s is not None
                else None
            ),
            "progress_gap_limit_s": round(progress_gap_limit_s, 6),
            "max_notification_gap_s": (
                round(max_notification_gap_s, 6)
                if max_notification_gap_s is not None
                else None
            ),
            "notification_gap_limit_s": round(
                notification_gap_limit_s, 6
            ),
            "min_required_native_notifications": max(
                1, expected_notifications_min
            ),
        },
        "runtime": {
            "state": runtime.state,
            "device_state": runtime.device_state,
            "failure_code": runtime.failure_code,
            "native_failure_code": runtime.native_failure_code,
            "queue": {
                "capacity": int(runtime_queue.get("capacity", 0) or 0),
                "current": int(runtime_queue.get("current", 0) or 0),
                "peak": int(runtime_queue.get("peak", 0) or 0),
                "controls_current": int(
                    runtime_queue.get("controls_current", 0) or 0
                ),
                "in_flight": runtime_queue.get("in_flight"),
            },
            "counters": {
                key: int(runtime_counters.get(key, 0) or 0)
                for key in (
                    "submitted",
                    "dispatched",
                    "completed",
                    "failed",
                    "cancelled",
                    "timed_out_queued",
                    "rejected_queue_full",
                    "rejected_closed",
                    "rejected_stopped",
                    "rejected_revoked",
                    "rejected_reentrant",
                    "rejected_native_failed",
                    "pending_rejected_close",
                    "pending_rejected_stop",
                    "pending_rejected_revoke",
                    "pending_rejected_recovery",
                    "bridge_failures",
                    "native_events_applied",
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
                    "worker_crash",
                    "start_failures",
                    "idle_waits",
                )
            },
            "worker": {
                "thread_name": WORKER_THREAD_NAME,
                "alive_after_close": runtime.worker_thread_alive,
                "single_owner": True,
                "clock_owner": "worker_executes_host_advance_commands",
                "raw_content_stored_in_diagnostics": False,
            },
            "device_cleanup_errors": int(
                device_counters.get("cleanup_errors", 0) or 0
            ),
            "bridge_reliability_losses": int(
                bridge_counters.get("reliability_losses", 0) or 0
            ),
            "bridge_queue_overflow_drops": int(
                bridge_counters.get("queue_overflow_drops", 0) or 0
            ),
        },
        "cleanup": cleanup,
        "errors": list(errors),
        "pass_conditions": pass_conditions,
        "failed_conditions": failed_conditions,
    }
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V15 offline single-owner voice runtime stability CLI"
    )
    parser.add_argument(
        "--seconds",
        type=float,
        required=True,
        help="monotonic wall-clock duration in seconds (e.g. 1800)",
    )
    parser.add_argument(
        "--cycle-seconds",
        type=float,
        default=None,
        help=(
            "native notification/rebuild cycle interval; default auto: "
            "12 s for >=60 s, otherwise seconds/8 clamped [0.05, 1.0]"
        ),
    )
    parser.add_argument(
        "--tick-ms", type=int, default=20,
        help="real monotonic pacing tick in milliseconds (default 20)",
    )
    parser.add_argument(
        "--helper-path", default=None,
        help="override compiled Swift offline helper path",
    )
    parser.add_argument(
        "--source-seed", type=int, default=15,
        help="synthetic PCM seed (default 15)",
    )
    parser.add_argument(
        "--max-pending", type=int, default=16,
        help="bounded runtime command queue capacity (default 16)",
    )
    parser.add_argument(
        "--idle-poll-ms", type=int, default=10,
        help="worker idle event poll interval in ms (default 10)",
    )
    parser.add_argument(
        "--max-cpu-ratio", type=float, default=0.8,
        help="stability pass threshold for CPU time / wall time (default 0.8)",
    )
    parser.add_argument(
        "--max-rss-delta-kib", type=float, default=64.0 * 1024.0,
        help="stability pass threshold for maxrss growth in KiB (default 65536)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit sanitized JSON report"
    )
    args = parser.parse_args(argv)
    try:
        report = run_v15_stability(
            seconds=args.seconds,
            cycle_seconds=args.cycle_seconds,
            tick_ms=args.tick_ms,
            helper_path=args.helper_path,
            source_seed=args.source_seed,
            max_pending_commands=args.max_pending,
            idle_poll_ms=args.idle_poll_ms,
            max_cpu_ratio=args.max_cpu_ratio,
            max_rss_delta_kib=args.max_rss_delta_kib,
        )
    except Exception as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "schema": V15_STABILITY_SCHEMA,
                        "ok": False,
                        "error_class": type(exc).__name__,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        else:
            print("V15 stability failed: invalid arguments or run error")
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok"):
            progress = report["progress"]
            print(
                "V15 runtime stability OK: elapsed=%.3fs ticks=%d "
                "notifications=%d consumed=%d cleanup=%s"
                % (
                    float(report["monotonic_elapsed_s"]),
                    int(progress["ticks"]),
                    int(progress["native_notifications"]),
                    int(progress["consumed_frames_total"]),
                    report["cleanup"]["helper_cleanup_ok"],
                )
            )
        else:
            print(
                "V15 runtime stability FAILED: failed_conditions=%s errors=%s"
                % (report.get("failed_conditions"), report.get("errors"))
            )
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
