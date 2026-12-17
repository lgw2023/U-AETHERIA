#!/usr/bin/env python3
"""V13 offline wall-clock device-lifecycle stress/stability CLI (pure Python).

Runs real ``time.monotonic``-paced V12 adaptive buffered duplex work
(pure Python silent rendered path), with a caller-specified duration and
periodic device lifecycle transitions (route switch, same-ID reconnect,
system interrupt start/end, device-lost/recover, unsupported-format reject/
recover), effective playback/consumption and bounded diagnostics/cleanup.
The report is sanitized (no raw audio, paths, credentials, host/user data).

Only a short wall-clock smoke run is executed during development. The full
1800 s run is left for local Codex independent re-verification on the clean
final commit; this CLI does not claim that long run has already happened.
"""

from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime, timezone
import json
import math
import os
import resource
import sys
import time
from typing import Dict, List, Optional, Sequence, Tuple

from device_voice import (
    DEVICE_DIAGNOSTICS_SCHEMA,
    DeviceToken,
    DeviceVoiceError,
    DeviceVoiceSession,
)
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from stability_v11 import (
    BoundedNullAsrTransport,
    BoundedSyntheticTransport,
    STABILITY_CHUNK_SIZES,
    STABILITY_INPUT_AMP,
    STABILITY_JITTER,
    STABILITY_MAX_QUEUE_SAMPLES,
    STABILITY_STARTUP_SAMPLES,
    _utc_now_iso,
)
from streaming_asr import AsrConfig
from voice_engine import PcmFormat


