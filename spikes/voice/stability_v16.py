#!/usr/bin/env python3
"""V16 offline real-monotonic stability CLI/API for auto-advance runtime.

Runs the V15 single-owner worker with V16 explicit opt-in monotonic
wall-clock auto-advance and bounded output consumption.  The host never calls
advance_output: the worker drives V13 real output rendering/lip/receipts,
the host feeds synthetic input, starts synthetic playback turns, sends
intermittent compiled-Swift offline native notifications through V14, and
consumes bounded, sanitized, generation/time-stamped output items.

Short wall-clock runs are for development verification only; the 1800 s run
must be executed independently with 1:1 real monotonic time.  No live
listener, hardware I/O, network, credential or permission is used.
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
from typing import Deque, Dict, List, Mapping, Optional, Sequence, Tuple

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DEVICE_EVENT_RAW_SCHEMA,
)
from device_voice import DeviceVoiceSession
from device_voice_runtime import (
    OUTPUT_ITEM_SCHEMA,
    PCM_DIAGNOSTICS_SCHEMA,
    PCM_FRAME_BYTES,
    PCM_FRAME_FRAMES,
    PCM_FRAME_SCHEMA,
    PCM_SAMPLE_RATE,
    WORKER_THREAD_NAME,
    DeviceVoiceRuntime,
    RuntimePcmConsumer,
    RuntimePcmFrame,
    _safe_error_code,
)
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from stability_v11 import (
    BoundedNullAsrTransport,
    BoundedSyntheticTransport,
    STABILITY_INPUT_AMP,
)
from stability_v15 import (
    _EXPECTED_CONSUMING_KINDS,
    _maxrss_kib,
    _open_fd_count,
    _raw,
    _receipt_consumed,
    _resolve_cycle_seconds,
    _utc_now_iso,
)
from streaming_asr import AsrConfig


V16_STABILITY_SCHEMA = "v16.voice-runtime-stability-report.v1"
V16_BACKEND = "v16_voice_runtime_auto_real_monotonic"
V17_STABILITY_SCHEMA = "v17.voice-runtime-stability-report.v1"
V17_BACKEND = "v17_voice_runtime_pcm_auto_real_monotonic"
RECEIPT_VERIFY_LEDGER_CAPACITY = 65536
PCM_LINK_LEDGER_CAPACITY = 65536
PCM_RECENT_ADVANCE_CAPACITY = 4096


def v16_progress_requirements(seconds: float) -> Dict[str, object]:
    """Wall-clock progress thresholds: short dev runs vs >=60s long runs."""
    if not _finite_number(seconds) or float(seconds) <= 0.0:
        raise ValueError("seconds must be a positive finite number")
    if float(seconds) >= 60.0:
        return {
            "regime": "long",
            "required_ratio": 0.85,
            "max_skip_loss_ratio": 0.02,
        }
    return {
        "regime": "short",
        "required_ratio": 0.60,
        "max_skip_loss_ratio": 0.10,
    }


def _strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def run_v16_stability(
    *,
    seconds: float,
    cycle_seconds: Optional[float] = None,
    auto_tick_ms: int = 10,
    host_poll_ms: int = 20,
    slow_consumer_ms: int = 0,
    helper_path: Optional[str] = None,
    source_seed: int = 16,
    max_pending_commands: int = 16,
    max_output_pending: int = 64,
    auto_max_catchup_ticks: int = 4,
    auto_long_pause_ms: int = 1000,
    idle_poll_ms: int = 5,
    max_cpu_ratio: float = 0.8,
    max_rss_delta_kib: float = 65536.0,
    max_lateness_ms: int = 500,
    max_item_interval_ms: int = 5000,
    pcm_output: bool = False,
    max_pcm_pending: int = 64,
    pcm_slow_consumer_ms: int = 0,
    max_pcm_latency_ms: Optional[int] = None,
) -> Dict[str, object]:
    if not _finite_number(seconds) or float(seconds) <= 0.0:
        raise ValueError("seconds must be a positive finite number")
    seconds = float(seconds)
    resolved_cycle = _resolve_cycle_seconds(seconds, cycle_seconds)
    for name, value, upper in (
        ("auto_tick_ms", auto_tick_ms, 1000),
        ("host_poll_ms", host_poll_ms, 1000),
        ("max_pending_commands", max_pending_commands, 4096),
        ("max_output_pending", max_output_pending, 4096),
        ("auto_long_pause_ms", auto_long_pause_ms, 600_000),
        ("idle_poll_ms", idle_poll_ms, 1000),
        ("max_lateness_ms", max_lateness_ms, 600_000),
        ("max_item_interval_ms", max_item_interval_ms, 3_600_000),
    ):
        if not _strict_int(value) or value <= 0 or value > upper:
            raise ValueError(
                "%s must be an integer in [1, %d]" % (name, upper)
            )
    if (
        not _strict_int(auto_max_catchup_ticks)
        or auto_max_catchup_ticks < 0
        or auto_max_catchup_ticks > 64
    ):
        raise ValueError(
            "auto_max_catchup_ticks must be an integer in [0, 64]"
        )
    if (
        not _strict_int(slow_consumer_ms)
        or slow_consumer_ms < 0
        or slow_consumer_ms > 10_000
    ):
        raise ValueError(
            "slow_consumer_ms must be an integer in [0, 10000]"
        )
    if not _strict_int(source_seed) or source_seed < 0:
        raise ValueError("source_seed must be a non-negative integer")
    if not _finite_number(max_cpu_ratio) or not (
        0.0 < float(max_cpu_ratio) <= 1.0
    ):
        raise ValueError("max_cpu_ratio must be in (0, 1]")
    if not _finite_number(max_rss_delta_kib) or float(
        max_rss_delta_kib
    ) <= 0.0:
        raise ValueError("max_rss_delta_kib must be positive")
    if not isinstance(pcm_output, bool):
        raise TypeError("pcm_output must be a bool")
    if (
        not _strict_int(max_pcm_pending)
        or max_pcm_pending <= 0
        or max_pcm_pending > 1024
    ):
        raise ValueError("max_pcm_pending must be an integer in [1, 1024]")
    if (
        not _strict_int(pcm_slow_consumer_ms)
        or pcm_slow_consumer_ms < 0
        or pcm_slow_consumer_ms > 10_000
    ):
        raise ValueError(
            "pcm_slow_consumer_ms must be an integer in [0, 10000]"
        )
    if max_pcm_latency_ms is not None and (
        not _strict_int(max_pcm_latency_ms)
        or max_pcm_latency_ms <= 0
        or max_pcm_latency_ms > 600_000
    ):
        raise ValueError(
            "max_pcm_latency_ms must be None or an integer in [1, 600000]"
        )

    path = (
        Path(helper_path).expanduser()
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
        "max_turn_receipts": 64,
        "max_asr_results": 8,
    }
    device = DeviceVoiceSession(
        device_id="v16-stability-device",
        session_id="v16-stability-session",
        scope_id="v16-stability-scope",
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
        auto_advance=True,
        auto_tick_ms=auto_tick_ms,
        auto_max_catchup_ticks=auto_max_catchup_ticks,
        auto_long_pause_ms=auto_long_pause_ms,
        max_output_pending=max_output_pending,
        auto_pcm_output=pcm_output,
        max_pcm_pending=max_pcm_pending,
        max_pcm_latency_ms=max_pcm_latency_ms,
    )
    pcm_consumer: Optional[RuntimePcmConsumer] = None
    if pcm_output:
        pcm_consumer = runtime.acquire_pcm_consumer()

    errors: Deque[Dict[str, object]] = deque(maxlen=16)
    normalized_kinds: Dict[str, int] = {}
    origins: Dict[str, int] = {}
    host_poll_s = host_poll_ms / 1000.0
    consume_interval_s = (
        slow_consumer_ms / 1000.0
        if slow_consumer_ms > 0
        else host_poll_s
    )
    next_host = 0.0
    next_cycle = 0.0
    next_consume = 0.0
    pcm_consume_interval_s = (
        pcm_slow_consumer_ms / 1000.0
        if pcm_slow_consumer_ms > 0
        else host_poll_s
    )
    next_pcm_consume = 0.0
    loop_start = 0.0
    loop_elapsed = 0.0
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
    native_applied = 0
    native_held = 0
    native_suppressed = 0
    native_rejected = 0
    action_receipts_consuming = 0
    action_receipt_consumed_total = 0
    action_receipt_min_consumed: Optional[int] = None
    action_receipt_zero = 0
    host_iterations = 0
    turn_seq = 0
    push_calls = 0
    push_accepted_total = 0
    output_items_consumed = 0
    advance_items_consumed = 0
    terminal_items_consumed = 0
    transition_items_consumed = 0
    critical_items_consumed = 0
    output_receipts_consuming = 0
    output_receipt_zero = 0
    output_receipt_consumed_total = 0
    output_receipt_min_consumed: Optional[int] = None
    rendered_frames_consumed = 0
    mapped_source_frames_consumed = 0
    lip_peak_consumed = 0.0
    terminal_lip_nonzero = 0
    max_item_interval_s: Optional[float] = None
    last_advance_item_time: Optional[float] = None
    max_host_gap_s: Optional[float] = None
    last_host_at: Optional[float] = None
    source_pos = 0
    next_diag_poll = 0.0

    # Independent receipt verification ledger: expectations come from native
    # action results, periodic V13 diagnostics snapshots and close transition;
    # observations come only from consumed sanitized output items.
    expected_receipts: Dict[Tuple[int, int], Tuple[object, ...]] = {}
    observed_receipts: Dict[Tuple[int, int], Tuple[object, ...]] = {}
    expected_origin_counts: Dict[str, int] = {}
    action_expected_keys: set = set()
    completed_expected_keys: set = set()
    close_expected_keys: set = set()
    observed_receipt_entries = 0
    duplicate_observed_receipts = 0
    receipt_conflicts = 0
    expected_receipt_overflow = False
    observed_receipt_overflow = False
    action_assigned_keys: set = set()
    action_unresolved_count = 0

    # V17 PCM stream validation state (metadata/byte conservation only; raw
    # PCM bytes are validated then immediately released, never retained).
    pcm_frames_consumed = 0
    pcm_chunks_consumed = 0
    pcm_bytes_consumed = 0
    pcm_samples_consumed = 0
    pcm_source_frames_consumed = 0
    pcm_silence_frames_consumed = 0
    pcm_active_nonzero_chunks = 0
    pcm_silence_tail_zero_chunks = 0
    pcm_terminal_frames_consumed = 0
    pcm_terminal_missing_output_seq = 0
    pcm_discontinuities_consumed = 0
    pcm_invalid_frames = 0
    pcm_tail_violations = 0
    pcm_sample_clock_violations = 0
    pcm_output_alignment_checks = 0
    pcm_output_alignment_mismatches = 0
    pcm_last_sample_time_after: Optional[int] = None
    pcm_last_seq: Optional[int] = None
    pcm_last_generation: Optional[int] = None
    pcm_last_playback_id: Optional[int] = None
    pcm_terminal_refs: Dict[int, set] = {}
    pcm_terminal_ref_overflow = False
    pcm_critical_receipts: Dict[int, set] = {}
    pcm_critical_receipt_overflow = False
    pcm_recent_advances: Dict[int, Tuple[object, ...]] = {}
    pcm_recent_advance_order: Deque[int] = deque()

    def normalize_receipt(
        raw: object,
    ) -> Optional[
        Tuple[Tuple[int, int], Tuple[object, ...], str]
    ]:
        if not isinstance(raw, dict):
            if isinstance(raw, Mapping):
                raw = dict(raw)
            else:
                return None
        try:
            generation = int(raw.get("generation", 0) or 0)
            playback_id = int(raw.get("playback_id", 0) or 0)
            consumed = int(raw.get("consumed_frames", 0) or 0)
            position = round(float(raw.get("position_ms", 0.0) or 0.0), 3)
        except (TypeError, ValueError):
            return None
        signature = (
            consumed,
            str(raw.get("state") or ""),
            str(raw.get("reason") or ""),
            str(raw.get("turn_id") or ""),
            position,
            str(raw.get("error_code") or ""),
        )
        return (generation, playback_id), signature, str(
            raw.get("state") or ""
        )

    def register_expected_receipt(
        raw: object, origin: str
    ) -> Optional[Tuple[int, int]]:
        nonlocal receipt_conflicts, expected_receipt_overflow
        normalized = normalize_receipt(raw)
        if normalized is None:
            return None
        key, signature, state = normalized
        if key in expected_receipts:
            if expected_receipts[key] != signature:
                receipt_conflicts += 1
            return key
        if len(expected_receipts) >= RECEIPT_VERIFY_LEDGER_CAPACITY:
            expected_receipt_overflow = True
            return None
        expected_receipts[key] = signature
        expected_origin_counts[origin] = (
            expected_origin_counts.get(origin, 0) + 1
        )
        if origin == "native_action":
            action_expected_keys.add(key)
        if origin == "close_transition":
            close_expected_keys.add(key)
        if state == "completed":
            completed_expected_keys.add(key)
        return key

    def register_expected_from_diag(diag: object) -> None:
        if not isinstance(diag, Mapping):
            return
        device_block = diag.get("device")
        if not isinstance(device_block, Mapping):
            return
        receipts = device_block.get("terminal_receipts")
        if not isinstance(receipts, list):
            return
        for raw in receipts:
            register_expected_receipt(raw, "device_snapshot")

    def register_expected_from_transition(
        transition: object, origin: str
    ) -> Optional[Tuple[int, int]]:
        if not isinstance(transition, Mapping):
            return None
        receipt = transition.get("terminal_receipt")
        if not isinstance(receipt, Mapping):
            return None
        return register_expected_receipt(receipt, origin)

    def observe_output_receipts(item: Mapping[str, object]) -> None:
        nonlocal observed_receipt_entries, duplicate_observed_receipts
        nonlocal observed_receipt_overflow, receipt_conflicts
        receipts = item.get("terminal_receipts")
        if not isinstance(receipts, list):
            return
        for raw in receipts:
            normalized = normalize_receipt(raw)
            if normalized is None:
                continue
            key, signature, _state = normalized
            observed_receipt_entries += 1
            if key in observed_receipts:
                duplicate_observed_receipts += 1
                if observed_receipts[key] != signature:
                    receipt_conflicts += 1
                continue
            if len(observed_receipts) >= RECEIPT_VERIFY_LEDGER_CAPACITY:
                observed_receipt_overflow = True
                continue
            observed_receipts[key] = signature

    try:
        runtime.start(timeout_ms=5000)
        loop_start = time.monotonic()
        last_host_at = loop_start
        next_host = loop_start
        next_cycle = loop_start + resolved_cycle
        next_consume = loop_start
        next_pcm_consume = loop_start
        next_diag_poll = loop_start + 0.2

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

        def next_bytes(nbytes: int) -> bytes:
            nonlocal source_pos
            chunk = bytearray()
            remaining = nbytes
            while remaining > 0:
                take = min(remaining, source_len - source_pos)
                start = source_pos
                chunk.extend(source[start : start + take])
                source_pos = (start + take) % source_len
                remaining -= take
            return bytes(chunk)

        def do_push(data: bytes) -> int:
            nonlocal push_calls, push_accepted_total
            accepted = int(runtime.push_input(data, timeout_ms=2000))
            push_calls += 1
            push_accepted_total += accepted
            return accepted

        def start_active_turn() -> None:
            nonlocal turn_seq
            if runtime.device_state != "running":
                return
            if runtime.current_handle is not None:
                return
            turn_seq += 1
            handle = runtime.start_text_turn(
                "v16-s%d" % turn_seq, timeout_ms=2000
            )
            runtime.append_text_segment(
                "SYNTH_V16_STABILITY", "seg-%d" % turn_seq, timeout_ms=2000
            )
            runtime.end_text_input(handle=handle, timeout_ms=2000)

        def feed_input_if_needed() -> None:
            if runtime.device_state != "running":
                return
            if runtime.buffered_samples <= 320:
                do_push(next_bytes(max(640, host_poll_ms * 32)))

        def ensure_playback_ready(timeout_s: float = 0.5) -> bool:
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                if runtime.device_state == "running":
                    if runtime.current_handle is None:
                        try:
                            feed_input_if_needed()
                            start_active_turn()
                        except Exception as exc:
                            record_error("cycle", "start_turn", exc)
                            return False
                    if (
                        runtime.current_handle is not None
                        and runtime.current_mouth > 0.0
                    ):
                        return True
                    try:
                        feed_input_if_needed()
                    except Exception as exc:
                        record_error("cycle", "push_input", exc)
                        return False
                time.sleep(0.005)
            return False

        def process_output_items(batch: Sequence[Dict[str, object]]) -> None:
            nonlocal output_items_consumed, advance_items_consumed
            nonlocal terminal_items_consumed, transition_items_consumed
            nonlocal critical_items_consumed, output_receipts_consuming
            nonlocal output_receipt_zero, output_receipt_consumed_total
            nonlocal output_receipt_min_consumed, rendered_frames_consumed
            nonlocal mapped_source_frames_consumed, lip_peak_consumed
            nonlocal terminal_lip_nonzero, max_item_interval_s
            nonlocal last_advance_item_time
            nonlocal pcm_critical_receipt_overflow
            for item in batch:
                output_items_consumed += 1
                kind = str(item.get("kind") or "")
                item_seq = item.get("seq")
                if kind == "advance" and _strict_int(item_seq):
                    seq_int = int(item_seq)
                    pcm_recent_advances[seq_int] = (
                        item.get("generation"),
                        item.get("device_clock_ms"),
                        item.get("lip_value"),
                        item.get("monotonic_time_s"),
                    )
                    pcm_recent_advance_order.append(seq_int)
                    while (
                        len(pcm_recent_advance_order)
                        > PCM_RECENT_ADVANCE_CAPACITY
                    ):
                        old_seq = pcm_recent_advance_order.popleft()
                        pcm_recent_advances.pop(old_seq, None)
                if (
                    bool(item.get("critical", False))
                    and _strict_int(item_seq)
                    and kind in ("terminal", "transition")
                ):
                    seq_int = int(item_seq)
                    receipt_keys = set()
                    raw_receipts = item.get("terminal_receipts")
                    if isinstance(raw_receipts, list):
                        for raw_receipt in raw_receipts:
                            normalized_receipt = normalize_receipt(
                                raw_receipt
                            )
                            if normalized_receipt is not None:
                                receipt_keys.add(normalized_receipt[0])
                    if receipt_keys:
                        if (
                            seq_int not in pcm_critical_receipts
                            and len(pcm_critical_receipts)
                            >= PCM_LINK_LEDGER_CAPACITY
                        ):
                            pcm_critical_receipt_overflow = True
                        elif len(pcm_critical_receipts) < PCM_LINK_LEDGER_CAPACITY:
                            pcm_critical_receipts[seq_int] = receipt_keys
                if kind == "advance":
                    advance_items_consumed += 1
                    rendered_frames_consumed += int(
                        item.get("rendered_frames_24k_delta", 0) or 0
                    )
                    mapped_source_frames_consumed += int(
                        item.get("mapped_source_frames_delta", 0) or 0
                    )
                    lip_value = float(item.get("lip_value", 0.0) or 0.0)
                    if lip_value > lip_peak_consumed:
                        lip_peak_consumed = lip_value
                    item_time = item.get("monotonic_time_s")
                    if isinstance(item_time, (int, float)):
                        item_time_f = float(item_time)
                        gap_start = (
                            last_advance_item_time
                            if last_advance_item_time is not None
                            else loop_start
                        )
                        gap = max(0.0, item_time_f - gap_start)
                        if (
                            max_item_interval_s is None
                            or gap > max_item_interval_s
                        ):
                            max_item_interval_s = gap
                        last_advance_item_time = item_time_f
                elif kind == "terminal":
                    terminal_items_consumed += 1
                    if float(item.get("lip_value", 0.0) or 0.0) != 0.0:
                        terminal_lip_nonzero += 1
                elif kind == "transition":
                    transition_items_consumed += 1
                if bool(item.get("critical", False)):
                    critical_items_consumed += 1
                observe_output_receipts(item)
                receipts = item.get("terminal_receipts")
                if isinstance(receipts, list):
                    for receipt in receipts:
                        if not isinstance(receipt, Mapping):
                            continue
                        consumed = int(
                            receipt.get("consumed_frames", 0) or 0
                        )
                        if consumed > 0:
                            output_receipts_consuming += 1
                            output_receipt_consumed_total += consumed
                            if (
                                output_receipt_min_consumed is None
                                or consumed < output_receipt_min_consumed
                            ):
                                output_receipt_min_consumed = consumed
                        else:
                            output_receipt_zero += 1

        def process_pcm_frames(frames: Sequence[RuntimePcmFrame]) -> None:
            nonlocal pcm_frames_consumed, pcm_chunks_consumed
            nonlocal pcm_bytes_consumed, pcm_samples_consumed
            nonlocal pcm_source_frames_consumed, pcm_silence_frames_consumed
            nonlocal pcm_active_nonzero_chunks, pcm_silence_tail_zero_chunks
            nonlocal pcm_terminal_frames_consumed
            nonlocal pcm_terminal_missing_output_seq
            nonlocal pcm_discontinuities_consumed, pcm_invalid_frames
            nonlocal pcm_tail_violations, pcm_sample_clock_violations
            nonlocal pcm_output_alignment_checks
            nonlocal pcm_output_alignment_mismatches
            nonlocal pcm_last_sample_time_after, pcm_last_seq
            nonlocal pcm_last_generation, pcm_last_playback_id
            nonlocal pcm_terminal_ref_overflow
            for frame in frames:
                pcm_chunks_consumed += 1
                valid = (
                    isinstance(frame, RuntimePcmFrame)
                    and frame.schema == PCM_FRAME_SCHEMA
                    and frame.frames == PCM_FRAME_FRAMES
                    and frame.sample_rate == PCM_SAMPLE_RATE
                    and frame.channels == 1
                    and frame.sample_width_bytes == 2
                    and frame.encoding == "pcm_s16le"
                    and isinstance(frame.pcm, bytes)
                    and len(frame.pcm) == PCM_FRAME_BYTES
                    and len(frame.pcm) // 2 == frame.frames
                    and frame.source_frames >= 0
                    and frame.silence_fill_frames >= 0
                    and frame.source_frames + frame.silence_fill_frames
                    == frame.frames
                    and frame.sample_time_before >= 0
                    and frame.sample_time_after
                    == frame.sample_time_before + frame.frames
                    and frame.offline_rendered is True
                    and frame.hardware_playback is False
                    and frame.simulated is False
                    and bool(frame.render_backend)
                    and 0.0 <= frame.lip_value <= 1.0
                    and 0.0 <= frame.tick_lip_value <= 1.0
                    and frame.generation > 0
                    and _finite_number(frame.monotonic_time_s)
                    and _finite_number(frame.age_s)
                )
                if not valid:
                    pcm_invalid_frames += 1
                    continue
                pcm_frames_consumed += frame.frames
                pcm_bytes_consumed += len(frame.pcm)
                pcm_samples_consumed += len(frame.pcm) // 2
                pcm_source_frames_consumed += frame.source_frames
                pcm_silence_frames_consumed += frame.silence_fill_frames
                if frame.source_frames > 0 and any(frame.pcm):
                    pcm_active_nonzero_chunks += 1
                if frame.silence_fill_frames > 0:
                    tail = frame.pcm[-frame.silence_fill_frames * 2:]
                    if tail == b"\x00" * len(tail):
                        pcm_silence_tail_zero_chunks += 1
                    else:
                        pcm_tail_violations += 1
                if (
                    pcm_last_sample_time_after is not None
                    and frame.generation == pcm_last_generation
                    and frame.playback_id == pcm_last_playback_id
                ):
                    gap = (
                        frame.sample_time_before
                        - pcm_last_sample_time_after
                    )
                    if gap < 0:
                        pcm_sample_clock_violations += 1
                    elif frame.seq == (pcm_last_seq or 0) + 1:
                        if gap != 0:
                            pcm_sample_clock_violations += 1
                    elif gap % PCM_FRAME_FRAMES != 0:
                        pcm_sample_clock_violations += 1
                if frame.discontinuity:
                    pcm_discontinuities_consumed += 1
                if (
                    frame.output_seq is not None
                    and frame.output_seq in pcm_recent_advances
                ):
                    expected_advance = pcm_recent_advances[frame.output_seq]
                    pcm_output_alignment_checks += 1
                    if expected_advance != (
                        frame.generation,
                        frame.device_clock_ms,
                        frame.tick_lip_value,
                        frame.monotonic_time_s,
                    ):
                        pcm_output_alignment_mismatches += 1
                if frame.terminal:
                    pcm_terminal_frames_consumed += 1
                    terminal_seq = frame.terminal_output_seq
                    if terminal_seq is None:
                        pcm_terminal_missing_output_seq += 1
                    else:
                        identity = (
                            int(frame.generation),
                            (
                                int(frame.playback_id)
                                if frame.playback_id is not None
                                else None
                            ),
                        )
                        existing = pcm_terminal_refs.get(terminal_seq)
                        if existing is None:
                            if (
                                len(pcm_terminal_refs)
                                >= PCM_LINK_LEDGER_CAPACITY
                            ):
                                pcm_terminal_ref_overflow = True
                            else:
                                pcm_terminal_refs[terminal_seq] = {
                                    identity
                                }
                        else:
                            existing.add(identity)
                pcm_last_sample_time_after = frame.sample_time_after
                pcm_last_seq = frame.seq
                pcm_last_generation = frame.generation
                pcm_last_playback_id = frame.playback_id

        def send_raw(fields: Dict[str, object]) -> List[Dict[str, object]]:
            nonlocal native_sequence, native_notifications
            nonlocal native_applied, native_held, native_suppressed
            nonlocal native_rejected, action_receipts_consuming
            nonlocal action_receipt_zero, action_receipt_consumed_total
            nonlocal action_receipt_min_consumed
            nonlocal action_unresolved_count
            native_sequence += 1
            payload = dict(fields)
            payload.setdefault("sequence", native_sequence)
            payload.setdefault("observedMs", native_sequence * 10)
            results = runtime.native_event(
                _raw(**payload), timeout_ms=3000
            )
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
                return []
            action_reduced_receipts: List[Tuple[bool, str, str, int]] = []
            for item in results:
                kind = str(item.get("kind"))
                outcome = str(item.get("outcome"))
                if outcome in ("applied", "held"):
                    native_applied += 1
                    if outcome == "held":
                        native_held += 1
                    normalized_kinds[kind] = (
                        normalized_kinds.get(kind, 0) + 1
                    )
                elif outcome == "suppressed":
                    native_suppressed += 1
                else:
                    native_rejected += 1
                origin = item.get("origin")
                if isinstance(origin, str):
                    origins[origin] = origins.get(origin, 0) + 1
                transition = item.get("transition")
                raw_receipt = (
                    transition.get("terminal_receipt")
                    if isinstance(transition, Mapping)
                    else None
                )
                if not isinstance(raw_receipt, Mapping):
                    raw_receipt = item.get("terminal_receipt")
                if isinstance(raw_receipt, Mapping):
                    if (
                        "generation" in raw_receipt
                        and "playback_id" in raw_receipt
                    ):
                        key = register_expected_receipt(
                            raw_receipt, "native_action"
                        )
                        if key is not None:
                            action_assigned_keys.add(key)
                    else:
                        action_reduced_receipts.append(
                            (
                                bool(raw_receipt.get("terminal", True)),
                                str(raw_receipt.get("state") or ""),
                                str(raw_receipt.get("reason") or ""),
                                int(
                                    raw_receipt.get("consumed_frames", 0)
                                    or 0
                                ),
                            )
                        )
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
            if action_reduced_receipts:
                try:
                    snapshot = runtime.diagnostics(timeout_ms=2000)
                    device_block = snapshot.get("device", {})
                    full_receipts = (
                        device_block.get("terminal_receipts", [])
                        if isinstance(device_block, Mapping)
                        else []
                    )
                    if not isinstance(full_receipts, list):
                        full_receipts = []
                    for target in action_reduced_receipts:
                        target_terminal, target_state, target_reason, target_consumed = target
                        matched_raw = None
                        matched_key = None
                        for candidate in reversed(full_receipts):
                            normalized = normalize_receipt(candidate)
                            if normalized is None:
                                continue
                            candidate_key, signature, candidate_state = normalized
                            if candidate_key in action_assigned_keys:
                                continue
                            if (
                                candidate_state == target_state
                                and signature[0] == target_consumed
                                and signature[2] == target_reason
                            ):
                                matched_raw = candidate
                                matched_key = candidate_key
                                break
                        if matched_raw is None or matched_key is None:
                            action_unresolved_count += 1
                            continue
                        register_expected_receipt(
                            matched_raw, "native_action"
                        )
                        action_assigned_keys.add(matched_key)
                        action_expected_keys.add(matched_key)
                    register_expected_from_diag(snapshot)
                except Exception as exc:
                    action_unresolved_count += len(
                        action_reduced_receipts
                    )
                    record_error(
                        "native_event", "receipt_resolve", exc
                    )
            return results

        def cycle_action() -> None:
            nonlocal cycle_index, cycle_actions
            cycle_actions += 1
            current = cycle_index
            cycle_index += 1
            name = "Synthetic V16 Route %d" % current
            if not ensure_playback_ready():
                record_error(
                    "cycle_action",
                    "ensure_playback",
                    RuntimeError("not_ready"),
                )
                return
            send_raw(
                {
                    "source": "coreaudio",
                    "kind": "property_changed",
                    "selector": "default_output",
                    "deviceUID": "synthetic-v16-%d-a" % current,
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
                        "deviceUID": "synthetic-v16-%d-a2" % current,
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
            if runtime.current_mouth != 0.0 or runtime.current_handle is not None:
                # After wake/new generation there must be no auto playback.
                if runtime.device_state == "running":
                    record_error(
                        "cycle_action",
                        "post_cycle_state",
                        RuntimeError("unexpected_auto_playback_or_lip"),
                    )

        while True:
            now = time.monotonic()
            elapsed = now - loop_start
            if elapsed >= seconds:
                loop_elapsed = elapsed
                break
            if now < next_host:
                sleep_for = min(next_host - now, seconds - elapsed)
                if sleep_for > 0.0:
                    time.sleep(sleep_for)
                now = time.monotonic()
                elapsed = now - loop_start
                if elapsed >= seconds:
                    loop_elapsed = elapsed
                    break
            if now >= next_host:
                host_iterations += 1
                if last_host_at is not None:
                    host_gap = max(0.0, now - last_host_at)
                    if (
                        max_host_gap_s is None
                        or host_gap > max_host_gap_s
                    ):
                        max_host_gap_s = host_gap
                last_host_at = now
                try:
                    feed_input_if_needed()
                    if runtime.device_state == "running":
                        start_active_turn()
                except Exception as exc:
                    record_error("host", "input_or_turn", exc)
                if now >= next_cycle:
                    try:
                        cycle_action()
                    except Exception as exc:
                        record_error("cycle_action", "native_event", exc)
                    cycle_step = resolved_cycle
                    next_cycle += cycle_step
                    if next_cycle <= time.monotonic():
                        next_cycle = time.monotonic() + cycle_step
                if now >= next_consume:
                    try:
                        batch = runtime.poll_output(
                            timeout_ms=0,
                            max_items=(
                                4 if slow_consumer_ms > 0 else 256
                            ),
                        )
                        process_output_items(batch)
                    except Exception as exc:
                        record_error("host", "poll_output", exc)
                    next_consume += consume_interval_s
                    if next_consume <= time.monotonic():
                        next_consume = (
                            time.monotonic() + consume_interval_s
                        )
                if (
                    pcm_consumer is not None
                    and now >= next_pcm_consume
                ):
                    try:
                        pcm_batch = pcm_consumer.poll(
                            timeout_ms=0,
                            max_items=(
                                1 if pcm_slow_consumer_ms > 0 else 256
                            ),
                        )
                        process_pcm_frames(pcm_batch)
                    except Exception as exc:
                        record_error("host", "poll_pcm", exc)
                    next_pcm_consume += pcm_consume_interval_s
                    if next_pcm_consume <= time.monotonic():
                        next_pcm_consume = (
                            time.monotonic() + pcm_consume_interval_s
                        )
                if now >= next_diag_poll:
                    try:
                        snapshot = runtime.diagnostics(
                            timeout_ms=2000
                        )
                        register_expected_from_diag(snapshot)
                    except Exception as exc:
                        record_error("host", "receipt_diag", exc)
                    next_diag_poll = time.monotonic() + 0.2
                next_host += host_poll_s
                if next_host <= time.monotonic():
                    next_host = time.monotonic() + host_poll_s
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
        # Close while an active playback exists when possible so the close
        # terminal receipt is part of independent receipt verification.
        if (
            runtime.state == "running"
            and runtime.auto_state == "running"
            and runtime.device_state == "running"
            and runtime.current_handle is None
            and "ensure_playback_ready" in locals()
        ):
            try:
                ensure_playback_ready(0.5)
            except Exception as exc:
                errors.append(
                    {
                        "stage": "cleanup",
                        "operation": "ensure_close_playback",
                        "error_type": type(exc).__name__[:64],
                        "error_code": _safe_error_code(exc),
                    }
                )
        try:
            if runtime.state in (
                "running", "stopping", "stopped", "revoking",
                "revoked", "closing", "created", "failed",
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
        if isinstance(close_result, Mapping):
            register_expected_from_transition(
                close_result.get("device_transition"),
                "close_transition",
            )
            direct_close_receipt = close_result.get("terminal_receipt")
            if isinstance(direct_close_receipt, Mapping):
                register_expected_receipt(
                    direct_close_receipt, "close_transition"
                )
        if runtime.auto_enabled and runtime.closed:
            if "process_output_items" in locals():
                try:
                    for _drain in range(17):
                        final_critical = runtime.poll_output(
                            timeout_ms=0, max_items=256
                        )
                        if not final_critical:
                            break
                        process_output_items(final_critical)
                except Exception as exc:
                    record_error("cleanup", "poll_output", exc)
        if pcm_consumer is not None and pcm_consumer.active:
            try:
                pcm_consumer.release()
            except Exception as exc:
                record_error(
                    "cleanup", "release_pcm_consumer", exc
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
        end_fd - start_fd
        if end_fd is not None and start_fd is not None
        else None
    )
    try:
        final_diag = runtime.diagnostics(timeout_ms=2000)
    except Exception:
        final_diag = {}
    device_diag = final_diag.get("device", {}) if isinstance(final_diag, dict) else {}
    bridge_diag = final_diag.get("bridge", {}) if isinstance(final_diag, dict) else {}
    runtime_diag = final_diag if isinstance(final_diag, dict) else {}
    if not isinstance(device_diag, dict):
        device_diag = {}
    if not isinstance(bridge_diag, dict):
        bridge_diag = {}
    device_counters = device_diag.get("counters", {})
    device_metrics = device_diag.get("metrics", {})
    if not isinstance(device_counters, dict):
        device_counters = {}
    if not isinstance(device_metrics, dict):
        device_metrics = {}
    bridge_counters = bridge_diag.get("counters", {})
    if not isinstance(bridge_counters, dict):
        bridge_counters = {}
    register_expected_from_diag(final_diag)
    device_terminal_receipts_total = int(
        device_counters.get("terminal_receipts_total", 0) or 0
    )
    device_advance_ms_total = int(
        device_metrics.get("advance_ms_total", 0) or 0
    )
    runtime_counters = runtime_diag.get("counters", {})
    runtime_queue = runtime_diag.get("queue", {})
    runtime_snapshot = runtime_diag.get("snapshot", {})
    auto_diag = runtime_diag.get("auto", {})
    output_diag = runtime_diag.get("output", {})
    pcm_diag = runtime_diag.get("pcm", {})
    if not isinstance(runtime_counters, dict):
        runtime_counters = {}
    if not isinstance(runtime_queue, dict):
        runtime_queue = {}
    if not isinstance(runtime_snapshot, dict):
        runtime_snapshot = {}
    if not isinstance(auto_diag, dict):
        auto_diag = {}
    if not isinstance(output_diag, dict):
        output_diag = {}
    if not isinstance(pcm_diag, dict):
        pcm_diag = {}
    output_queue = output_diag.get("queue", {})
    if not isinstance(output_queue, dict):
        output_queue = {}
    pcm_counters = pcm_diag.get("counters", {})
    pcm_queue = pcm_diag.get("queue", {})
    pcm_latency = pcm_diag.get("latency", {})
    pcm_policy = pcm_diag.get("policy", {})
    pcm_format = pcm_diag.get("format", {})
    pcm_consumer_diag = pcm_diag.get("consumer", {})
    pcm_conservation = pcm_diag.get("conservation", {})
    for _block in (
        pcm_counters,
        pcm_queue,
        pcm_latency,
        pcm_policy,
        pcm_format,
        pcm_consumer_diag,
        pcm_conservation,
    ):
        if not isinstance(_block, dict):
            _block = {}
    if not isinstance(pcm_counters, dict):
        pcm_counters = {}
    if not isinstance(pcm_queue, dict):
        pcm_queue = {}
    if not isinstance(pcm_latency, dict):
        pcm_latency = {}
    if not isinstance(pcm_policy, dict):
        pcm_policy = {}
    if not isinstance(pcm_format, dict):
        pcm_format = {}
    if not isinstance(pcm_consumer_diag, dict):
        pcm_consumer_diag = {}
    if not isinstance(pcm_conservation, dict):
        pcm_conservation = {}
    bridge_close = close_result.get("bridge_close", {})
    if not isinstance(bridge_close, dict):
        bridge_close = {}
    device_transition = close_result.get("device_transition", {})
    if not isinstance(device_transition, dict):
        device_transition = {}
    accepted_samples = int(
        device_metrics.get("accepted_samples_pushed_total", 0) or 0
    )
    consumed_total = int(device_metrics.get("consumed_frames_total", 0) or 0)
    lip_reset_events = int(device_counters.get("lip_reset_events", 0) or 0)
    lip_max_value = float(device_diag.get("lip_max_value", 0.0) or 0.0)
    rebuild_total = (
        int(device_counters.get("route_switches", 0) or 0)
        + int(device_counters.get("reconnects", 0) or 0)
        + int(device_counters.get("interrupt_starts", 0) or 0)
        + int(device_counters.get("format_changes", 0) or 0)
    )
    device_cleanup_errors = int(
        device_counters.get("cleanup_errors", 0) or 0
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
        "device_cleanup_errors": device_cleanup_errors,
        "duplicate_close": bool(
            runtime.close(timeout_ms=1000).get("duplicate", False)
        )
        if runtime.closed
        else False,
        "auto_state_after_close": auto_diag.get("state"),
    }
    thread_delta = end_thread_count - start_thread_count
    auto_tick_seconds = auto_tick_ms / 1000.0
    nominal_auto_ticks = max(
        1, int(math.floor(seconds / auto_tick_seconds))
    )
    loop_ms = max(0.0, loop_elapsed * 1000.0)
    nominal_loop_ticks = max(
        1, int(math.floor(loop_ms / auto_tick_ms + 1e-9))
    )
    progress_req = v16_progress_requirements(seconds)
    progress_regime = str(progress_req["regime"])
    required_progress_ratio = float(progress_req["required_ratio"])
    max_skip_loss_ratio = float(progress_req["max_skip_loss_ratio"])
    min_auto_ticks = max(
        1,
        int(math.floor(nominal_loop_ticks * required_progress_ratio)),
    )
    nominal_host_iters = max(
        1, int(math.floor(seconds / host_poll_s))
    )
    min_host_iters = max(
        1,
        min(
            int(math.floor(nominal_host_iters * 0.25)),
            max(1, int(math.floor(loop_elapsed * 5.0))),
        ),
    )
    expected_cycles_min = max(
        0, int(math.floor(seconds / resolved_cycle + 1e-9)) - 1
    )
    expected_notifications_min = expected_cycles_min * 5
    expected_action_receipts_consuming = expected_cycles_min * 4
    host_gap_limit_s = max(2.0, host_poll_s * 20.0)
    max_lateness_limit_s = max_lateness_ms / 1000.0
    max_item_interval_limit_s = max_item_interval_ms / 1000.0
    auto_ticks_executed = int(
        runtime_counters.get("auto_ticks_executed", 0) or 0
    )
    output_dropped_total = int(
        output_diag.get("dropped_total", 0) or 0
    )
    output_capacity = int(
        output_queue.get("capacity", max_output_pending) or 0
    )
    output_peak = int(output_queue.get("peak", 0) or 0)
    output_current = int(output_queue.get("current", 0) or 0)
    critical_evicted = int(
        output_diag.get("critical_evicted", 0) or 0
    )
    output_faults = int(output_diag.get("faults", 0) or 0)
    output_stale_dropped = int(
        output_diag.get("stale_dropped", 0) or 0
    )
    min_output_advances = max(
        1,
        min(min_auto_ticks, max(1, int(math.floor(loop_elapsed * 5.0)))),
    )
    resync_skipped_ticks = int(
        auto_diag.get("resync_skipped_ticks", 0) or 0
    )
    backpressure_skipped_ticks = int(
        auto_diag.get("backpressure_skipped_ticks", 0) or 0
    )
    catchup_ticks = int(auto_diag.get("catchup_ticks", 0) or 0)
    skipped_ticks = resync_skipped_ticks + backpressure_skipped_ticks
    skipped_ticks_ratio = (
        skipped_ticks / float(nominal_loop_ticks)
        if nominal_loop_ticks > 0
        else 0.0
    )
    tick_wall_ratio = (
        auto_ticks_executed / float(nominal_loop_ticks)
        if nominal_loop_ticks > 0
        else 0.0
    )
    expected_advance_ms_from_ticks = auto_ticks_executed * auto_tick_ms
    auto_advance_wall_ratio = (
        device_advance_ms_total / loop_ms if loop_ms > 0.0 else 0.0
    )
    advance_ms_matches_ticks = (
        device_advance_ms_total == expected_advance_ms_from_ticks
    )
    unaccounted_loss_ticks = max(
        0,
        nominal_loop_ticks - auto_ticks_executed - skipped_ticks,
    )
    expected_keys = set(expected_receipts)
    observed_keys = set(observed_receipts)
    missing_keys = expected_keys - observed_keys
    unexpected_keys = observed_keys - expected_keys
    mismatched_keys = {
        key
        for key in expected_keys & observed_keys
        if expected_receipts[key] != observed_receipts[key]
    }
    matched_keys = (expected_keys & observed_keys) - mismatched_keys
    action_matched_keys = action_expected_keys & matched_keys
    completed_matched_keys = completed_expected_keys & matched_keys
    close_matched_keys = close_expected_keys & matched_keys
    receipt_verification_bounded = (
        not expected_receipt_overflow
        and not observed_receipt_overflow
        and len(expected_receipts) <= RECEIPT_VERIFY_LEDGER_CAPACITY
        and len(observed_receipts) <= RECEIPT_VERIFY_LEDGER_CAPACITY
    )
    receipt_report = {
        "identity": "(generation, playback_id)",
        "ledger_capacity": RECEIPT_VERIFY_LEDGER_CAPACITY,
        "expected_unique": len(expected_receipts),
        "observed_unique": len(observed_receipts),
        "observed_entries": observed_receipt_entries,
        "device_terminal_receipts_total": device_terminal_receipts_total,
        "matched": len(matched_keys),
        "missing_count": len(missing_keys),
        "unexpected_count": len(unexpected_keys),
        "duplicate_observed": duplicate_observed_receipts,
        "field_mismatch_count": len(mismatched_keys),
        "conflicts": receipt_conflicts,
        "expected_origins": dict(expected_origin_counts),
        "action_expected": len(action_expected_keys),
        "action_matched": len(action_matched_keys),
        "action_unresolved": action_unresolved_count,
        "completed_expected": len(completed_expected_keys),
        "completed_matched": len(completed_matched_keys),
        "close_expected": len(close_expected_keys),
        "close_matched": len(close_matched_keys),
        "missing_keys_sample": [
            [key[0], key[1]] for key in sorted(missing_keys)[:8]
        ],
        "unexpected_keys_sample": [
            [key[0], key[1]] for key in sorted(unexpected_keys)[:8]
        ],
        "mismatch_keys_sample": [
            [key[0], key[1]] for key in sorted(mismatched_keys)[:8]
        ],
        "bounded": receipt_verification_bounded,
        "overflowed": bool(
            expected_receipt_overflow or observed_receipt_overflow
        ),
    }
    # V17 PCM frame/byte/sample and terminal-receipt link accounting.
    pcm_link_entries = 0
    pcm_link_aligned = 0
    pcm_link_missing = 0
    pcm_link_mismatched = 0
    for ref_seq, ref_identities in pcm_terminal_refs.items():
        entries = len(ref_identities)
        pcm_link_entries += entries
        receipt_keys = pcm_critical_receipts.get(ref_seq)
        if not isinstance(receipt_keys, set):
            pcm_link_missing += entries
            continue
        for identity in ref_identities:
            if identity in receipt_keys:
                pcm_link_aligned += 1
            else:
                pcm_link_mismatched += 1
    pcm_link_overflowed = bool(
        pcm_terminal_ref_overflow or pcm_critical_receipt_overflow
    )
    pcm_configured_latency_ms = (
        int(
            max_pcm_latency_ms
            if max_pcm_latency_ms is not None
            else max_pcm_pending * 10
        )
        if pcm_output
        else 0
    )
    pcm_rt_frames_rendered = int(
        pcm_counters.get("frames_rendered", 0) or 0
    )
    pcm_rt_frames_emitted = int(
        pcm_counters.get("frames_emitted", 0) or 0
    )
    pcm_rt_chunks_emitted = int(
        pcm_counters.get("chunks_emitted", 0) or 0
    )
    pcm_rt_frames_consumed = int(
        pcm_counters.get("frames_consumed", 0) or 0
    )
    pcm_rt_chunks_consumed = int(
        pcm_counters.get("chunks_consumed", 0) or 0
    )
    pcm_rt_source_rendered = int(
        pcm_counters.get("source_frames_rendered", 0) or 0
    )
    pcm_rt_silence_rendered = int(
        pcm_counters.get("silence_frames_rendered", 0) or 0
    )
    pcm_rt_source_consumed = int(
        pcm_counters.get("source_frames_consumed", 0) or 0
    )
    pcm_rt_silence_consumed = int(
        pcm_counters.get("silence_frames_consumed", 0) or 0
    )
    pcm_rt_frames_dropped = int(
        pcm_counters.get("frames_dropped", 0) or 0
    )
    pcm_rt_chunks_dropped = int(
        pcm_counters.get("chunks_dropped", 0) or 0
    )
    pcm_rt_source_dropped = int(
        pcm_counters.get("source_frames_dropped", 0) or 0
    )
    pcm_rt_silence_dropped = int(
        pcm_counters.get("silence_frames_dropped", 0) or 0
    )
    pcm_rt_overflow = int(
        pcm_counters.get("chunks_dropped_overflow", 0) or 0
    )
    pcm_rt_expired = int(
        pcm_counters.get("chunks_dropped_expired", 0) or 0
    )
    pcm_rt_stale = int(
        pcm_counters.get("chunks_dropped_stale", 0) or 0
    )
    pcm_rt_capture = int(
        pcm_counters.get("chunks_dropped_capture", 0) or 0
    )
    pcm_rt_discontinuities = int(
        pcm_counters.get("discontinuities", 0) or 0
    )
    pcm_rt_observer_errors = int(
        pcm_counters.get("observer_errors", 0) or 0
    )
    pcm_capacity = int(
        pcm_queue.get("capacity_chunks", 0) or 0
    )
    pcm_peak_chunks = int(pcm_queue.get("peak_chunks", 0) or 0)
    pcm_current_chunks = int(pcm_queue.get("current_chunks", 0) or 0)
    pcm_capacity_bytes = int(
        pcm_queue.get("capacity_bytes", 0) or 0
    )
    pcm_peak_bytes = int(pcm_queue.get("peak_bytes", 0) or 0)
    pcm_current_bytes = int(pcm_queue.get("current_bytes", 0) or 0)
    pcm_queued_frames = int(
        pcm_conservation.get("queued_frames", 0) or 0
    )
    pcm_limit_ms = int(pcm_latency.get("limit_ms", 0) or 0)
    pcm_max_delivered_age_s = float(
        pcm_latency.get("max_delivered_age_s", 0.0) or 0.0
    )
    pcm_consumed_matches_runtime = (
        pcm_rt_frames_consumed == pcm_frames_consumed
        and pcm_rt_chunks_consumed == pcm_chunks_consumed
        and pcm_rt_source_consumed == pcm_source_frames_consumed
        and pcm_rt_silence_consumed == pcm_silence_frames_consumed
    )
    pcm_bytes_samples_conserved = (
        pcm_bytes_consumed
        == pcm_frames_consumed * 2  # mono PCM16LE = 2 bytes/sample
        and pcm_samples_consumed == pcm_frames_consumed
        and pcm_source_frames_consumed + pcm_silence_frames_consumed
        == pcm_frames_consumed
    )
    pcm_runtime_conservation_ok = (
        bool(pcm_conservation.get("frames_balanced", False))
        and bool(pcm_conservation.get("source_frames_balanced", False))
        and bool(pcm_conservation.get("silence_frames_balanced", False))
        and bool(pcm_conservation.get("chunks_balanced", False))
        and pcm_queued_frames == 0
        and pcm_current_chunks == 0
        and pcm_current_bytes == 0
        and pcm_rt_frames_rendered
        == pcm_rt_frames_consumed + pcm_rt_frames_dropped
        and pcm_rt_source_rendered
        == pcm_rt_source_consumed + pcm_rt_source_dropped
        and pcm_rt_silence_rendered
        == pcm_rt_silence_consumed + pcm_rt_silence_dropped
        and pcm_rt_chunks_dropped
        == pcm_rt_overflow
        + pcm_rt_expired
        + pcm_rt_stale
        + pcm_rt_capture
        and pcm_rt_frames_dropped
        == pcm_rt_source_dropped + pcm_rt_silence_dropped
        and pcm_rt_frames_emitted
        == pcm_rt_frames_consumed
        + pcm_rt_frames_dropped
        - (pcm_rt_frames_rendered - pcm_rt_frames_emitted)
        and pcm_rt_chunks_emitted
        == pcm_rt_chunks_consumed
        + pcm_current_chunks
        + (pcm_rt_chunks_dropped - pcm_rt_capture)
        and pcm_rt_observer_errors == 0
    )
    pcm_queue_bounded_latency_ok = (
        pcm_capacity == max_pcm_pending
        and pcm_peak_chunks <= pcm_capacity
        and pcm_capacity_bytes
        == max_pcm_pending * PCM_FRAME_BYTES
        and pcm_peak_bytes <= pcm_capacity_bytes
        and pcm_limit_ms == pcm_configured_latency_ms
        and pcm_max_delivered_age_s
        <= (pcm_configured_latency_ms / 1000.0) + 1e-6
        and bool(pcm_consumer_diag.get("single_owner", False))
        and pcm_consumer_diag.get("active") is False
        and int(pcm_consumer_diag.get("releases_total", 0) or 0) >= 1
        and pcm_consumer is not None
        and not pcm_consumer.active
    )
    pcm_slow_expected_excess = 0.0
    if pcm_slow_consumer_ms > 0:
        expected_produced_frames = nominal_auto_ticks * (
            auto_tick_ms // 10
        )
        expected_consumed_upper = loop_elapsed / (
            pcm_slow_consumer_ms / 1000.0
        )
        pcm_slow_expected_excess = (
            expected_produced_frames
            - expected_consumed_upper
            - max_pcm_pending
        )
    pcm_slow_observable_ok = (
        pcm_rt_discontinuities == pcm_discontinuities_consumed
        and (
            pcm_slow_consumer_ms == 0
            or pcm_slow_expected_excess <= 0.0
            or (
                pcm_rt_chunks_dropped >= 1
                and pcm_discontinuities_consumed >= 1
            )
        )
    )
    pcm_terminal_alignment_ok = (
        not pcm_link_overflowed
        and pcm_terminal_missing_output_seq == 0
        and pcm_link_missing == 0
        and pcm_link_mismatched == 0
        and pcm_link_aligned == pcm_link_entries
        and (
            pcm_slow_consumer_ms > 0
            or (
                pcm_terminal_frames_consumed >= 1
                and pcm_link_entries >= 1
            )
        )
    )
    pcm_consuming_valid_ok = (
        bool(pcm_diag.get("enabled", False))
        and bool(pcm_policy.get("offline_only", False))
        and pcm_policy.get("hardware_playback") is False
        and pcm_policy.get("simulated_pcm") is False
        and pcm_policy.get("raw_pcm_in_diagnostics") is False
        and pcm_diag.get("schema") == PCM_DIAGNOSTICS_SCHEMA
        and pcm_format.get("sample_rate") == PCM_SAMPLE_RATE
        and pcm_format.get("channels") == 1
        and pcm_format.get("sample_width_bytes") == 2
        and pcm_format.get("encoding") == "pcm_s16le"
        and pcm_format.get("frames_per_chunk") == PCM_FRAME_FRAMES
        and pcm_format.get("bytes_per_chunk") == PCM_FRAME_BYTES
        and pcm_frames_consumed > 0
        and pcm_bytes_consumed > 0
        and pcm_source_frames_consumed > 0
        and pcm_active_nonzero_chunks > 0
        and pcm_invalid_frames == 0
        and pcm_tail_violations == 0
        and pcm_sample_clock_violations == 0
        and pcm_output_alignment_mismatches == 0
        and (
            slow_consumer_ms > 0
            or pcm_output_alignment_checks > 0
        )
    )
    if pcm_output:
        pcm_report: Dict[str, object] = {
            "enabled": True,
            "schema": PCM_DIAGNOSTICS_SCHEMA,
            "frame_schema": PCM_FRAME_SCHEMA,
            "format": pcm_format,
            "policy": pcm_policy,
            "config": {
                "max_pcm_pending": max_pcm_pending,
                "pcm_slow_consumer_ms": pcm_slow_consumer_ms,
                "max_pcm_latency_ms": max_pcm_latency_ms,
                "latency_limit_ms": pcm_configured_latency_ms,
                "pcm_consume_interval_ms": int(
                    round(pcm_consume_interval_s * 1000)
                ),
                "slow_expected_excess_frames": round(
                    pcm_slow_expected_excess, 3
                ),
            },
            "consumed": {
                "chunks": pcm_chunks_consumed,
                "frames": pcm_frames_consumed,
                "bytes": pcm_bytes_consumed,
                "samples": pcm_samples_consumed,
                "source_frames": pcm_source_frames_consumed,
                "silence_frames": pcm_silence_frames_consumed,
                "active_nonzero_chunks": pcm_active_nonzero_chunks,
                "silence_tail_zero_chunks": (
                    pcm_silence_tail_zero_chunks
                ),
                "terminal_frames": pcm_terminal_frames_consumed,
                "terminal_missing_output_seq": (
                    pcm_terminal_missing_output_seq
                ),
                "discontinuities": pcm_discontinuities_consumed,
                "invalid_frames": pcm_invalid_frames,
                "tail_violations": pcm_tail_violations,
                "sample_clock_violations": pcm_sample_clock_violations,
                "output_alignment_checks": pcm_output_alignment_checks,
                "output_alignment_mismatches": (
                    pcm_output_alignment_mismatches
                ),
            },
            "queue": pcm_queue,
            "latency": pcm_latency,
            "counters": pcm_counters,
            "conservation": pcm_conservation,
            "consumer": pcm_consumer_diag,
            "terminal_links": {
                "ledger_capacity": PCM_LINK_LEDGER_CAPACITY,
                "critical_items_tracked": len(pcm_critical_receipts),
                "referenced_output_items": len(pcm_terminal_refs),
                "entries": pcm_link_entries,
                "aligned": pcm_link_aligned,
                "missing": pcm_link_missing,
                "mismatched": pcm_link_mismatched,
                "bounded": not pcm_link_overflowed,
                "overflowed": pcm_link_overflowed,
            },
            "runtime": pcm_diag,
        }
    else:
        pcm_report = {"enabled": False}

    pass_conditions = {
        "wall_elapsed_at_least_requested": loop_elapsed >= seconds,
        "host_loop_progress_density": (
            host_iterations >= min_host_iters
            and max_host_gap_s is not None
            and max_host_gap_s <= host_gap_limit_s
        ),
        "auto_ticks_duration_density": (
            auto_ticks_executed >= min_auto_ticks
        ),
        "auto_progress_wallclock_ratio": (
            tick_wall_ratio >= required_progress_ratio
            and auto_advance_wall_ratio >= required_progress_ratio
        ),
        "auto_advance_ms_matches_ticks": advance_ms_matches_ticks,
        "auto_skip_loss_bounded": (
            skipped_ticks_ratio <= max_skip_loss_ratio
        ),
        "output_consumption_progress": (
            output_items_consumed > 0
            and advance_items_consumed >= min_output_advances
            and critical_items_consumed > 0
        ),
        "real_rendered_and_mapped_progress": (
            rendered_frames_consumed > 0
            and mapped_source_frames_consumed > 0
            and accepted_samples > 0
            and push_accepted_total > 0
        ),
        "consuming_receipts_crosscheck": (
            action_receipts_consuming
            >= max(1, expected_action_receipts_consuming)
            and action_receipt_consumed_total > 0
            and action_receipt_zero == 0
            and output_receipts_consuming > 0
            and output_receipt_consumed_total > 0
            and output_receipt_zero == 0
            and consumed_total > 0
        ),
        "action_receipts_verified": (
            len(action_expected_keys) >= 1
            and action_unresolved_count == 0
            and len(action_matched_keys) == len(action_expected_keys)
        ),
        "natural_completion_receipts_verified": (
            len(completed_expected_keys) >= 1
            and len(completed_matched_keys)
            == len(completed_expected_keys)
        ),
        "close_receipts_verified": (
            len(close_expected_keys) >= 1
            and len(close_matched_keys) == len(close_expected_keys)
        ),
        "receipt_count_conservation": (
            len(expected_receipts) > 0
            and len(expected_receipts)
            == device_terminal_receipts_total
            == observed_receipt_entries
            == len(observed_receipts)
            == len(matched_keys)
        ),
        "receipts_missing_none": len(missing_keys) == 0,
        "receipts_unexpected_none": len(unexpected_keys) == 0,
        "receipts_fields_match": (
            len(mismatched_keys) == 0
            and duplicate_observed_receipts == 0
            and receipt_conflicts == 0
        ),
        "receipt_verification_bounded": receipt_verification_bounded,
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
        "native_output_transitions_present": (
            rebuild_total >= 1
            and normalized_kinds.get("route_changed", 0) >= 1
            and normalized_kinds.get("same_name_reconnect", 0) >= 1
            and normalized_kinds.get("system_interrupt", 0) >= 1
            and normalized_kinds.get("system_resume", 0) >= 1
            and transition_items_consumed >= 1
        ),
        "lip_progress_and_reset": (
            (lip_peak_consumed > 0.0 or lip_max_value > 0.0)
            and lip_reset_events >= 1
            and terminal_lip_nonzero == 0
        ),
        "auto_clock_bounded": (
            bool(auto_diag.get("enabled", False))
            and auto_diag.get("fault_code") is None
            and int(auto_diag.get("faults", 0) or 0) == 0
            and int(auto_diag.get("tick_errors", 0) or 0) == 0
            and float(auto_diag.get("max_lateness_s", 0.0) or 0.0)
            <= max_lateness_limit_s
            and max_item_interval_s is not None
            and max_item_interval_s <= max_item_interval_limit_s
        ),
        "output_queue_bounded_critical_safe": (
            bool(output_diag.get("enabled", False))
            and output_capacity == max_output_pending
            and output_current <= max_output_pending
            and output_peak <= max_output_pending
            and critical_evicted == 0
            and output_faults == 0
            and int(output_diag.get("emitted", 0) or 0) > 0
            and (
                slow_consumer_ms == 0
                or output_dropped_total >= 1
            )
        ),
        "runtime_queue_and_bridge_bounded": (
            int(runtime_queue.get("current", 0) or 0) == 0
            and int(runtime_queue.get("peak", 0) or 0)
            <= max_pending_commands
            and int(
                runtime_counters.get("queue_full_backpressure", 0) or 0
            )
            == 0
            and not bool(runtime_snapshot.get("bridge_failed", False))
            and int(bridge_counters.get("reliability_losses", 0) or 0)
            == 0
            and int(bridge_counters.get("queue_overflow_drops", 0) or 0)
            == 0
        ),
        "cleanup_complete": (
            cleanup["runtime_closed"]
            and cleanup["close_cleanup_ok"]
            and cleanup["close_error"] is None
            and cleanup["worker_thread_exited"]
            and not cleanup["worker_thread_alive_after"]
            and not cleanup["worker_thread_present_after"]
            and cleanup["child_process_cleanup_ok"]
            and cleanup["device_closed"]
            and cleanup["device_cleanup_errors"] == 0
            and cleanup["duplicate_close"]
            and cleanup["auto_state_after_close"] == "closed"
        ),
        "threads_cleaned": thread_delta <= 0,
        "fds_bounded": fd_delta is None or fd_delta <= 2,
        "rss_bounded": rss_delta <= float(max_rss_delta_kib),
        "cpu_bounded": cpu_ratio <= float(max_cpu_ratio),
        "no_errors": (
            len(errors) == 0
            and start_error is None
            and close_error is None
        ),
    }
    if pcm_output:
        pass_conditions.update(
            {
                "pcm_output_consuming_valid_frames": (
                    pcm_consuming_valid_ok
                ),
                "pcm_consumer_single_owner_and_closed": (
                    pcm_queue_bounded_latency_ok
                ),
                "pcm_frame_sample_conservation": (
                    pcm_consumed_matches_runtime
                    and pcm_bytes_samples_conserved
                    and pcm_runtime_conservation_ok
                ),
                "pcm_slow_consumer_drop_discontinuity": (
                    pcm_slow_observable_ok
                ),
                "pcm_terminal_receipt_alignment": (
                    pcm_terminal_alignment_ok
                ),
            }
        )
    failed_conditions = [
        key for key, value in pass_conditions.items() if not value
    ]
    return {
        "schema": (
            V17_STABILITY_SCHEMA if pcm_output else V16_STABILITY_SCHEMA
        ),
        "ok": not failed_conditions,
        "backend": V17_BACKEND if pcm_output else V16_BACKEND,
        "started_utc": started_utc,
        "ended_utc": ended_utc,
        "requested_seconds": seconds,
        "monotonic_elapsed_s": round(wall_elapsed, 6),
        "loop_elapsed_s": round(loop_elapsed, 6),
        "config": {
            "cycle_seconds": round(resolved_cycle, 6),
            "auto_tick_ms": auto_tick_ms,
            "host_poll_ms": host_poll_ms,
            "slow_consumer_ms": slow_consumer_ms,
            "source_seed": source_seed,
            "max_pending_commands": max_pending_commands,
            "max_output_pending": max_output_pending,
            "auto_max_catchup_ticks": auto_max_catchup_ticks,
            "auto_long_pause_ms": auto_long_pause_ms,
            "idle_poll_ms": idle_poll_ms,
            "max_cpu_ratio": float(max_cpu_ratio),
            "max_rss_delta_kib": float(max_rss_delta_kib),
            "max_lateness_ms": max_lateness_ms,
            "max_item_interval_ms": max_item_interval_ms,
            "pcm_output": pcm_output,
            "max_pcm_pending": max_pcm_pending,
            "pcm_slow_consumer_ms": pcm_slow_consumer_ms,
            "max_pcm_latency_ms": max_pcm_latency_ms,
            "pcm_latency_limit_ms": pcm_configured_latency_ms,
            "host_manual_advance_calls": 0,
        },
        "resources": {
            "cpu_user_s": round(cpu_user, 6),
            "cpu_system_s": round(cpu_system, 6),
            "cpu_ratio": round(cpu_ratio, 6),
            "max_cpu_ratio": float(max_cpu_ratio),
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
        "host": {
            "iterations": host_iterations,
            "min_iterations_required": min_host_iters,
            "nominal_iterations": nominal_host_iters,
            "max_gap_s": (
                round(max_host_gap_s, 6)
                if max_host_gap_s is not None
                else None
            ),
            "gap_limit_s": round(host_gap_limit_s, 6),
            "turns_started": turn_seq,
            "push_calls": push_calls,
            "push_accepted_total": push_accepted_total,
            "manual_advance_calls": 0,
        },
        "progress": {
            "progress_regime": progress_regime,
            "required_progress_ratio": required_progress_ratio,
            "max_skip_loss_ratio": max_skip_loss_ratio,
            "auto_ticks_executed": auto_ticks_executed,
            "nominal_auto_ticks": nominal_auto_ticks,
            "nominal_loop_ticks": nominal_loop_ticks,
            "min_auto_ticks_required": min_auto_ticks,
            "tick_wall_ratio": round(tick_wall_ratio, 6),
            "device_advance_ms_total": device_advance_ms_total,
            "expected_advance_ms_from_ticks": expected_advance_ms_from_ticks,
            "auto_advance_wall_ratio": round(
                auto_advance_wall_ratio, 6
            ),
            "advance_ms_matches_ticks": advance_ms_matches_ticks,
            "resync_skipped_ticks": resync_skipped_ticks,
            "backpressure_skipped_ticks": backpressure_skipped_ticks,
            "skipped_ticks_ratio": round(skipped_ticks_ratio, 6),
            "catchup_ticks": catchup_ticks,
            "unaccounted_loss_ticks": unaccounted_loss_ticks,
            "baseline_resets": int(
                auto_diag.get("baseline_resets", 0) or 0
            ),
            "generation_resets": int(
                auto_diag.get("generation_resets", 0) or 0
            ),
            "playback_resets": int(
                auto_diag.get("playback_resets", 0) or 0
            ),
            "output_items_consumed": output_items_consumed,
            "advance_items_consumed": advance_items_consumed,
            "min_advance_items_required": min_output_advances,
            "terminal_items_consumed": terminal_items_consumed,
            "transition_items_consumed": transition_items_consumed,
            "critical_items_consumed": critical_items_consumed,
            "rendered_frames_24k_consumed": rendered_frames_consumed,
            "mapped_source_frames_consumed": mapped_source_frames_consumed,
            "consumed_frames_total": consumed_total,
            "action_receipts_consuming": action_receipts_consuming,
            "action_receipt_consumed_total": action_receipt_consumed_total,
            "action_receipt_min_consumed": action_receipt_min_consumed,
            "action_receipt_expected_zero": action_receipt_zero,
            "output_receipts_consuming": output_receipts_consuming,
            "output_receipt_consumed_total": output_receipt_consumed_total,
            "output_receipt_min_consumed": output_receipt_min_consumed,
            "output_receipt_zero": output_receipt_zero,
            "cycle_actions": cycle_actions,
            "expected_cycles_min": expected_cycles_min,
            "expected_action_receipts_consuming": (
                expected_action_receipts_consuming
            ),
            "native_notifications": native_notifications,
            "native_applied": native_applied,
            "native_held": native_held,
            "expected_native_notifications_min": (
                expected_notifications_min
            ),
            "rebuilds_total": rebuild_total,
            "lip_reset_events": lip_reset_events,
            "lip_max_value_device": round(lip_max_value, 6),
            "lip_peak_consumed": round(lip_peak_consumed, 6),
            "terminal_lip_nonzero": terminal_lip_nonzero,
            "normalized_kinds": normalized_kinds,
            "origins": origins,
        },
        "clock": {
            "max_lateness_s": round(
                float(auto_diag.get("max_lateness_s", 0.0) or 0.0), 6
            ),
            "last_lateness_s": round(
                float(auto_diag.get("last_lateness_s", 0.0) or 0.0), 6
            ),
            "max_lateness_limit_s": round(max_lateness_limit_s, 6),
            "max_item_interval_s": (
                round(max_item_interval_s, 6)
                if max_item_interval_s is not None
                else None
            ),
            "max_item_interval_limit_s": round(
                max_item_interval_limit_s, 6
            ),
            "auto_fault_code": auto_diag.get("fault_code"),
            "auto_faults": int(auto_diag.get("faults", 0) or 0),
            "clock_faults": int(auto_diag.get("clock_faults", 0) or 0),
            "tick_errors": int(auto_diag.get("tick_errors", 0) or 0),
            "catchup_ticks": int(auto_diag.get("catchup_ticks", 0) or 0),
            "resync_skipped_ticks": int(
                auto_diag.get("resync_skipped_ticks", 0) or 0
            ),
            "backpressure_skipped_ticks": int(
                auto_diag.get("backpressure_skipped_ticks", 0) or 0
            ),
            "baseline_resets": int(
                auto_diag.get("baseline_resets", 0) or 0
            ),
            "generation_resets": int(
                auto_diag.get("generation_resets", 0) or 0
            ),
            "playback_resets": int(
                auto_diag.get("playback_resets", 0) or 0
            ),
            "last_device_clock_ms": auto_diag.get(
                "last_device_clock_ms"
            ),
            "last_baseline_reason": auto_diag.get(
                "last_baseline_reason"
            ),
        },
        "receipts": receipt_report,
        "pcm": pcm_report,
        "output": {
            "item_schema": OUTPUT_ITEM_SCHEMA,
            "capacity": output_capacity,
            "current_at_close": output_current,
            "peak": output_peak,
            "emitted": int(output_diag.get("emitted", 0) or 0),
            "consumed": output_items_consumed,
            "dropped_total": output_dropped_total,
            "dropped_oldest_normal": int(
                output_diag.get("dropped_oldest_normal", 0) or 0
            ),
            "dropped_incoming_normal": int(
                output_diag.get("dropped_incoming_normal", 0) or 0
            ),
            "evicted_normal_for_critical": int(
                output_diag.get("evicted_normal_for_critical", 0) or 0
            ),
            "stale_dropped": output_stale_dropped,
            "critical_evicted": critical_evicted,
            "faults": output_faults,
            "last_seq": int(output_diag.get("last_seq", 0) or 0),
            "runtime_receipt_ledger": output_diag.get("receipts", {}),
            "raw_content_stored": False,
        },
        "auto": auto_diag,
        "cleanup": cleanup,
        "errors": list(errors),
        "pass_conditions": pass_conditions,
        "failed_conditions": failed_conditions,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V16 offline real-monotonic auto-drive stability"
    )
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--cycle-seconds", type=float, default=None)
    parser.add_argument("--auto-tick-ms", type=int, default=10)
    parser.add_argument("--host-poll-ms", type=int, default=20)
    parser.add_argument("--slow-consumer-ms", type=int, default=0)
    parser.add_argument("--helper-path", default=None)
    parser.add_argument("--source-seed", type=int, default=16)
    parser.add_argument("--max-pending", type=int, default=16)
    parser.add_argument("--max-output-pending", type=int, default=64)
    parser.add_argument("--max-catchup-ticks", type=int, default=4)
    parser.add_argument("--long-pause-ms", type=int, default=1000)
    parser.add_argument("--idle-poll-ms", type=int, default=5)
    parser.add_argument("--max-cpu-ratio", type=float, default=0.8)
    parser.add_argument(
        "--max-rss-delta-kib", type=float, default=64.0 * 1024.0
    )
    parser.add_argument("--max-lateness-ms", type=int, default=500)
    parser.add_argument("--max-item-interval-ms", type=int, default=5000)
    parser.add_argument(
        "--pcm-output",
        action="store_true",
        help="enable V17 opt-in actual-rendered PCM output stream",
    )
    parser.add_argument("--max-pcm-pending", type=int, default=64)
    parser.add_argument("--pcm-slow-consumer-ms", type=int, default=0)
    parser.add_argument("--max-pcm-latency-ms", type=int, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    report = run_v16_stability(
        seconds=args.seconds,
        cycle_seconds=args.cycle_seconds,
        auto_tick_ms=args.auto_tick_ms,
        host_poll_ms=args.host_poll_ms,
        slow_consumer_ms=args.slow_consumer_ms,
        helper_path=args.helper_path,
        source_seed=args.source_seed,
        max_pending_commands=args.max_pending,
        max_output_pending=args.max_output_pending,
        auto_max_catchup_ticks=args.max_catchup_ticks,
        auto_long_pause_ms=args.long_pause_ms,
        idle_poll_ms=args.idle_poll_ms,
        max_cpu_ratio=args.max_cpu_ratio,
        max_rss_delta_kib=args.max_rss_delta_kib,
        max_lateness_ms=args.max_lateness_ms,
        max_item_interval_ms=args.max_item_interval_ms,
        pcm_output=args.pcm_output,
        max_pcm_pending=args.max_pcm_pending,
        pcm_slow_consumer_ms=args.pcm_slow_consumer_ms,
        max_pcm_latency_ms=args.max_pcm_latency_ms,
    )
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        progress = report["progress"]
        output = report["output"]
        cleanup = report["cleanup"]
        pcm = report.get("pcm", {})
        pcm_text = ""
        if isinstance(pcm, dict) and pcm.get("enabled"):
            pcm_consumed = pcm.get("consumed", {})
            pcm_counters = pcm.get("counters", {})
            pcm_text = " pcm_frames=%s pcm_dropped=%s pcm_disc=%s" % (
                pcm_consumed.get("frames", 0),
                pcm_counters.get("chunks_dropped", 0),
                pcm_consumed.get("discontinuities", 0),
            )
        print(
            "V%s stability %s: elapsed=%.3fs auto_ticks=%s "
            "advance_items=%s receipts=%s output_dropped=%s%s "
            "failed=%s cleanup=%s"
            % (
                "17" if report.get("schema") == V17_STABILITY_SCHEMA else "16",
                "OK" if report["ok"] else "FAILED",
                report["monotonic_elapsed_s"],
                progress["auto_ticks_executed"],
                progress["advance_items_consumed"],
                progress["action_receipts_consuming"],
                output["dropped_total"],
                pcm_text,
                ",".join(report["failed_conditions"]) or "-",
                cleanup["child_process_cleanup_ok"],
            )
        )
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
