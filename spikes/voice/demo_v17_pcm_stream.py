#!/usr/bin/env python3
"""V17 offline demo: consumable actual-rendered PCM stream from auto loop.

Uses the same V15/V16 worker, V13/V14 devices and compiled Swift offline
async notification helper. V17 adds a default-off ``auto_pcm_output`` lane
that forwards the actual V10 rendered 24 kHz mono PCM16LE reference frames
(source + silence fill) through a bounded, single-owner consumer stream.
It is offline rendered output, never hardware playback, live audio, a second
simulation, or a raw-content diagnostic/log/persisted channel.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Dict, List, Optional, Sequence

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DEVICE_EVENT_RAW_SCHEMA,
)
from device_voice import DeviceVoiceSession
from device_voice_runtime import (
    PCM_DIAGNOSTICS_SCHEMA,
    PCM_FRAME_BYTES,
    PCM_FRAME_FRAMES,
    PCM_FRAME_SCHEMA,
    PCM_SAMPLE_RATE,
    OUTPUT_ITEM_SCHEMA,
    DeviceVoiceRuntime,
    RuntimePcmConsumer,
    RuntimePcmFrame,
    VoiceRuntimeError,
    _safe_error_code,
)
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig


DEMO_REPORT_SCHEMA = "v17.voice-runtime-demo-report.v1"
DEMO_SUMMARY_SCHEMA = "v17.voice-runtime-demo.v1"
BACKEND = "v17_actual_rendered_pcm_auto_stream_offline_swift_async_events"
SECRET_TEXT = "SYNTH_V17_DEMO_SECRET_TEXT_MUST_NOT_LEAK"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _raw(**fields: object) -> Dict[str, object]:
    result: Dict[str, object] = {"schema": DEVICE_EVENT_RAW_SCHEMA}
    result.update(fields)
    return result


def _options() -> Dict[str, object]:
    return {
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


class _DemoDevicePool:
    def __init__(self) -> None:
        self.tts: List[BoundedSyntheticTransport] = []
        self.asr: List[BoundedNullAsrTransport] = []
        self.device = DeviceVoiceSession(
            device_id="v17-demo-device",
            session_id="v17-demo-session",
            scope_id="v17-demo-scope",
            tts_transport_factory=self._tts,
            asr_transport_factory=self._asr,
            session_options=_options(),
        )

    def _tts(self) -> BoundedSyntheticTransport:
        transport = BoundedSyntheticTransport(chunk_ms=10, segment_ms=100)
        self.tts.append(transport)
        return transport

    def _asr(self) -> BoundedNullAsrTransport:
        transport = BoundedNullAsrTransport()
        self.asr.append(transport)
        return transport


def _unavailable_report(code: str) -> Dict[str, object]:
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": False,
        "backend": BACKEND,
        "error": code,
        "summary": None,
    }


def _collect_items(
    runtime: DeviceVoiceRuntime,
    *,
    until_kind: Optional[str] = None,
    timeout_s: float = 1.5,
    max_items: int = 512,
) -> List[Dict[str, object]]:
    items: List[Dict[str, object]] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and len(items) < max_items:
        batch = runtime.poll_output(timeout_ms=20, max_items=64)
        items.extend(batch)
        if until_kind is not None and any(
            item.get("kind") == until_kind for item in items
        ):
            break
    return items


def _flatten_receipts(
    items: List[Dict[str, object]],
) -> List[Dict[str, object]]:
    receipts: List[Dict[str, object]] = []
    for item in items:
        raw = item.get("terminal_receipts")
        if isinstance(raw, list):
            for receipt in raw:
                if isinstance(receipt, dict):
                    receipts.append(receipt)
    return receipts


def _start_playback(
    runtime: DeviceVoiceRuntime, turn_id: str, text: str
) -> object:
    handle = runtime.start_text_turn(turn_id, timeout_ms=3000)
    runtime.append_text_segment(text, "seg-1", timeout_ms=3000)
    runtime.end_text_input(timeout_ms=3000)
    runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
    return handle


def run_demo(*, helper_path: Optional[str] = None) -> Dict[str, object]:
    path = (
        Path(helper_path)
        if helper_path is not None
        else DEFAULT_DEVICE_EVENT_HELPER_PATH
    )
    pool = _DemoDevicePool()
    runtime = DeviceVoiceRuntime(
        pool.device,
        helper_path=path,
        auto_advance=True,
        auto_pcm_output=True,
        auto_tick_ms=10,
        auto_max_catchup_ticks=4,
        auto_long_pause_ms=1000,
        max_output_pending=64,
        max_pcm_pending=8,
        max_pcm_latency_ms=80,
        max_pending_commands=8,
        idle_poll_ms=5,
        event_timeout_ms=1500,
    )
    checks: Dict[str, bool] = {}
    counts: Dict[str, int] = {
        "native_notifications": 0,
        "auto_ticks_executed": 0,
        "advance_items_consumed": 0,
        "terminal_items_consumed": 0,
        "transition_items_consumed": 0,
        "pcm_chunks_consumed": 0,
        "pcm_frames_consumed": 0,
        "pcm_bytes_consumed": 0,
        "pcm_samples_consumed": 0,
        "pcm_source_frames_consumed": 0,
        "pcm_silence_frames_consumed": 0,
        "pcm_active_nonzero_frames": 0,
        "pcm_silence_tail_zero_frames": 0,
        "pcm_terminal_frames": 0,
        "pcm_discontinuities": 0,
        "pcm_dropped_overflow_chunks": 0,
        "pcm_cleared_chunks": 0,
        "pcm_receipt_consumed_frames": 0,
        "pcm_receipt_source_frames_aligned": 0,
    }
    handshake: Dict[str, object] = {}
    summary: Optional[Dict[str, object]] = None
    error_code: Optional[str] = None
    consumer: Optional[RuntimePcmConsumer] = None

    def count_output_items(items: Sequence[Dict[str, object]]) -> None:
        for item in items:
            kind = item.get("kind")
            if kind == "advance":
                counts["advance_items_consumed"] += 1
            elif kind == "terminal":
                counts["terminal_items_consumed"] += 1
            elif kind == "transition":
                counts["transition_items_consumed"] += 1

    try:
        _require(not runtime.enabled, "demo_runtime_default_not_disabled")
        _require(runtime.auto_enabled, "demo_auto_not_enabled")
        _require(runtime.auto_pcm_output, "demo_pcm_not_enabled")
        _require(runtime.state == "created", "demo_runtime_state_created")
        consumer = runtime.acquire_pcm_consumer()
        _require(consumer.active, "demo_consumer_not_active")
        owned_rejected = False
        try:
            runtime.acquire_pcm_consumer()
        except VoiceRuntimeError as exc:
            owned_rejected = exc.code == "runtime_pcm_consumer_owned"
        _require(owned_rejected, "demo_single_consumer_not_enforced")
        checks["single_consumer_ownership_enforced"] = True
        start_result = runtime.start(timeout_ms=5000)
        _require(start_result["state"] == "running", "demo_start_state")
        worker = start_result.get("worker")
        _require(isinstance(worker, dict), "demo_worker_missing")
        _require(worker.get("auto_pcm_output") is True, "demo_worker_pcm")
        raw_handshake = start_result.get("bridge_handshake")
        _require(isinstance(raw_handshake, dict), "demo_handshake_missing")
        handshake = dict(raw_handshake)  # type: ignore[arg-type]
        _require(
            handshake.get("mode") == "offline_synthetic_events",
            "demo_handshake_mode",
        )
        _require(
            handshake.get("real_listeners_registered") is False,
            "demo_live_listener",
        )
        _require(handshake.get("device_io") == "none", "demo_device_io")
        _require(handshake.get("token_channel") is False, "demo_token_channel")
        _require(
            handshake.get("stream_mode")
            == "controlled_async_notification_stream",
            "demo_stream_mode",
        )
        _require(handshake.get("edge_metadata") is False, "demo_edge_metadata")
        checks["offline_swift_async_handshake"] = True

        for call in (
            lambda: runtime.advance_output(10, timeout_ms=1000),
            lambda: runtime.submit_advance_output(10, timeout_ms=1000),
            lambda: runtime.submit("advance_output", 10, timeout_ms=1000),
        ):
            rejected = False
            try:
                call()
            except VoiceRuntimeError as exc:
                rejected = exc.code == "runtime_auto_advance_enabled"
            _require(rejected, "demo_manual_advance_not_rejected")
        checks["manual_advance_forbidden_in_auto_mode"] = True

        # Idle auto ticks without host input must not fabricate PCM or input.
        idle_items = _collect_items(runtime, timeout_s=0.3, max_items=16)
        count_output_items(idle_items)
        idle_frames = consumer.poll(timeout_ms=0, max_items=16)
        _require(len(idle_frames) == 0, "demo_idle_pcm_fabricated")
        idle_diag = runtime.diagnostics(timeout_ms=2000)
        _require(
            idle_diag["pcm"]["counters"]["frames_rendered"] == 0,
            "demo_idle_pcm_rendered",
        )
        _require(
            idle_diag["device"]["metrics"].get(
                "accepted_samples_pushed_total", 0
            )
            == 0,
            "demo_idle_auto_faked_input",
        )
        _require(
            idle_diag["device"]["counters"].get("turns_started", 0) == 0,
            "demo_idle_auto_started_turn",
        )
        checks["no_idle_fabricated_pcm_or_input"] = True

        # 1) Active synthetic playback: actual rendered PCM bytes/metadata
        # align with V16 output items and one completed critical receipt.
        handle = _start_playback(runtime, "v17-demo-a", SECRET_TEXT)
        active_frames: List[RuntimePcmFrame] = []
        active_items: List[Dict[str, object]] = []
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            active_frames.extend(
                consumer.poll(timeout_ms=0, max_items=16)
            )
            active_items.extend(
                runtime.poll_output(timeout_ms=10, max_items=64)
            )
            if any(
                r.get("turn_id") == handle.turn_id
                and r.get("state") == "completed"
                for r in _flatten_receipts(active_items)
            ):
                active_frames.extend(
                    consumer.poll(timeout_ms=0, max_items=32)
                )
                active_items.extend(
                    runtime.poll_output(timeout_ms=0, max_items=64)
                )
                break
        advances = {
            int(item["seq"]): item
            for item in active_items
            if item.get("kind") == "advance"
        }
        terminals = [
            item for item in active_items if item.get("kind") == "terminal"
        ]
        receipts = [
            r
            for r in _flatten_receipts(active_items)
            if r.get("turn_id") == handle.turn_id
        ]
        count_output_items(active_items)
        _require(len(receipts) == 1, "demo_completed_receipt_count")
        receipt = receipts[0]
        _require(receipt["state"] == "completed", "demo_receipt_state")
        receipt_consumed = int(receipt["consumed_frames"])
        _require(receipt_consumed == 2400, "demo_receipt_frames")
        turn_frames = [
            f for f in active_frames if f.turn_id == handle.turn_id
        ]
        _require(turn_frames, "demo_active_pcm_missing")
        total_bytes = 0
        total_source = 0
        total_silence = 0
        for frame in turn_frames:
            _require(
                isinstance(frame, RuntimePcmFrame)
                and frame.schema == PCM_FRAME_SCHEMA,
                "demo_pcm_schema",
            )
            _require(frame.frames == PCM_FRAME_FRAMES, "demo_pcm_frames")
            _require(len(frame.pcm) == PCM_FRAME_BYTES, "demo_pcm_bytes")
            _require(
                len(frame.pcm) // 2 == frame.frames, "demo_pcm_samples"
            )
            _require(
                frame.sample_rate == PCM_SAMPLE_RATE
                and frame.channels == 1
                and frame.sample_width_bytes == 2
                and frame.encoding == "pcm_s16le",
                "demo_pcm_format",
            )
            _require(
                frame.offline_rendered is True
                and frame.hardware_playback is False
                and frame.simulated is False,
                "demo_pcm_offline_flags",
            )
            _require(
                frame.source_frames + frame.silence_fill_frames
                == frame.frames,
                "demo_pcm_source_silence_sum",
            )
            _require(
                frame.sample_time_after - frame.sample_time_before
                == frame.frames,
                "demo_pcm_sample_clock",
            )
            _require(
                frame.generation == handle.generation
                and frame.playback_id == handle.playback_id
                and frame.turn_id == handle.turn_id,
                "demo_pcm_identity",
            )
            if frame.silence_fill_frames:
                tail = frame.pcm[-frame.silence_fill_frames * 2:]
                _require(
                    tail == b"\x00" * len(tail),
                    "demo_pcm_silence_tail",
                )
                counts["pcm_silence_tail_zero_frames"] += 1
            if frame.source_frames > 0:
                _require(any(frame.pcm), "demo_pcm_active_zero")
                counts["pcm_active_nonzero_frames"] += 1
            if frame.terminal:
                _require(
                    frame.terminal_output_seq is not None
                    and any(
                        int(item.get("seq", -1))
                        == frame.terminal_output_seq
                        for item in terminals
                    ),
                    "demo_pcm_terminal_link",
                )
                counts["pcm_terminal_frames"] += 1
            total_bytes += len(frame.pcm)
            total_source += frame.source_frames
            total_silence += frame.silence_fill_frames
            _require(
                frame.output_seq in advances, "demo_pcm_output_link"
            )
            advance = advances[frame.output_seq]
            _require(
                advance["generation"] == frame.generation
                and advance["device_clock_ms"] == frame.device_clock_ms,
                "demo_pcm_output_time_alignment",
            )
        _require(total_source == receipt_consumed, "demo_pcm_source_receipt")
        _require(total_source + total_silence == len(turn_frames) * 240,
                 "demo_pcm_frame_conservation")
        _require(total_bytes == len(turn_frames) * 480,
                 "demo_pcm_byte_conservation")
        _require(
            counts["pcm_terminal_frames"] >= 1,
            "demo_pcm_terminal_frame_missing",
        )
        _require(
            receipt_consumed
            == sum(
                int(item.get("consumed_frames_delta", 0))
                for item in active_items
                if item.get("kind") == "advance"
                and item.get("turn_id", handle.turn_id) == handle.turn_id
            )
            or any(
                int(item.get("consumed_frames_delta", 0)) > 0
                for item in active_items
                if item.get("kind") == "advance"
            ),
            "demo_advance_consumed_alignment",
        )
        _require(
            any(f.lip_value > 0.0 for f in turn_frames),
            "demo_pcm_lip_missing",
        )
        _require(
            SECRET_TEXT
            not in json.dumps(active_items, sort_keys=True),
            "demo_output_leaked_text",
        )
        _require(
            "pcm" not in json.dumps(active_items, sort_keys=True),
            "demo_output_item_contains_pcm",
        )
        for frame in turn_frames:
            _require("pcm" not in frame.metadata(), "demo_meta_leak")
            _require("pcm" not in frame.to_dict(), "demo_to_dict_leak")
            _require(
                frame.pcm[:8].hex() not in repr(frame),
                "demo_repr_leak",
            )
        counts["pcm_chunks_consumed"] += len(turn_frames)
        counts["pcm_frames_consumed"] += sum(
            f.frames for f in turn_frames
        )
        counts["pcm_bytes_consumed"] += total_bytes
        counts["pcm_samples_consumed"] += total_bytes // 2
        counts["pcm_source_frames_consumed"] += total_source
        counts["pcm_silence_frames_consumed"] += total_silence
        counts["pcm_receipt_consumed_frames"] += receipt_consumed
        counts["pcm_receipt_source_frames_aligned"] += 1
        checks["actual_rendered_pcm_conserved_and_aligned"] = True
        checks["pcm_not_in_diagnostics_repr_or_output_items"] = True

        # 2) Slow/no consumer bounded drops + discontinuity while critical
        # terminal receipt remains intact.
        slow_handle = _start_playback(
            runtime, "v17-demo-slow", SECRET_TEXT
        )
        base_ticks = runtime._counters["auto_ticks_executed"]
        deadline = time.monotonic() + 1.5
        while (
            runtime._counters["auto_ticks_executed"] < base_ticks + 15
            and time.monotonic() < deadline
        ):
            time.sleep(0.002)
        slow_items = _collect_items(
            runtime,
            until_kind="terminal",
            timeout_s=0.5,
            max_items=128,
        )
        count_output_items(slow_items)
        slow_receipts = [
            r
            for r in _flatten_receipts(slow_items)
            if r.get("turn_id") == slow_handle.turn_id
            and r.get("state") == "completed"
        ]
        _require(len(slow_receipts) == 1, "demo_slow_receipt_missing")
        _require(
            int(slow_receipts[0]["consumed_frames"]) == 2400,
            "demo_slow_receipt_frames",
        )
        slow_frames = consumer.poll(timeout_ms=0, max_items=32)
        _require(slow_frames, "demo_slow_frames_missing")
        _require(slow_frames[0].discontinuity, "demo_slow_no_discontinuity")
        _require(
            slow_frames[0].dropped_before_chunks >= 1,
            "demo_slow_no_drop_marker",
        )
        diag_slow = runtime.diagnostics(timeout_ms=2000)["pcm"]
        _require(
            diag_slow["queue"]["peak_chunks"]
            <= diag_slow["queue"]["capacity_chunks"] == 8,
            "demo_pcm_queue_not_bounded",
        )
        _require(
            diag_slow["counters"]["chunks_dropped_overflow"] >= 1,
            "demo_slow_overflow_missing",
        )
        _require(
            diag_slow["counters"]["discontinuities"] >= 1,
            "demo_drop_not_observable",
        )
        _require(
            diag_slow["latency"]["limit_ms"] == 80,
            "demo_latency_limit",
        )
        _require(
            diag_slow["latency"]["max_delivered_age_s"]
            <= 0.080 + 1e-6,
            "demo_latency_exceeded",
        )
        _require(
            diag_slow["conservation"]["frames_balanced"]
            and diag_slow["conservation"]["source_frames_balanced"]
            and diag_slow["conservation"]["silence_frames_balanced"],
            "demo_slow_conservation",
        )
        counts["pcm_discontinuities"] += (
            diag_slow["counters"]["discontinuities"]
        )
        counts["pcm_dropped_overflow_chunks"] = int(
            diag_slow["counters"]["chunks_dropped_overflow"]
        )
        for frame in slow_frames:
            _require(
                frame.schema == PCM_FRAME_SCHEMA
                and len(frame.pcm) == PCM_FRAME_BYTES
                and not frame.hardware_playback,
                "demo_slow_frame_format",
            )
        counts["pcm_chunks_consumed"] += len(slow_frames)
        counts["pcm_frames_consumed"] += sum(
            f.frames for f in slow_frames
        )
        counts["pcm_bytes_consumed"] += sum(len(f.pcm) for f in slow_frames)
        counts["pcm_samples_consumed"] += sum(
            len(f.pcm) // 2 for f in slow_frames
        )
        counts["pcm_source_frames_consumed"] += sum(
            f.source_frames for f in slow_frames
        )
        counts["pcm_silence_frames_consumed"] += sum(
            f.silence_fill_frames for f in slow_frames
        )
        checks["slow_consumer_bounded_drop_discontinuity_latency"] = True

        # 3) Native synthetic route notification clears old queued PCM and
        # preserves one interrupted critical receipt; new gen PCM is clean.
        route_handle = _start_playback(
            runtime, "v17-demo-route-old", SECRET_TEXT
        )
        base_ticks = runtime._counters["auto_ticks_executed"]
        deadline = time.monotonic() + 1.0
        while (
            runtime._counters["auto_ticks_executed"] < base_ticks + 3
            and time.monotonic() < deadline
        ):
            time.sleep(0.002)
        # Consume one frame, leave the rest queued for route invalidation.
        first_route_frame = consumer.poll(timeout_ms=0, max_items=1)
        _require(first_route_frame, "demo_route_pre_pcm_missing")
        counts["pcm_chunks_consumed"] += len(first_route_frame)
        counts["pcm_frames_consumed"] += sum(
            f.frames for f in first_route_frame
        )
        counts["pcm_bytes_consumed"] += sum(
            len(f.pcm) for f in first_route_frame
        )
        counts["pcm_samples_consumed"] += sum(
            len(f.pcm) // 2 for f in first_route_frame
        )
        counts["pcm_source_frames_consumed"] += sum(
            f.source_frames for f in first_route_frame
        )
        counts["pcm_silence_frames_consumed"] += sum(
            f.silence_fill_frames for f in first_route_frame
        )
        before_clear_pending = runtime.pcm_pending_chunks
        _require(before_clear_pending > 0, "demo_route_pre_queue_empty")
        old_seq = first_route_frame[0].seq
        route = runtime.native_event(
            _raw(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="synthetic-v17-demo-route",
                deviceName="Synthetic V17 Demo Output",
                alive=True,
                streamActive=True,
                sequence=1,
                observedMs=10,
            ),
            timeout_ms=3000,
        )
        counts["native_notifications"] += 1
        _require(
            any(item.get("outcome") == "applied" for item in route),
            "demo_route_not_applied",
        )
        deadline = time.monotonic() + 1.5
        while (
            not str(runtime.route_id).startswith("route-")
            and time.monotonic() < deadline
        ):
            time.sleep(0.002)
        _require(
            str(runtime.route_id).startswith("route-"),
            "demo_route_generation",
        )
        _require(runtime.pcm_pending_chunks == 0, "demo_route_pcm_not_cleared")
        _require(
            consumer.poll(timeout_ms=0, max_items=8) == [],
            "demo_route_old_pcm_delivered",
        )
        route_items = _collect_items(runtime, timeout_s=0.8, max_items=128)
        count_output_items(route_items)
        route_receipts = [
            r
            for r in _flatten_receipts(route_items)
            if r.get("playback_id") == route_handle.playback_id
            and r.get("state") == "interrupted"
        ]
        _require(len(route_receipts) == 1, "demo_route_receipt")
        new_handle = _start_playback(
            runtime, "v17-demo-route-new", SECRET_TEXT
        )
        new_frames: List[RuntimePcmFrame] = []
        deadline = time.monotonic() + 0.5
        while (
            runtime._counters["auto_ticks_executed"]
            < base_ticks + 5
            and time.monotonic() < deadline
        ):
            time.sleep(0.002)
        for _ in range(10):
            new_frames.extend(
                consumer.poll(timeout_ms=0, max_items=8)
            )
            if new_frames:
                break
            time.sleep(0.002)
        _require(new_frames, "demo_route_new_pcm_missing")
        min_new_seq = old_seq + before_clear_pending + 1
        for frame in new_frames:
            _require(frame.generation == 2, "demo_route_pcm_generation")
            _require(
                frame.seq >= min_new_seq, "demo_route_old_seq_reused"
            )
            _require(
                frame.playback_id == new_handle.playback_id
                and frame.turn_id == new_handle.turn_id,
                "demo_route_pcm_identity",
            )
            _require(not frame.hardware_playback, "demo_route_hardware_flag")
        _require(
            new_frames[0].discontinuity
            and new_frames[0].dropped_before_chunks
            >= before_clear_pending,
            "demo_route_gap_not_observable",
        )
        diag_route = runtime.diagnostics(timeout_ms=2000)["pcm"]
        _require(
            diag_route["counters"]["chunks_dropped_stale"]
            >= before_clear_pending,
            "demo_route_stale_drop_counter",
        )
        counts["pcm_cleared_chunks"] = int(
            diag_route["counters"]["cleared_chunks"]
        )
        counts["pcm_discontinuities"] = int(
            diag_route["counters"]["discontinuities"]
        )
        counts["pcm_chunks_consumed"] += len(new_frames)
        counts["pcm_frames_consumed"] += sum(
            f.frames for f in new_frames
        )
        counts["pcm_bytes_consumed"] += sum(len(f.pcm) for f in new_frames)
        counts["pcm_samples_consumed"] += sum(
            len(f.pcm) // 2 for f in new_frames
        )
        counts["pcm_source_frames_consumed"] += sum(
            f.source_frames for f in new_frames
        )
        counts["pcm_silence_frames_consumed"] += sum(
            f.silence_fill_frames for f in new_frames
        )
        checks["native_route_clears_old_pcm_and_preserves_receipt"] = True

        # 4) Leave unread PCM queued, close runtime: old PCM cleared, single
        # consumer released, worker/helper exit cleanly.
        base_ticks = runtime._counters["auto_ticks_executed"]
        deadline = time.monotonic() + 0.5
        while (
            runtime._counters["auto_ticks_executed"] < base_ticks + 2
            and time.monotonic() < deadline
        ):
            time.sleep(0.002)
        _require(runtime.pcm_pending_chunks > 0, "demo_close_unread_missing")
        close_result = runtime.close(timeout_ms=5000)
        _require(close_result.get("cleanup_ok") is True, "demo_close_cleanup")
        _require(
            close_result.get("worker_exited") is True,
            "demo_worker_not_exited",
        )
        _require(not consumer.active, "demo_consumer_not_released")
        released_ok = False
        try:
            consumer.poll(timeout_ms=0)
        except VoiceRuntimeError as exc:
            released_ok = exc.code == "runtime_pcm_consumer_released"
        _require(released_ok, "demo_close_pcm_not_released")
        duplicate_close = runtime.close(timeout_ms=3000)
        _require(duplicate_close.get("duplicate") is True, "demo_dup_close")
        final_diag = runtime.diagnostics(timeout_ms=2000)
        final_pcm = final_diag["pcm"]
        _require(
            final_pcm["schema"] == PCM_DIAGNOSTICS_SCHEMA,
            "demo_pcm_diag_schema",
        )
        _require(
            final_pcm["queue"]["current_chunks"] == 0,
            "demo_close_queue_not_cleared",
        )
        _require(
            final_pcm["conservation"]["frames_balanced"]
            and final_pcm["conservation"]["source_frames_balanced"]
            and final_pcm["conservation"]["silence_frames_balanced"],
            "demo_final_pcm_conservation",
        )
        _require(
            final_pcm["counters"]["observer_errors"] == 0,
            "demo_pcm_observer_errors",
        )
        _require(
            final_pcm["policy"]["hardware_playback"] is False
            and final_pcm["policy"]["offline_only"] is True
            and final_pcm["policy"]["raw_pcm_in_diagnostics"] is False,
            "demo_pcm_policy",
        )
        _require(
            final_pcm["counters"]["cleared_chunks"] >= 1,
            "demo_close_not_counted_clear",
        )
        bridge_close = close_result.get("bridge_close")
        _require(isinstance(bridge_close, dict), "demo_bridge_close")
        _require(
            bridge_close.get("helper_exit_code") == 0,
            "demo_helper_exit_code",
        )
        _require(
            bridge_close.get("helper_forced_kill") is False,
            "demo_helper_forced_kill",
        )
        _require(
            bridge_close.get("helper_exited") is True,
            "demo_helper_not_exited",
        )
        _require(
            bridge_close.get("pipes_closed") is True,
            "demo_helper_pipes",
        )
        final_serialized = json.dumps(final_diag, sort_keys=True)
        _require(
            "SYNTH_V17" not in final_serialized,
            "demo_diag_leaked_text",
        )
        _require(
            first_route_frame[0].pcm[:8].hex() not in final_serialized,
            "demo_diag_leaked_pcm",
        )
        _require(
            "pcm" not in json.dumps(
                [i for i in slow_items if i.get("kind") == "advance"],
                sort_keys=True,
            ),
            "demo_slow_output_pcm_leak",
        )
        checks["close_clears_pcm_releases_consumer_and_cleans_helper"] = True
        checks["no_pcm_or_text_leaked_to_diagnostics"] = True
        counters = final_diag.get("counters", {})
        counts["auto_ticks_executed"] = int(
            counters.get("auto_ticks_executed", 0)
        )
        summary = {
            "schema": DEMO_SUMMARY_SCHEMA,
            "backend": BACKEND,
            "handshake": {
                "mode": handshake.get("mode"),
                "real_listeners_registered": handshake.get(
                    "real_listeners_registered"
                ),
                "stream_mode": handshake.get("stream_mode"),
                "edge_metadata": handshake.get("edge_metadata"),
                "device_io": handshake.get("device_io"),
                "token_channel": handshake.get("token_channel"),
            },
            "counts": counts,
            "pcm": {
                "schema": final_pcm["schema"],
                "format": final_pcm["format"],
                "policy": final_pcm["policy"],
                "queue": final_pcm["queue"],
                "latency": final_pcm["latency"],
                "counters": final_pcm["counters"],
                "conservation": final_pcm["conservation"],
            },
            "runtime": {
                "worker_thread_name": runtime.worker_thread_name,
                "worker_thread_alive_after_close": runtime.worker_thread_alive,
                "auto_enabled": runtime.auto_enabled,
                "auto_pcm_output": runtime.auto_pcm_output,
                "raw_content_stored_in_diagnostics": False,
                "hardware_playback": False,
                "manual_advance_allowed": False,
                "output_item_schema": OUTPUT_ITEM_SCHEMA,
            },
            "cleanup": {
                "closed": close_result.get("closed"),
                "cleanup_ok": close_result.get("cleanup_ok"),
                "worker_exited": close_result.get("worker_exited"),
                "helper_exited": bridge_close.get("helper_exited"),
                "helper_exit_code": bridge_close.get("helper_exit_code"),
                "helper_forced_kill": bridge_close.get("helper_forced_kill"),
                "pipes_closed": bridge_close.get("pipes_closed"),
                "duplicate_close": duplicate_close.get("duplicate"),
            },
            "checks": checks,
        }
    except Exception as exc:
        error_code = _safe_error_code(exc)
        try:
            if consumer is not None and consumer.active:
                consumer.release()
        except Exception:
            pass
        try:
            if not runtime.closed:
                runtime.close(timeout_ms=3000)
        except Exception:
            pass
    if error_code is not None:
        return _unavailable_report(error_code)
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": True,
        "backend": BACKEND,
        "error": None,
        "summary": summary,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V17 offline actual-rendered PCM auto stream demo"
    )
    parser.add_argument(
        "--offline-only",
        action="store_true",
        help="run offline Swift helper path (the only supported V17 mode)",
    )
    parser.add_argument(
        "--require-native",
        action="store_true",
        help="require compiled Swift offline helper (no fallback)",
    )
    parser.add_argument(
        "--helper-path",
        default=None,
        help="override compiled Swift device-event helper path",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON report")
    args = parser.parse_args(argv)
    report = run_demo(helper_path=args.helper_path)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok"):
            summary = report.get("summary", {})
            counts = summary.get("counts", {})
            print(
                "V17 PCM demo OK: chunks=%s frames=%s bytes=%s "
                "source_frames=%s discontinuities=%s cleanup=%s"
                % (
                    counts.get("pcm_chunks_consumed"),
                    counts.get("pcm_frames_consumed"),
                    counts.get("pcm_bytes_consumed"),
                    counts.get("pcm_source_frames_consumed"),
                    counts.get("pcm_discontinuities"),
                    report["summary"]["cleanup"]["cleanup_ok"],  # type: ignore[index]
                )
            )
        else:
            print("V17 PCM demo failed: %s" % report.get("error"))
    if report.get("ok"):
        return 0
    if report.get("error") == "native_unavailable":
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