V13_STABILITY_SCHEMA = "v13.stability-report.v1"
V13_CYCLE_ACTIONS = (
    "route_switch",
    "same_id_reconnect",
    "system_interrupt",
    "device_lost_recover",
    "format_reject_recover",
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
        return max(0.02, min(1.0, seconds / 8.0))
    if (
        not isinstance(cycle_seconds, (int, float))
        or isinstance(cycle_seconds, bool)
        or not math.isfinite(float(cycle_seconds))
        or float(cycle_seconds) <= 0.0
    ):
        raise ValueError("cycle_seconds must be a positive finite number")
    return float(cycle_seconds)


def run_v13_stability(
    *,
    seconds: float,
    cycle_seconds: Optional[float] = None,
    true_ppm: int = 200,
    source_seed: int = 13,
) -> Dict[str, object]:
    """Run a real monotonic wall-clock V13 pure-Python lifecycle session."""

    if (
        not isinstance(seconds, (int, float))
        or isinstance(seconds, bool)
        or not math.isfinite(float(seconds))
        or float(seconds) <= 0.0
    ):
        raise ValueError("seconds must be a positive finite number")
    seconds = float(seconds)
    resolved_cycle = _resolve_cycle_seconds(seconds, cycle_seconds)
    if (
        not _strict_int(true_ppm)
        or abs(true_ppm) > 10_000
    ):
        raise ValueError("true_ppm must be an integer within +/-10000")
    if not _strict_int(source_seed):
        raise ValueError("source_seed must be an integer")

    source = synthetic_voice_pcm(
        16000,
        sample_rate=16000,
        seed=source_seed,
        amp=STABILITY_INPUT_AMP,
        env_hz=(2.3, 4.7),
    )
    source_len = len(source)
    transport_creations = {"tts": 0, "asr": 0, "tts_closed": 0, "asr_closed": 0}

    def tts_factory() -> object:
        transport_creations["tts"] += 1
        return BoundedSyntheticTransport(chunk_ms=10, segment_ms=200)

    def asr_factory() -> object:
        transport_creations["asr"] += 1
        return BoundedNullAsrTransport()

    options = {
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "input_clock_ppm": 0,
        "startup_fill_samples": STABILITY_STARTUP_SAMPLES,
        "max_queue_samples": STABILITY_MAX_QUEUE_SAMPLES,
        "adaptive_clock": True,
        "adaptive_window_ticks": 400,
        "adaptive_estimate_interval_ticks": 5,
        "adaptive_target_samples": 320,
        "adaptive_min_ppm": -2000,
        "adaptive_max_ppm": 2000,
        "max_events": 128,
        "max_lipsync_history": 64,
        "max_segment_receipts": 32,
        "max_turn_receipts": 8,
        "max_asr_results": 8,
    }
    device = DeviceVoiceSession(
        device_id="v13-stability-device",
        session_id="v13-stability-session",
        scope_id="v13-stability-scope",
        tts_transport_factory=tts_factory,
        asr_transport_factory=asr_factory,
        session_options=options,
        max_transitions=64,
        max_receipts=64,
        max_recent_errors=16,
    )

    exceptions: List[Dict[str, object]] = []
    start_utc = _utc_now_iso()
    start_mono = time.monotonic()
    cpu_start = resource.getrusage(resource.RUSAGE_SELF)
    fd_start = _open_fd_count()
    last_stage = "setup"
    processed_ticks = 0
    loop_ticks = 0
    interrupted_hold_ticks = 0
    action_types: Dict[str, int] = {
        name: 0 for name in V13_CYCLE_ACTIONS
    }
    actions_observed = 0
    actions_with_active_playback = 0
    actions_with_consuming_receipt = 0
    actions_without_active_playback = 0
    action_receipt_zero_consumed = 0
    action_receipt_consumed_frames_total = 0
    action_receipt_min_consumed_frames: Optional[int] = None
    stale_probe_rejections = 0
    stale_probe_failures = 0
    queue_peak_max = 0
    cleanup_errors_total = 0
    cleanup_error_events = 0
    cleanup_failed_transitions = 0
    duplex_failed_transitions = 0
    transitions_observed = 0
    format_reject_transitions = 0
    gen_state: Dict[str, object] = {}
    turn_seq = 0
    pending_interrupt: Optional[Dict[str, object]] = None
    unfinished_interrupt_at_end = False
    next_action_time = start_mono + resolved_cycle
    action_index = 0
    final_transition: Dict[str, object] = {}
    current_token: Optional[DeviceToken] = None

    def read_source(nbytes: int) -> bytes:
        pos = int(gen_state["source_pos"])
        out = bytearray()
        while len(out) < nbytes:
            take = min(nbytes - len(out), source_len - pos)
            out.extend(source[pos : pos + take])
            pos = (pos + take) % source_len
        gen_state["source_pos"] = pos
        return bytes(out)

    def push_bytes(data: bytes) -> None:
        token = gen_state.get("token")
        if token is None:
            return
        index = 0
        chunk_index = 0
        accepted = 0
        while index < len(data):
            size = STABILITY_CHUNK_SIZES[
                chunk_index % len(STABILITY_CHUNK_SIZES)
            ]
            accepted += device.push_input(
                data[index : index + size], token=token
            )
            index += size
            chunk_index += 1
        gen_state["accepted"] = int(gen_state["accepted"]) + accepted

    def start_turn() -> None:
        nonlocal turn_seq
        token = gen_state.get("token")
        if token is None or device.state != "running":
            return
        turn_seq += 1
        handle = device.start_text_turn(
            "v13-stability-turn-%d" % turn_seq, token=token
        )
        device.append_text_segment(
            "SYNTHETIC_V13_STABILITY",
            "v13-seg-%d" % turn_seq,
            handle=handle,
        )
        device.end_text_input(handle=handle)

    def ensure_active_turn() -> None:
        if device.state != "running":
            return
        if device.active_playback_handle is None:
            start_turn()

    def setup_generation(token: DeviceToken) -> None:
        nonlocal current_token
        current_token = token
        gen_state.clear()
        gen_state.update(
            {
                "token": token,
                "generation": token.generation,
                "source_pos": (
                    (token.generation * 640)
                    % max(1, source_len - 640)
                ),
                "clock_ms": 0,
                "tick": 0,
                "producer_acc": 0,
                "produced": 0,
                "delivered": 0,
                "accepted": 0,
            }
        )
        prefill = read_source(STABILITY_STARTUP_SAMPLES * 2)
        push_bytes(prefill)
        start_turn()

    def add_cleanup(cleanup: object) -> None:
        nonlocal cleanup_errors_total, cleanup_error_events, queue_peak_max
        if not isinstance(cleanup, dict):
            return
        cleanup_errors = int(
            cleanup.get("cleanup_errors", cleanup.get("close_errors") or 0)
            or 0
        )
        if "cleanup_errors" not in cleanup:
            partial = cleanup.get("partial_init")
            if isinstance(partial, dict):
                cleanup_errors += int(
                    partial.get("partial_cleanup_errors") or 0
                )
            cleanup_errors += int(
                cleanup.get("partial_cleanup_errors") or 0
            )
        cleanup_errors_total += cleanup_errors
        if cleanup_errors > 0 or cleanup.get("cleanup_failed") is True:
            cleanup_error_events += 1
        buffer = cleanup.get("buffer")
        if isinstance(buffer, dict):
            acct = buffer.get("input_accounting")
            if isinstance(acct, dict):
                peak = int(acct.get("queue_peak_samples") or 0)
                if peak > queue_peak_max:
                    queue_peak_max = peak
        duplex = cleanup.get("duplex")
        if isinstance(duplex, dict):
            sink = duplex.get("sink")
            if isinstance(sink, dict):
                native_cleanup = sink.get("native_cleanup")
                if isinstance(native_cleanup, dict):
                    errs = int(native_cleanup.get("cleanup_errors") or 0)
                    if errs and cleanup_errors == 0:
                        cleanup_errors_total += errs
                        cleanup_error_events += 1

    def record_transition_summary(transition: Dict[str, object]) -> None:
        nonlocal transitions_observed, cleanup_failed_transitions
        nonlocal duplex_failed_transitions
        transitions_observed += 1
        if transition.get("cleanup_ok") is False or transition.get(
            "cleanup_failed"
        ) is True:
            cleanup_failed_transitions += 1
        cleanup = transition.get("cleanup")
        if isinstance(cleanup, dict):
            duplex = cleanup.get("duplex")
            if isinstance(duplex, dict) and duplex.get("failed") is True:
                duplex_failed_transitions += 1
        add_cleanup(transition.get("cleanup"))

    def record_action_receipt(
        action_name: str, transition: Dict[str, object]
    ) -> None:
        nonlocal actions_with_consuming_receipt
        nonlocal action_receipt_zero_consumed
        nonlocal action_receipt_consumed_frames_total
        nonlocal action_receipt_min_consumed_frames
        receipt = transition.get("terminal_receipt")
        valid = bool(
            isinstance(receipt, dict)
            and receipt.get("terminal") is True
            and receipt.get("state") == "interrupted"
        )
        if not valid:
            action_receipt_zero_consumed += 1
            exceptions.append(
                {
                    "stage": "action_receipt",
                    "action": action_name,
                    "code": "missing_interrupted_terminal_receipt",
                }
            )
            return
        consumed = int(receipt.get("consumed_frames") or 0)
        action_receipt_consumed_frames_total += consumed
        if (
            action_receipt_min_consumed_frames is None
            or consumed < action_receipt_min_consumed_frames
        ):
            action_receipt_min_consumed_frames = consumed
        if consumed > 0:
            actions_with_consuming_receipt += 1
        else:
            action_receipt_zero_consumed += 1

    def probe_stale(tokens: Sequence[DeviceToken]) -> None:
        nonlocal stale_probe_rejections, stale_probe_failures
        for old_token in tokens:
            try:
                device.push_input(b"", token=old_token)
            except DeviceVoiceError as exc:
                if exc.code in (
                    "stale_generation",
                    "closed",
                    "revoked",
                ):
                    stale_probe_rejections += 1
                else:
                    stale_probe_failures += 1
                    exceptions.append(
                        {"stage": "stale_probe", "code": exc.code}
                    )
            else:
                stale_probe_failures += 1
                exceptions.append(
                    {"stage": "stale_probe", "code": "unexpected_accept"}
                )

    def perform_action(action_name: str) -> None:
        nonlocal pending_interrupt, action_index, actions_observed
        nonlocal format_reject_transitions
        nonlocal actions_with_active_playback
        nonlocal actions_without_active_playback
        token = current_token
        if token is None:
            return
        if device.active_playback_handle is not None:
            actions_with_active_playback += 1
        else:
            actions_without_active_playback += 1
            exceptions.append(
                {
                    "stage": "action_precondition",
                    "action": action_name,
                    "code": "no_active_playback",
                }
            )
        if action_name == "route_switch":
            tr = device.switch_route(
                "v13-route-%d" % (action_index % 3), token
            )
            record_transition_summary(tr)
            record_action_receipt(action_name, tr)
            probe_stale([token])
            setup_generation(tr["token"])
            actions_observed += 1
        elif action_name == "same_id_reconnect":
            tr = device.reconnect(token)
            record_transition_summary(tr)
            record_action_receipt(action_name, tr)
            probe_stale([token])
            setup_generation(tr["token"])
            actions_observed += 1
        elif action_name == "system_interrupt":
            tr = device.system_interrupt_start(token)
            record_transition_summary(tr)
            record_action_receipt(action_name, tr)
            probe_stale([token])
            pending_interrupt = {
                "token": tr["token"],
                "old_tokens": [token],
                "resume_tick": loop_ticks + 2,
            }
            actions_observed += 1
        elif action_name == "device_lost_recover":
            tr1 = device.device_lost(token)
            record_transition_summary(tr1)
            record_action_receipt(action_name, tr1)
            tr2 = device.recover(tr1["token"])
            record_transition_summary(tr2)
            probe_stale([token, tr1["token"]])
            setup_generation(tr2["token"])
            actions_observed += 1
        elif action_name == "format_reject_recover":
            try:
                device.format_change(
                    token,
                    input_format=PcmFormat(sample_rate=48000),
                )
            except DeviceVoiceError as exc:
                if exc.code != "format_unsupported":
                    raise
                format_reject_transitions += 1
                if exc.transition is not None:
                    record_transition_summary(exc.transition)
                    record_action_receipt(action_name, exc.transition)
                else:
                    record_action_receipt(action_name, {})
                error_token = device.token
                tr2 = device.recover()
                record_transition_summary(tr2)
                probe_stale(
                    [token]
                    + ([error_token] if error_token is not None else [])
                )
                setup_generation(tr2["token"])
                actions_observed += 1
            else:
                raise RuntimeError("unsupported format was accepted")
        action_index += 1

    try:
        last_stage = "start"
        started = device.start()
        record_transition_summary(started)
        setup_generation(started["token"])
        next_tick_time = time.monotonic()
        while True:
            now = time.monotonic()
            elapsed = now - start_mono
            if elapsed >= seconds:
                break
            if now < next_tick_time:
                time.sleep(
                    max(0.0, min(next_tick_time - now, seconds - elapsed))
                )
                continue
            loop_ticks += 1
            last_stage = "loop"
            if pending_interrupt is not None:
                if loop_ticks >= int(pending_interrupt["resume_tick"]):
                    token = pending_interrupt["token"]
                    tr = device.system_interrupt_end(token)
                    record_transition_summary(tr)
                    probe_stale([token])
                    setup_generation(tr["token"])
                    pending_interrupt = None
                else:
                    interrupted_hold_ticks += 1
                    next_tick_time += 0.01
                    continue
            if device.state == "running" and gen_state.get("token") is not None:
                token = gen_state["token"]
                ensure_active_turn()
                new_clock = int(gen_state["clock_ms"]) + 10
                device.advance_output(
                    10, token=token, device_clock_ms=new_clock
                )
                gen_state["clock_ms"] = new_clock
                processed_ticks += 1
                gen_state["tick"] = int(gen_state["tick"]) + 1
                gen_state["producer_acc"] = (
                    int(gen_state["producer_acc"])
                    + 160 * (1_000_000 + true_ppm)
                )
                increment = int(gen_state["producer_acc"]) // 1_000_000
                gen_state["producer_acc"] = (
                    int(gen_state["producer_acc"]) % 1_000_000
                )
                gen_state["produced"] = (
                    int(gen_state["produced"]) + increment
                )
                want = int(gen_state["produced"]) + STABILITY_JITTER[
                    int(gen_state["tick"]) % len(STABILITY_JITTER)
                ]
                delta = want - int(gen_state["delivered"])
                if delta > 0:
                    push_bytes(read_source(delta * 2))
                    gen_state["delivered"] = (
                        int(gen_state["delivered"]) + delta
                    )
            if (
                now >= next_action_time
                and device.state == "running"
                and device.active_playback_handle is not None
            ):
                action_name = V13_CYCLE_ACTIONS[
                    action_index % len(V13_CYCLE_ACTIONS)
                ]
                action_types[action_name] += 1
                last_stage = "action_" + action_name
                perform_action(action_name)
                next_action_time += resolved_cycle
            next_tick_time += 0.01
        last_stage = "close"
        unfinished_interrupt_at_end = pending_interrupt is not None
        final_transition = device.close()
        record_transition_summary(final_transition)
    except Exception as exc:
        exceptions.append(
            {
                "stage": last_stage,
                "type": type(exc).__name__,
                "code": getattr(exc, "code", None),
            }
        )
        if not device.closed:
            try:
                final_transition = device.close()
                record_transition_summary(final_transition)
            except Exception:
                pass

    end_mono = time.monotonic()
    end_utc = _utc_now_iso()
    cpu_end = resource.getrusage(resource.RUSAGE_SELF)
    elapsed_s = end_mono - start_mono
    cpu_user = max(0.0, cpu_end.ru_utime - cpu_start.ru_utime)
    cpu_system = max(0.0, cpu_end.ru_stime - cpu_start.ru_stime)
    cpu_total = cpu_user + cpu_system
    fd_end = _open_fd_count()
    diagnostics = device.diagnostics()
    counters = diagnostics.get("counters", {})
    metrics = diagnostics.get("metrics", {})
    histories = diagnostics.get("histories", {})
    if isinstance(counters, dict):
        turns_completed = int(counters.get("turns_completed") or 0)
        turns_interrupted = int(counters.get("turns_interrupted") or 0)
        turns_cancelled = int(counters.get("turns_cancelled") or 0)
        turns_failed = int(counters.get("turns_failed") or 0)
        turns_started = int(counters.get("turns_started") or 0)
        session_creations = int(counters.get("session_creations") or 0)
        session_closures = int(counters.get("session_closures") or 0)
        lip_audio = int(counters.get("lip_audio_events") or 0)
        lip_reset = int(counters.get("lip_reset_events") or 0)
        terminal_receipts = int(
            counters.get("terminal_receipts_total") or 0
        )
    else:
        turns_completed = turns_interrupted = turns_cancelled = 0
        turns_failed = turns_started = session_creations = 0
        session_closures = lip_audio = lip_reset = terminal_receipts = 0
        events_error = nonfatal_errors = 0
        completed_consumed_frames = interrupted_consumed_frames = 0
        cancelled_consumed_frames = failed_consumed_frames = 0
    if isinstance(counters, dict):
        events_error = int(counters.get("events_error") or 0)
        nonfatal_errors = int(counters.get("nonfatal_errors") or 0)
        completed_consumed_frames = int(
            counters.get("completed_consumed_frames_total") or 0
        )
        interrupted_consumed_frames = int(
            counters.get("interrupted_consumed_frames_total") or 0
        )
        cancelled_consumed_frames = int(
            counters.get("cancelled_consumed_frames_total") or 0
        )
        failed_consumed_frames = int(
            counters.get("failed_consumed_frames_total") or 0
        )
    recent_errors = diagnostics.get("recent_errors", [])
    if not isinstance(recent_errors, list):
        recent_errors = []
    consumed_frames = int(
        metrics.get("consumed_frames_total", 0)
        if isinstance(metrics, dict)
        else 0
    )
    rendered_24k = int(
        metrics.get("rendered_24k_frames_cleaned_total", 0)
        if isinstance(metrics, dict)
        else 0
    )
    reference_16k = int(
        metrics.get("reference_16k_frames_cleaned_total", 0)
        if isinstance(metrics, dict)
        else 0
    )
    accepted_cleaned = int(
        metrics.get("accepted_samples_cleaned_total", 0)
        if isinstance(metrics, dict)
        else 0
    )
    retired_cleaned = int(
        metrics.get("retired_samples_cleaned_total", 0)
        if isinstance(metrics, dict)
        else 0
    )
    dropped_cleaned = int(
        metrics.get("dropped_queued_samples_cleaned_total", 0)
        if isinstance(metrics, dict)
        else 0
    )
    dropped_incomplete = int(
        metrics.get("dropped_incomplete_bytes_cleaned_total", 0)
        if isinstance(metrics, dict)
        else 0
    )
    minimum_ticks = max(1, int(seconds * 100 * 0.5))
    expected_cycles = int(seconds / resolved_cycle)
    expected_cycles_min = max(0, expected_cycles - 2)
    required_action_kinds = min(5, max(1, expected_cycles_min))
    action_kinds_seen = sum(1 for value in action_types.values() if value > 0)
    counters_cleanup_errors = int(counters.get("cleanup_errors") or 0)
    cleanup_errors_total = max(cleanup_errors_total, counters_cleanup_errors)
    cleanup_ok = bool(
        device.closed
        and not diagnostics.get("active_session")
        and cleanup_errors_total == 0
        and counters_cleanup_errors == 0
        and cleanup_failed_transitions == 0
        and session_creations == session_closures
    )
    fd_delta = (
        fd_end - fd_start
        if fd_start is not None and fd_end is not None
        else None
    )
    pass_conditions = {
        "elapsed_ge_requested": elapsed_s >= seconds,
        "minimum_work_ticks_met": processed_ticks >= minimum_ticks,
        "cycles_observed": actions_observed >= expected_cycles_min
        and actions_observed >= 1,
        "lifecycle_action_variety": action_kinds_seen
        >= required_action_kinds,
        "stale_late_pcm_rejected": stale_probe_rejections
        >= actions_observed
        and stale_probe_failures == 0,
        "active_playback_consumed": consumed_frames > 0
        and completed_consumed_frames > 0
        and failed_consumed_frames == 0
        and rendered_24k > 0
        and reference_16k > 0,
        "unique_terminal_receipts": turns_started > 0
        and turns_started == terminal_receipts
        and terminal_receipts
        == turns_completed
        + turns_interrupted
        + turns_cancelled
        + turns_failed
        and turns_failed == 0,
        "effective_playback_receipts": turns_completed > 0
        and turns_interrupted == actions_observed
        and turns_cancelled in (0, 1)
        and turns_failed == 0
        and completed_consumed_frames > 0
        and interrupted_consumed_frames > 0,
        "action_transitions_active_consumption": actions_observed > 0
        and actions_with_active_playback == actions_observed
        and actions_with_consuming_receipt == actions_observed
        and actions_without_active_playback == 0
        and action_receipt_zero_consumed == 0
        and (action_receipt_min_consumed_frames or 0) > 0,
        "no_unexpected_errors": events_error == 0
        and nonfatal_errors == 0
        and turns_failed == 0
        and failed_consumed_frames == 0
        and len(recent_errors) == 0
        and duplex_failed_transitions == 0,
        "recovery_sessions_created": session_creations
        >= actions_observed + 1 - (1 if unfinished_interrupt_at_end else 0),
        "lip_activity_and_final_zero": lip_audio > 0
        and lip_reset > 0
        and abs(float(device.current_mouth)) <= 1e-12,
        "bounded_retention_and_queue": (
            isinstance(histories, dict)
            and int(histories.get("transition_history", 0))
            <= int(histories.get("transition_history_capacity", 0))
            and int(histories.get("terminal_receipts", 0))
            <= int(histories.get("terminal_receipts_capacity", 0))
            and int(histories.get("recent_errors", 0))
            <= int(histories.get("recent_errors_capacity", 0))
            and queue_peak_max <= STABILITY_MAX_QUEUE_SAMPLES
            and accepted_cleaned
            == retired_cleaned + dropped_cleaned
        ),
        "cleanup_ok": cleanup_ok,
        "open_fds_no_unbounded_growth": fd_delta is None
        or abs(fd_delta) <= 4,
        "resource_metrics_present": _maxrss_kib() > 0.0
        and cpu_total >= 0.0,
        "no_exceptions": len(exceptions) == 0,
    }
    ok = all(pass_conditions.values())
    report: Dict[str, object] = {
        "schema": V13_STABILITY_SCHEMA,
        "ok": bool(ok),
        "requested_seconds": seconds,
        "started_utc": start_utc,
        "finished_utc": end_utc,
        "monotonic_elapsed_s": round(elapsed_s, 6),
        "requested_duration_met": elapsed_s >= seconds,
        "cycle_seconds": resolved_cycle,
        "processed_output_ticks": processed_ticks,
        "loop_ticks": loop_ticks,
        "interrupted_hold_ticks": interrupted_hold_ticks,
        "minimum_required_ticks": minimum_ticks,
        "expected_cycles": expected_cycles,
        "expected_cycles_min": expected_cycles_min,
        "actions_observed": actions_observed,
        "action_counts": dict(action_types),
        "action_playback": {
            "actions_with_active_playback": actions_with_active_playback,
            "actions_without_active_playback": actions_without_active_playback,
            "actions_with_consuming_receipt": actions_with_consuming_receipt,
            "action_receipt_zero_consumed": action_receipt_zero_consumed,
            "action_receipt_min_consumed_frames": action_receipt_min_consumed_frames,
            "action_receipt_consumed_frames_total": action_receipt_consumed_frames_total,
        },
        "unfinished_interrupt_at_end": unfinished_interrupt_at_end,
        "format_reject_transitions": format_reject_transitions,
        "stale_probe_rejections": stale_probe_rejections,
        "stale_probe_failures": stale_probe_failures,
        "lifecycle": {
            "session_creations": session_creations,
            "session_closures": session_closures,
            "transitions_observed": transitions_observed,
            "turns_started": turns_started,
            "turns_completed": turns_completed,
            "turns_interrupted": turns_interrupted,
            "turns_cancelled": turns_cancelled,
            "turns_failed": turns_failed,
            "terminal_receipts_total": terminal_receipts,
            "route_switches": int(counters.get("route_switches") or 0),
            "reconnects": int(counters.get("reconnects") or 0),
            "interrupt_starts": int(
                counters.get("interrupt_starts") or 0
            ),
            "interrupt_ends": int(counters.get("interrupt_ends") or 0),
            "device_lost_events": int(
                counters.get("device_lost_events") or 0
            ),
            "recoveries": int(counters.get("recoveries") or 0),
            "format_changes": int(counters.get("format_changes") or 0),
            "format_rejections": int(
                counters.get("format_rejections") or 0
            ),
            "duplicate_events": int(
                counters.get("duplicate_events") or 0
            ),
            "events_error": events_error,
            "nonfatal_errors": nonfatal_errors,
        },
        "playback": {
            "consumed_frames_total": consumed_frames,
            "completed_consumed_frames_total": completed_consumed_frames,
            "interrupted_consumed_frames_total": interrupted_consumed_frames,
            "cancelled_consumed_frames_total": cancelled_consumed_frames,
            "failed_consumed_frames_total": failed_consumed_frames,
            "events_error": events_error,
            "nonfatal_errors": nonfatal_errors,
            "lip_audio_events_total": lip_audio,
            "lip_reset_events_total": lip_reset,
            "lip_max_value": round(
                float(diagnostics.get("lip_max_value", 0.0)), 6
            ),
            "current_mouth": round(float(device.current_mouth), 6),
        },
        "input": {
            "accepted_samples_cleaned_total": accepted_cleaned,
            "retired_samples_cleaned_total": retired_cleaned,
            "dropped_queued_samples_cleaned_total": dropped_cleaned,
            "dropped_incomplete_bytes_cleaned_total": dropped_incomplete,
            "queue_peak_max": queue_peak_max,
            "max_queue_samples": STABILITY_MAX_QUEUE_SAMPLES,
            "adaptive_enabled": True,
            "driver_true_ppm": true_ppm,
            "controller_received_true_ppm": False,
        },
        "cleanup": {
            "device_closed": bool(device.closed),
            "device_state": device.state,
            "active_session": bool(diagnostics.get("active_session")),
            "cleanup_errors_total": cleanup_errors_total,
            "cleanup_error_events": cleanup_error_events,
            "cleanup_failed_transitions": cleanup_failed_transitions,
            "duplex_failed_transitions": duplex_failed_transitions,
            "session_creations": session_creations,
            "session_closures": session_closures,
            "final_transition_cleanup": (
                final_transition.get("cleanup")
                if isinstance(final_transition, dict)
                else None
            ),
            "final_terminal_receipt": (
                final_transition.get("terminal_receipt")
                if isinstance(final_transition, dict)
                else None
            ),
        },
        "resource": {
            "maxrss_kib": round(_maxrss_kib(), 3),
            "cpu_user_s": round(cpu_user, 6),
            "cpu_system_s": round(cpu_system, 6),
            "cpu_total_s": round(cpu_total, 6),
            "cpu_utilization_ratio": round(
                cpu_total / elapsed_s if elapsed_s > 0 else 0.0, 6
            ),
            "open_fds_before": fd_start,
            "open_fds_after": fd_end,
            "open_fds_delta": fd_delta,
            "child_process_spawned_count": 0,
            "child_process_model": "none_python_backend",
        },
        "bounded_histories": histories,
        "device_diagnostics_schema": DEVICE_DIAGNOSTICS_SCHEMA,
        "exceptions": exceptions,
        "pass_conditions": pass_conditions,
        "notes": [
            "pure Python silent V10/V11/V12 pipeline; no audio device I/O",
            "echo disabled for CPU stability; V10 rendered/reference path active",
            "true ppm is applied only by producer; adaptive controller starts at 0",
            "lifecycle transitions create fresh BufferedVoiceSession generations",
            "short runs do not claim the full 1800 s wall-clock run was executed",
            "report contains no raw audio, paths, credentials, host or user data",
        ],
    }
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V13 offline pure-Python device lifecycle stability CLI"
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
            "lifecycle action interval; default auto: 12 s for >=60 s, "
            "otherwise seconds/8 clamped [0.02, 1.0]"
        ),
    )
    parser.add_argument(
        "--true-ppm",
        type=int,
        default=200,
        help="driver-only synthetic producer ppm (default +200; not passed to session)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit sanitized JSON report"
    )
    args = parser.parse_args(argv)
    try:
        report = run_v13_stability(
            seconds=args.seconds,
            cycle_seconds=args.cycle_seconds,
            true_ppm=args.true_ppm,
        )
    except Exception as exc:
        if args.json:
            print(
                json.dumps(
                    {
                        "schema": V13_STABILITY_SCHEMA,
                        "ok": False,
                        "error_class": type(exc).__name__,
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        else:
            print("V13 stability failed: invalid arguments or run error")
        return 2
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok"):
            print(
                "V13 stability OK: elapsed=%.3fs ticks=%d actions=%d "
                "interrupted=%d completed=%d consumed=%d cleanup=%s"
                % (
                    float(report["monotonic_elapsed_s"]),
                    int(report["processed_output_ticks"]),
                    int(report["actions_observed"]),
                    int(report["lifecycle"]["turns_interrupted"]),
                    int(report["lifecycle"]["turns_completed"]),
                    int(report["playback"]["consumed_frames_total"]),
                    report["cleanup"]["device_closed"],
                )
            )
        else:
            failed = [
                key
                for key, value in report.get("pass_conditions", {}).items()
                if not value
            ]
            print(
                "V13 stability FAILED: exceptions=%s failed_conditions=%s"
                % (report.get("exceptions"), failed)
            )
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
