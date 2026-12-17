#!/usr/bin/env python3
"""V11 offline wall-clock stability CLI/API (pure Python V11 actual session).

Single-process continuous run paced by real ``time.monotonic`` for a
caller-specified number of seconds (including 1800 s for independent runs).
Each scheduled 10 ms output tick performs real V11/V10 rendering/resampling
work while arbitrary odd-sized synthetic input chunks arrive at an actual
input-clock skew (default +200 ppm) with deterministic bounded jitter. A
bounded transport sustains periodic active playback turns without retaining
unbounded request/emission history; the ASR transport is a bounded no-history
double and stays idle because synthetic input is below VAD threshold.

The report is sanitized (no raw audio, paths, credentials, or host/user data)
and includes real UTC start/end, monotonic elapsed, processed steps/sample
accounting, queue peak/water levels, skew correction, RSS/CPU metrics,
exceptions, cleanup state and explicit pass conditions.
"""

from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime, timezone
import json
import math
import resource
import sys
import time
from typing import Deque, Dict, List, Optional, Sequence

from buffered_voice import (
    BufferedVoiceSession,
    V11_SAMPLE_POSITION_SCALE,
    V11_MAX_INPUT_CLOCK_PPM,
)
from echo_eval import synthetic_voice_pcm
from native_scene import V06_VAD_CONFIG
from streaming_asr import (
    AsrConfig,
    AsrRequest,
    AsrTransportEvent,
    StreamingAsrTransport,
)
from voice_engine import (
    PcmFormat,
    PlaybackTransport,
    SegmentSpec,
    SynthesisRequest,
    TransportEvent,
)


STABILITY_REPORT_SCHEMA = "v11.stability-report.v1"
TICK_MS = 10
TICK_SECONDS = 0.010
STABILITY_STARTUP_SAMPLES = 320
STABILITY_MAX_QUEUE_SAMPLES = 640
STABILITY_TURN_INTERVAL_TICKS = 20
STABILITY_SEGMENT_MS = 40
STABILITY_INPUT_AMP = 0.008
STABILITY_JITTER = (0, 2, -1, 1, -2)
STABILITY_CHUNK_SIZES = (1, 5, 17, 63, 101)
ADAPTIVE_LONG_HORIZON_MIN_SECONDS = 60.0
ADAPTIVE_CONVERGENCE_TOLERANCE_PPM = 30.0
ADAPTIVE_BUFFER_SUPPORT_TOLERANCE_SAMPLES = 64
ADAPTIVE_APPLIED_CORRECTION_TOLERANCE_PPM = 30.0
ADAPTIVE_APPLIED_CORRECTION_DISTINGUISHABLE_PPM = 30.0
ADAPTIVE_APPLIED_CORRECTION_MIN_TAIL_MAPPED_SAMPLES = 64000
ADAPTIVE_APPLIED_CORRECTION_METHOD = (
    "successful_v11_frame_source_position_advance_scaled_"
    "minus_mapped_output_samples"
)
ADAPTIVE_STAGES_TOTAL = 10
ADAPTIVE_COUNTER_KEYS = (
    "lock_events",
    "reacquire_events",
    "rejection_events",
    "stall_events",
    "stall_recoveries",
    "underrun_events",
    "out_of_range_events",
    "estimate_updates",
    "buffer_control_updates",
    "effective_updates",
    "estimate_slew_clipped_updates",
    "effective_slew_clipped_ticks",
    "trim_clamped_updates",
    "effective_bound_clamped_ticks",
)


class BoundedNullAsrTransport(StreamingAsrTransport):
    """No-history ASR transport double for stability (bounded counters only)."""

    def __init__(self) -> None:
        self._active: set[int] = set()
        self._closed = False
        self.opened_total = 0
        self.send_calls_total = 0
        self.end_calls_total = 0
        self.cancel_calls_total = 0

    @property
    def closed(self) -> bool:
        return self._closed

    def open(self, request: AsrRequest, emit) -> None:
        if self._closed:
            raise RuntimeError("stability ASR transport is closed")
        if not callable(emit):
            raise TypeError("emit must be callable")
        self.opened_total += 1
        self._active.add(request.recognition_generation)

    def send_audio(self, recognition_generation: int, pcm: bytes) -> None:
        if self._closed:
            raise RuntimeError("stability ASR transport is closed")
        self.send_calls_total += 1

    def end_audio(self, recognition_generation: int) -> None:
        if self._closed:
            raise RuntimeError("stability ASR transport is closed")
        self.end_calls_total += 1
        self._active.discard(recognition_generation)

    def poll(self) -> None:
        return None

    def cancel(self, recognition_generation: int, reason: str) -> None:
        self.cancel_calls_total += 1
        self._active.discard(recognition_generation)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._active.clear()

    def diagnostics(self) -> Dict[str, object]:
        return {
            "closed": self._closed,
            "active_recognitions": len(self._active),
            "opened_total": self.opened_total,
            "send_calls_total": self.send_calls_total,
            "end_calls_total": self.end_calls_total,
            "cancel_calls_total": self.cancel_calls_total,
            "retains_history": False,
        }


class BoundedSyntheticTransport(PlaybackTransport):
    """Bounded incremental synthetic transport: no per-turn history lists.

    Emits at most one event per ``poll()`` for the current active turn,
    generates reusable 10 ms chunks from a small fixed bank, caps active
    segments, and clears all state on ``stop()``/``close()``/next ``start()``.
    """

    def __init__(
        self, *, chunk_ms: int = TICK_MS, segment_ms: int = STABILITY_SEGMENT_MS
    ) -> None:
        if not isinstance(chunk_ms, int) or isinstance(chunk_ms, bool) or chunk_ms <= 0:
            raise ValueError("chunk_ms must be a positive integer")
        if not isinstance(segment_ms, int) or isinstance(segment_ms, bool) or segment_ms < chunk_ms:
            raise ValueError("segment_ms must be >= chunk_ms")
        self._chunk_ms = chunk_ms
        self._segment_chunks = max(1, segment_ms // chunk_ms)
        self._format: PcmFormat = PcmFormat()
        self._chunk_bank: Dict[int, List[bytes]] = {}
        self._playback_id: Optional[int] = None
        self._emit = None
        self._sealed = False
        self._segments: Dict[int, int] = {}
        self._order: Deque[int] = deque()
        self._closed = False
        self._starts_total = 0
        self._stops_total = 0
        self._append_calls_total = 0
        self._end_input_calls_total = 0
        self._emitted_chunks_total = 0
        self._emitted_end_events_total = 0
        self._max_active_segments = 0

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def supports_incremental(self) -> bool:
        return True

    def _clear_active(self) -> None:
        self._playback_id = None
        self._emit = None
        self._sealed = False
        self._segments.clear()
        self._order.clear()

    def _bank_for(self, fmt: PcmFormat) -> List[bytes]:
        key = hash((fmt.sample_rate, fmt.frame_size, fmt.frames_for_ms(self._chunk_ms)))
        bank = self._chunk_bank.get(key)
        if bank is not None:
            return bank
        frames = fmt.frames_for_ms(self._chunk_ms)
        bank = [
            synthetic_voice_pcm(
                frames,
                sample_rate=fmt.sample_rate,
                seed=31 + index,
                amp=0.2,
                env_hz=(2.1 + 0.4 * index, 4.0 + 0.3 * index),
            )
            for index in range(4)
        ]
        # Only one format is expected; keep at most two format banks.
        if len(self._chunk_bank) >= 2:
            self._chunk_bank.clear()
        self._chunk_bank[key] = bank
        return bank

    def _add_segment(self, seq: int) -> None:
        if len(self._segments) >= 4:
            raise RuntimeError("bounded stability transport segment limit")
        self._segments[seq] = self._segment_chunks
        self._order.append(seq)
        if len(self._segments) > self._max_active_segments:
            self._max_active_segments = len(self._segments)

    def start(
        self,
        request: SynthesisRequest,
        emit,
        *,
        credential: Optional[str] = None,
    ) -> None:
        if self._closed:
            raise RuntimeError("bounded stability transport is closed")
        if not callable(emit):
            raise TypeError("emit must be callable")
        self._clear_active()
        self._format = request.pcm_format
        self._playback_id = request.playback_id
        self._emit = emit
        self._sealed = not request.incremental
        self._starts_total += 1
        for segment in request.segments:
            self._add_segment(segment.seq)

    def append_segment(self, playback_id: int, segment: SegmentSpec) -> None:
        if self._closed:
            raise RuntimeError("bounded stability transport is closed")
        if playback_id != self._playback_id:
            raise RuntimeError("no matching active stability playback")
        if self._sealed:
            raise RuntimeError("stability input already ended")
        self._append_calls_total += 1
        self._add_segment(segment.seq)

    def end_input(self, playback_id: int) -> None:
        if self._closed:
            raise RuntimeError("bounded stability transport is closed")
        if playback_id != self._playback_id:
            raise RuntimeError("no matching active stability playback")
        self._sealed = True
        self._end_input_calls_total += 1

    def poll(self) -> None:
        if self._closed or self._emit is None or not self._order:
            return
        seq = self._order[0]
        remaining = self._segments.get(seq, 0)
        emit = self._emit
        playback_id = self._playback_id
        if playback_id is None:
            return
        if remaining > 0:
            self._segments[seq] = remaining - 1
            bank = self._bank_for(self._format)
            chunk = bank[
                (playback_id + seq + remaining) % len(bank)
            ]
            self._emitted_chunks_total += 1
            emit(
                TransportEvent(
                    type="audio",
                    playback_id=playback_id,
                    seq=seq,
                    pcm=chunk,
                )
            )
        else:
            self._order.popleft()
            self._segments.pop(seq, None)
            self._emitted_end_events_total += 1
            emit(
                TransportEvent(
                    type="end", playback_id=playback_id, seq=seq
                )
            )

    def stop(self, playback_id: int, reason: str) -> None:
        self._stops_total += 1
        if playback_id is None or playback_id == self._playback_id:
            self._clear_active()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._clear_active()
        self._chunk_bank.clear()

    def diagnostics(self) -> Dict[str, object]:
        return {
            "closed": self._closed,
            "starts_total": self._starts_total,
            "stops_total": self._stops_total,
            "append_calls_total": self._append_calls_total,
            "end_input_calls_total": self._end_input_calls_total,
            "emitted_chunks_total": self._emitted_chunks_total,
            "emitted_end_events_total": self._emitted_end_events_total,
            "active_segments": len(self._segments),
            "queued_segments": len(self._order),
            "max_active_segments_observed": self._max_active_segments,
            "segment_capacity": 4,
            "retains_history": False,
        }


def _counter_snapshot(snapshot: Dict[str, object]) -> Dict[str, int]:
    return {key: int(snapshot.get(key, 0) or 0) for key in ADAPTIVE_COUNTER_KEYS}


def _counter_delta(
    first: Optional[Dict[str, int]], last: Optional[Dict[str, int]]
) -> Dict[str, int]:
    if not first or not last:
        return {key: 0 for key in ADAPTIVE_COUNTER_KEYS}
    return {key: last.get(key, 0) - first.get(key, 0) for key in ADAPTIVE_COUNTER_KEYS}


def _new_adaptive_acc() -> Dict[str, object]:
    return {
        "ticks": 0,
        "accepted_samples": 0,
        "output_samples": 0,
        "start_elapsed_s": None,
        "end_elapsed_s": None,
        "estimate_ppm_first": None,
        "estimate_ppm_last": None,
        "estimate_ppm_min": None,
        "estimate_ppm_max": None,
        "estimate_ppm_sum": 0.0,
        "raw_estimate_ppm_last": None,
        "effective_ppm_first": None,
        "effective_ppm_last": None,
        "effective_ppm_min": None,
        "effective_ppm_max": None,
        "effective_ppm_sum": 0.0,
        "trim_ppm_first": None,
        "trim_ppm_last": None,
        "trim_ppm_min": None,
        "trim_ppm_max": None,
        "trim_ppm_sum": 0.0,
        "target_samples_last": None,
        "observed_buffer_min": None,
        "observed_buffer_max": None,
        "observed_buffer_sum": 0.0,
        "observed_buffer_last": None,
        "buffer_error_min": None,
        "buffer_error_max": None,
        "buffer_error_sum": 0.0,
        "buffer_error_last": None,
        "buffered_after_push_min": None,
        "buffered_after_push_max": None,
        "buffered_after_push_last": None,
        "locked_ticks": 0,
        "locked_last": False,
        "first_locked_elapsed_s": None,
        "applied_advance_scaled_total": 0,
        "applied_mapped_samples_total": 0,
        "applied_correction_scaled_total": 0,
        "estimate_error_ppm_last": None,
        "estimate_error_abs_max": 0.0,
        "estimate_error_abs_sum": 0.0,
        "counters_first": None,
        "counters_last": None,
    }


class _AdaptiveStabilityTracker:
    """Bounded online stage/phase aggregation for adaptive stability runs."""

    def __init__(
        self,
        *,
        phases: Sequence[Sequence[float]],
        window_ticks: int,
        tail_window_ticks: int,
        convergence_tolerance_ppm: float,
    ) -> None:
        self.window_ticks = window_ticks
        self.tail_window_ticks = tail_window_ticks
        self.convergence_tolerance_ppm = convergence_tolerance_ppm
        self.phases: List[Dict[str, object]] = []
        self._phase_stages: List[List[Dict[str, object]]] = []
        self.stages: List[Dict[str, object]] = []
        stage_counter = 0
        phase_count = len(phases)
        substages = max(1, ADAPTIVE_STAGES_TOTAL // max(1, phase_count))
        for phase_index, (start_s, end_s, true_ppm) in enumerate(phases):
            phase = _new_adaptive_acc()
            phase.update(
                {
                    "phase_index": phase_index,
                    "planned_start_s": float(start_s),
                    "planned_end_s": float(end_s),
                    "true_ppm": int(true_ppm),
                    "tail_errors": deque(maxlen=tail_window_ticks),
                    "tail_applied": deque(maxlen=tail_window_ticks),
                    "last_bad_tick_local": None,
                }
            )
            self.phases.append(phase)
            stage_list: List[Dict[str, object]] = []
            duration = max(0.0, float(end_s) - float(start_s))
            for sub_index in range(substages):
                stage_start = float(start_s) + (
                    duration * sub_index / substages
                )
                stage_end = float(start_s) + (
                    duration * (sub_index + 1) / substages
                )
                stage = _new_adaptive_acc()
                stage.update(
                    {
                        "stage_index": stage_counter,
                        "phase_index": phase_index,
                        "true_ppm": int(true_ppm),
                        "planned_start_s": stage_start,
                        "planned_end_s": stage_end,
                    }
                )
                self.stages.append(stage)
                stage_list.append(stage)
                stage_counter += 1
            self._phase_stages.append(stage_list)

    @staticmethod
    def _update_acc(
        acc: Dict[str, object],
        *,
        elapsed_s: float,
        true_ppm: float,
        accepted_delta: int,
        output_samples_delta: int,
        applied_advance_scaled_delta: int,
        applied_mapped_samples_delta: int,
        snapshot: Dict[str, object],
        buffered_after_push: int,
        is_phase: bool,
    ) -> None:
        ticks = int(acc["ticks"])
        if ticks == 0:
            acc["start_elapsed_s"] = elapsed_s
            acc["counters_first"] = _counter_snapshot(snapshot)
        acc["ticks"] = ticks + 1
        acc["end_elapsed_s"] = elapsed_s
        acc["accepted_samples"] = int(acc["accepted_samples"]) + accepted_delta
        acc["output_samples"] = int(acc["output_samples"]) + output_samples_delta
        applied_advance_scaled_delta = int(
            applied_advance_scaled_delta
        )
        applied_mapped_samples_delta = int(
            applied_mapped_samples_delta
        )
        applied_correction_scaled_delta = (
            applied_advance_scaled_delta
            - applied_mapped_samples_delta
            * V11_SAMPLE_POSITION_SCALE
        )
        acc["applied_advance_scaled_total"] = (
            int(acc["applied_advance_scaled_total"])
            + applied_advance_scaled_delta
        )
        acc["applied_mapped_samples_total"] = (
            int(acc["applied_mapped_samples_total"])
            + applied_mapped_samples_delta
        )
        acc["applied_correction_scaled_total"] = (
            int(acc["applied_correction_scaled_total"])
            + applied_correction_scaled_delta
        )
        estimate = float(snapshot.get("estimate_ppm", 0.0) or 0.0)
        raw = float(snapshot.get("raw_estimate_ppm", 0.0) or 0.0)
        effective = float(snapshot.get("effective_ppm", 0) or 0)
        trim = float(snapshot.get("trim_ppm", 0.0) or 0.0)
        target = snapshot.get("target_samples")
        observed = snapshot.get("observed_buffer_samples")
        buffer_error = snapshot.get("buffer_error_samples")
        for name, value in (
            ("estimate_ppm", estimate),
            ("effective_ppm", effective),
            ("trim_ppm", trim),
        ):
            if ticks == 0:
                acc[name + "_first"] = value
                acc[name + "_min"] = value
                acc[name + "_max"] = value
            else:
                acc[name + "_min"] = min(float(acc[name + "_min"]), value)
                acc[name + "_max"] = max(float(acc[name + "_max"]), value)
            acc[name + "_last"] = value
            acc[name + "_sum"] = float(acc[name + "_sum"]) + value
        acc["raw_estimate_ppm_last"] = raw
        acc["target_samples_last"] = target
        if observed is not None:
            observed_int = int(observed)
            acc["observed_buffer_last"] = observed_int
            if ticks == 0 or acc["observed_buffer_min"] is None:
                acc["observed_buffer_min"] = observed_int
                acc["observed_buffer_max"] = observed_int
            else:
                acc["observed_buffer_min"] = min(
                    int(acc["observed_buffer_min"]), observed_int
                )
                acc["observed_buffer_max"] = max(
                    int(acc["observed_buffer_max"]), observed_int
                )
            acc["observed_buffer_sum"] = (
                float(acc["observed_buffer_sum"]) + observed_int
            )
        if buffer_error is not None:
            error_int = int(buffer_error)
            acc["buffer_error_last"] = error_int
            if ticks == 0 or acc["buffer_error_min"] is None:
                acc["buffer_error_min"] = error_int
                acc["buffer_error_max"] = error_int
            else:
                acc["buffer_error_min"] = min(
                    int(acc["buffer_error_min"]), error_int
                )
                acc["buffer_error_max"] = max(
                    int(acc["buffer_error_max"]), error_int
                )
            acc["buffer_error_sum"] = (
                float(acc["buffer_error_sum"]) + error_int
            )
        if ticks == 0 or acc["buffered_after_push_min"] is None:
            acc["buffered_after_push_min"] = buffered_after_push
            acc["buffered_after_push_max"] = buffered_after_push
        else:
            acc["buffered_after_push_min"] = min(
                int(acc["buffered_after_push_min"]), buffered_after_push
            )
            acc["buffered_after_push_max"] = max(
                int(acc["buffered_after_push_max"]), buffered_after_push
            )
        acc["buffered_after_push_last"] = buffered_after_push
        if bool(snapshot.get("locked")):
            acc["locked_ticks"] = int(acc["locked_ticks"]) + 1
            if acc["first_locked_elapsed_s"] is None:
                acc["first_locked_elapsed_s"] = elapsed_s
        acc["locked_last"] = bool(snapshot.get("locked"))
        error = estimate - float(true_ppm)
        abs_error = abs(error)
        acc["estimate_error_ppm_last"] = error
        acc["estimate_error_abs_max"] = max(
            float(acc["estimate_error_abs_max"]), abs_error
        )
        acc["estimate_error_abs_sum"] = (
            float(acc["estimate_error_abs_sum"]) + abs_error
        )
        acc["counters_last"] = _counter_snapshot(snapshot)
        if is_phase:
            tail_errors = acc["tail_errors"]
            assert isinstance(tail_errors, deque)
            tail_errors.append(abs_error)
            tail_applied = acc["tail_applied"]
            assert isinstance(tail_applied, deque)
            tail_applied.append(
                (
                    applied_correction_scaled_delta,
                    applied_mapped_samples_delta,
                )
            )

    def update(
        self,
        *,
        elapsed_s: float,
        phase_index: int,
        true_ppm: float,
        accepted_delta: int,
        output_samples_delta: int,
        applied_advance_scaled_delta: int = 0,
        applied_mapped_samples_delta: int = 0,
        snapshot: Dict[str, object],
        buffered_after_push: int,
    ) -> None:
        phase = self.phases[phase_index]
        stage_list = self._phase_stages[phase_index]
        stage: Dict[str, object]
        if len(stage_list) == 1:
            stage = stage_list[0]
        else:
            planned_start = float(phase["planned_start_s"])
            planned_end = float(phase["planned_end_s"])
            duration = planned_end - planned_start
            if duration <= 0.0:
                stage = stage_list[0]
            else:
                fraction = (elapsed_s - planned_start) / duration
                fraction = max(0.0, min(1.0, fraction))
                index = min(
                    len(stage_list) - 1,
                    int(fraction * len(stage_list)),
                )
                stage = stage_list[index]
        for acc, is_phase in ((phase, True), (stage, False)):
            self._update_acc(
                acc,
                elapsed_s=elapsed_s,
                true_ppm=true_ppm,
                accepted_delta=accepted_delta,
                output_samples_delta=output_samples_delta,
                applied_advance_scaled_delta=(
                    applied_advance_scaled_delta
                ),
                applied_mapped_samples_delta=(
                    applied_mapped_samples_delta
                ),
                snapshot=snapshot,
                buffered_after_push=buffered_after_push,
                is_phase=is_phase,
            )
        phase_tail = phase["tail_errors"]
        assert isinstance(phase_tail, deque)
        phase_ticks = int(phase["ticks"])
        if abs(float(phase["estimate_error_ppm_last"])) > self.convergence_tolerance_ppm:
            phase["last_bad_tick_local"] = phase_ticks - 1

    def finalize(self) -> Dict[str, object]:
        def summarize(acc: Dict[str, object]) -> Dict[str, object]:
            ticks = int(acc["ticks"])
            if ticks <= 0:
                return {"ticks": 0}
            applied_mapped = int(acc["applied_mapped_samples_total"])
            applied_advance = int(acc["applied_advance_scaled_total"])
            applied_correction = int(
                acc["applied_correction_scaled_total"]
            )
            applied_average = (
                round(applied_correction / applied_mapped, 3)
                if applied_mapped > 0
                else None
            )
            result: Dict[str, object] = {
                "ticks": ticks,
                "start_elapsed_s": round(float(acc["start_elapsed_s"]), 6),
                "end_elapsed_s": round(float(acc["end_elapsed_s"]), 6),
                "accepted_samples": int(acc["accepted_samples"]),
                "output_samples": int(acc["output_samples"]),
                "raw_estimate_ppm_last": round(
                    float(acc["raw_estimate_ppm_last"]), 3
                ),
                "estimate_ppm": {
                    "first": round(float(acc["estimate_ppm_first"]), 3),
                    "last": round(float(acc["estimate_ppm_last"]), 3),
                    "min": round(float(acc["estimate_ppm_min"]), 3),
                    "max": round(float(acc["estimate_ppm_max"]), 3),
                    "mean": round(
                        float(acc["estimate_ppm_sum"]) / ticks, 3
                    ),
                },
                "effective_ppm": {
                    "first": round(float(acc["effective_ppm_first"]), 3),
                    "last": round(float(acc["effective_ppm_last"]), 3),
                    "min": round(float(acc["effective_ppm_min"]), 3),
                    "max": round(float(acc["effective_ppm_max"]), 3),
                    "mean": round(
                        float(acc["effective_ppm_sum"]) / ticks, 3
                    ),
                },
                "effective_ppm_semantics": (
                    "controller_tick_snapshot_for_next_frame_"
                    "not_actual_applied_correction"
                ),
                "trim_ppm": {
                    "first": round(float(acc["trim_ppm_first"]), 3),
                    "last": round(float(acc["trim_ppm_last"]), 3),
                    "min": round(float(acc["trim_ppm_min"]), 3),
                    "max": round(float(acc["trim_ppm_max"]), 3),
                    "mean": round(
                        float(acc["trim_ppm_sum"]) / ticks, 3
                    ),
                },
                "estimate_error_driver_truth_ppm": {
                    "last": round(
                        float(acc["estimate_error_ppm_last"]), 3
                    ),
                    "abs_max": round(
                        float(acc["estimate_error_abs_max"]), 3
                    ),
                    "abs_mean": round(
                        float(acc["estimate_error_abs_sum"]) / ticks, 3
                    ),
                },
                "locked_ticks": int(acc["locked_ticks"]),
                "locked_fraction": round(
                    int(acc["locked_ticks"]) / ticks, 4
                ),
                "locked_last": bool(acc["locked_last"]),
                "first_locked_elapsed_s": (
                    round(float(acc["first_locked_elapsed_s"]), 6)
                    if acc["first_locked_elapsed_s"] is not None
                    else None
                ),
                "buffer": {
                    "target_samples_last": acc["target_samples_last"],
                    "observed_samples": {
                        "min": acc["observed_buffer_min"],
                        "max": acc["observed_buffer_max"],
                        "last": acc["observed_buffer_last"],
                        "mean": (
                            round(
                                float(acc["observed_buffer_sum"]) / ticks,
                                3,
                            )
                            if acc["observed_buffer_min"] is not None
                            else None
                        ),
                    },
                    "error_samples": {
                        "min": acc["buffer_error_min"],
                        "max": acc["buffer_error_max"],
                        "last": acc["buffer_error_last"],
                        "mean": (
                            round(
                                float(acc["buffer_error_sum"]) / ticks, 3
                            )
                            if acc["buffer_error_min"] is not None
                            else None
                        ),
                    },
                    "buffered_after_push_samples": {
                        "min": acc["buffered_after_push_min"],
                        "max": acc["buffered_after_push_max"],
                        "last": acc["buffered_after_push_last"],
                    },
                },
                "controller_events_delta": _counter_delta(
                    acc["counters_first"], acc["counters_last"]
                ),
                "applied_clock_correction": {
                    "method": ADAPTIVE_APPLIED_CORRECTION_METHOD,
                    "advance_scaled_total": applied_advance,
                    "mapped_output_samples_total": applied_mapped,
                    "correction_scaled_total": applied_correction,
                    "average_applied_ppm": applied_average,
                    "from_successful_v11_frames_only": True,
                    "snapshot_planned_ppm_used": False,
                },
                "applied_correction_scaled": applied_correction,
                "applied_average_ppm": applied_average,
            }
            return result

        phase_reports: List[Dict[str, object]] = []
        for phase in self.phases:
            summary = summarize(phase)
            summary["phase_index"] = int(phase["phase_index"])
            summary["true_ppm"] = int(phase["true_ppm"])
            summary["planned_start_s"] = round(
                float(phase["planned_start_s"]), 6
            )
            summary["planned_end_s"] = round(
                float(phase["planned_end_s"]), 6
            )
            tail_applied = phase["tail_applied"]
            assert isinstance(tail_applied, deque)
            tail_applied_rows = list(tail_applied)
            tail_applied_ticks = len(tail_applied_rows)
            tail_applied_mapped = sum(
                int(mapped) for _corr, mapped in tail_applied_rows
            )
            tail_applied_corr = sum(
                int(corr) for corr, _mapped in tail_applied_rows
            )
            tail_applied_avg = (
                round(tail_applied_corr / tail_applied_mapped, 3)
                if tail_applied_mapped > 0
                else None
            )
            summary["tail_applied_clock_correction"] = {
                "method": ADAPTIVE_APPLIED_CORRECTION_METHOD,
                "ticks": tail_applied_ticks,
                "mapped_output_samples_total": tail_applied_mapped,
                "correction_scaled_total": tail_applied_corr,
                "average_applied_ppm": tail_applied_avg,
                "from_successful_v11_frames_only": True,
                "snapshot_planned_ppm_used": False,
            }
            summary["tail_applied_correction_scaled"] = tail_applied_corr
            summary["tail_applied_average_ppm"] = tail_applied_avg
            phase_tail = phase["tail_errors"]
            assert isinstance(phase_tail, deque)
            tail_list = list(phase_tail)
            ticks = int(phase["ticks"])
            if ticks > 0:
                last_bad = phase["last_bad_tick_local"]
                if last_bad is None:
                    convergence_ticks = 0
                    converged = True
                elif int(last_bad) < ticks - 1:
                    convergence_ticks = int(last_bad) + 1
                    converged = True
                else:
                    convergence_ticks = ticks
                    converged = False
                summary["convergence_ticks"] = convergence_ticks
                summary["convergence_elapsed_s"] = round(
                    convergence_ticks * TICK_SECONDS, 3
                )
                summary["converged_within_phase"] = converged
                summary["tail_window_ticks"] = len(tail_list)
                summary["tail_estimate_error_ppm_max"] = (
                    round(max(tail_list), 3) if tail_list else None
                )
                summary["tail_estimate_error_ppm_mean"] = (
                    round(sum(tail_list) / len(tail_list), 3)
                    if tail_list
                    else None
                )
            else:
                summary["convergence_ticks"] = None
                summary["convergence_elapsed_s"] = None
                summary["converged_within_phase"] = False
                summary["tail_window_ticks"] = 0
                summary["tail_estimate_error_ppm_max"] = None
                summary["tail_estimate_error_ppm_mean"] = None
            phase_reports.append(summary)
        stage_reports: List[Dict[str, object]] = []
        for stage in self.stages:
            summary = summarize(stage)
            summary["stage_index"] = int(stage["stage_index"])
            summary["phase_index"] = int(stage["phase_index"])
            summary["true_ppm"] = int(stage["true_ppm"])
            summary["planned_start_s"] = round(
                float(stage["planned_start_s"]), 6
            )
            summary["planned_end_s"] = round(
                float(stage["planned_end_s"]), 6
            )
            stage_reports.append(summary)
        total_advance = sum(
            int(
                (
                    phase.get("applied_clock_correction", {})
                    if isinstance(
                        phase.get("applied_clock_correction"), dict
                    )
                    else {}
                ).get("advance_scaled_total", 0)
                or 0
            )
            for phase in phase_reports
        )
        total_mapped = sum(
            int(
                (
                    phase.get("applied_clock_correction", {})
                    if isinstance(
                        phase.get("applied_clock_correction"), dict
                    )
                    else {}
                ).get("mapped_output_samples_total", 0)
                or 0
            )
            for phase in phase_reports
        )
        total_correction = total_advance - (
            total_mapped * V11_SAMPLE_POSITION_SCALE
        )
        return {
            "phases": phase_reports,
            "stages": stage_reports,
            "applied_correction_totals": {
                "method": ADAPTIVE_APPLIED_CORRECTION_METHOD,
                "advance_scaled_total": total_advance,
                "mapped_output_samples_total": total_mapped,
                "correction_scaled_total": total_correction,
                "average_applied_ppm": (
                    round(total_correction / total_mapped, 3)
                    if total_mapped > 0
                    else None
                ),
                "cumulative_average_used_for_pass": False,
                "phasewise_required": True,
            },
        }


def _evaluate_applied_correction(
    *,
    seconds: float,
    phases: Sequence[Dict[str, object]],
    window_ticks: int,
    tail_window_ticks: Optional[int] = None,
    tolerance_ppm: float = ADAPTIVE_APPLIED_CORRECTION_TOLERANCE_PPM,
    distinguishable_ppm: float = (
        ADAPTIVE_APPLIED_CORRECTION_DISTINGUISHABLE_PPM
    ),
    min_tail_mapped_samples: int = (
        ADAPTIVE_APPLIED_CORRECTION_MIN_TAIL_MAPPED_SAMPLES
    ),
) -> Dict[str, object]:
    """Assess actually applied correction from successful V11 frames only.

    Per-phase assessment is intentionally independent (never a cumulative
    average across opposite-sign phases, which can cancel). The value is
    accumulated as ``position_advance_scaled - mapped_output_samples*1e6``
    from real successful V11 frame commits, never from the controller's
    planned next-frame effective ppm snapshot.
    """

    required = seconds >= ADAPTIVE_LONG_HORIZON_MIN_SECONDS
    configured_tail_ticks = (
        int(tail_window_ticks)
        if tail_window_ticks is not None
        else min(max(window_ticks, 500), 2000)
    )
    phase_assessments: List[Dict[str, object]] = []
    for fallback_index, phase in enumerate(phases):
        phase_index = int(phase.get("phase_index", fallback_index))
        truth_value = phase.get("true_ppm")
        truth_known = (
            isinstance(truth_value, (int, float))
            and not isinstance(truth_value, bool)
            and math.isfinite(float(truth_value))
            and float(truth_value).is_integer()
        )
        truth_ppm = int(truth_value) if truth_known else None
        tail = phase.get("tail_applied_clock_correction")
        if isinstance(tail, dict):
            mapped_raw = tail.get("mapped_output_samples_total")
            correction_raw = tail.get("correction_scaled_total")
            tail_ticks_raw = tail.get("ticks")
        else:
            mapped_raw = phase.get(
                "tail_mapped_output_samples_total",
                phase.get("applied_mapped_output_samples_total"),
            )
            correction_raw = phase.get(
                "tail_applied_correction_scaled",
                phase.get("applied_correction_scaled"),
            )
            tail_ticks_raw = phase.get("ticks")
        if mapped_raw is None or correction_raw is None:
            full_applied_raw = phase.get("applied_clock_correction")
            if isinstance(full_applied_raw, dict):
                if mapped_raw is None:
                    mapped_raw = full_applied_raw.get(
                        "mapped_output_samples_total"
                    )
                if correction_raw is None:
                    correction_raw = full_applied_raw.get(
                        "correction_scaled_total"
                    )
                if tail_ticks_raw is None:
                    tail_ticks_raw = phase.get("ticks")
        mapped_valid = isinstance(mapped_raw, int) and not isinstance(
            mapped_raw, bool
        )
        correction_valid = isinstance(
            correction_raw, int
        ) and not isinstance(correction_raw, bool)
        tail_ticks = (
            int(tail_ticks_raw)
            if isinstance(tail_ticks_raw, int)
            and not isinstance(tail_ticks_raw, bool)
            else 0
        )
        mapped = int(mapped_raw) if mapped_valid else None
        correction = (
            int(correction_raw) if correction_valid else None
        )
        average_applied = (
            round(correction / mapped, 3)
            if mapped is not None
            and correction is not None
            and mapped > 0
            else None
        )
        full_applied = phase.get("applied_clock_correction")
        full_average = (
            full_applied.get("average_applied_ppm")
            if isinstance(full_applied, dict)
            else phase.get("applied_average_ppm")
        )
        phase_ticks = int(phase.get("ticks") or 0)
        if not truth_known:
            classification = "unknown_truth"
            expected_direction = "unknown"
        elif truth_ppm == 0:
            classification = "zero"
            expected_direction = "zero"
        elif abs(truth_ppm) < distinguishable_ppm:
            classification = "nonzero_below_distinguishable"
            expected_direction = (
                "positive" if truth_ppm > 0 else "negative"
            )
        else:
            classification = "nonzero_distinguishable"
            expected_direction = (
                "positive" if truth_ppm > 0 else "negative"
            )
        observation_sufficient = bool(
            phase_ticks >= window_ticks
            and mapped is not None
            and mapped >= min_tail_mapped_samples
            and tail_ticks > 0
        )
        applicable = False
        checked = False
        passed: Optional[bool] = None
        status = "not_applicable"
        reason: Optional[str] = None
        direction_ok: Optional[bool] = None
        magnitude_ok: Optional[bool] = None
        magnitude_error: Optional[float] = None
        actual_direction = "unknown"
        if not required:
            reason = "short_run_below_long_horizon_threshold"
        elif not truth_known:
            reason = "truth_not_provided"
        elif classification == "nonzero_below_distinguishable":
            reason = "truth_below_distinguishable_threshold"
        else:
            applicable = True
            checked = True
            if mapped is None or correction is None:
                checked = False
                passed = False
                status = "failed"
                reason = "applied_correction_observation_missing"
            elif not observation_sufficient:
                passed = False
                status = "failed"
                reason = "insufficient_tail_observation"
            else:
                assert truth_ppm is not None
                average_value = correction / mapped
                if average_value > 0:
                    actual_direction = "positive"
                elif average_value < 0:
                    actual_direction = "negative"
                else:
                    actual_direction = "zero"
                magnitude_error = round(
                    average_value - truth_ppm, 3
                )
                if truth_ppm == 0:
                    direction_ok = (
                        abs(average_value) <= tolerance_ppm
                    )
                    magnitude_ok = direction_ok
                    if not magnitude_ok:
                        reason = "zero_truth_nonzero_applied_correction"
                else:
                    direction_ok = (
                        average_value > 0.0
                        if truth_ppm > 0
                        else average_value < 0.0
                    )
                    magnitude_ok = (
                        abs(average_value - truth_ppm)
                        <= tolerance_ppm
                    )
                    if not direction_ok:
                        reason = "applied_correction_direction_failed"
                    elif not magnitude_ok:
                        reason = "applied_correction_magnitude_failed"
                passed = bool(direction_ok and magnitude_ok)
                status = "verified" if passed else "failed"
        phase_assessments.append(
            {
                "phase_index": phase_index,
                "true_ppm": truth_ppm,
                "classification": classification,
                "expected_direction": expected_direction,
                "actual_direction": actual_direction,
                "tail_observed_ticks": tail_ticks,
                "tail_mapped_output_samples_total": mapped,
                "tail_correction_scaled_total": correction,
                "average_applied_ppm": average_applied,
                "full_phase_average_applied_ppm": full_average,
                "observation_sufficient": observation_sufficient,
                "min_tail_mapped_samples": min_tail_mapped_samples,
                "applicable": applicable,
                "checked": checked,
                "status": status,
                "passed": passed,
                "reason": reason,
                "direction_ok": direction_ok,
                "magnitude_ok": magnitude_ok,
                "magnitude_error_ppm": magnitude_error,
                "tolerance_ppm": tolerance_ppm,
            }
        )
    applicable_phases = [
        item for item in phase_assessments if item["applicable"]
    ]
    if not required:
        applicable = False
        checked = False
        passed_any: Optional[bool] = None
        status = "not_applicable"
        reason = "short_run_below_long_horizon_threshold"
        note = (
            "short run: applied correction observation is not applicable "
            "and no correction is claimed"
        )
    elif not phase_assessments:
        applicable = False
        checked = False
        passed_any = None
        status = "not_applicable"
        reason = "no_phases"
        note = "no phases available for applied correction observation"
    elif not applicable_phases:
        applicable = False
        checked = False
        passed_any = None
        status = "not_applicable"
        reason = "no_applicable_phases"
        note = (
            "applied correction not applicable (truth unknown or below "
            "distinguishable threshold)"
        )
    else:
        applicable = True
        checked = all(
            bool(item["checked"]) for item in applicable_phases
        )
        failed_phases = [
            item
            for item in applicable_phases
            if item["passed"] is not True
        ]
        passed_any = bool(checked and not failed_phases)
        status = "verified" if passed_any else "failed"
        if failed_phases:
            reason = "phasewise_applied_correction_failed"
        elif not checked:
            reason = "applied_correction_observation_incomplete"
        else:
            reason = None
        note = (
            "actual applied correction verified phasewise from successful "
            "V11 frame source advancement (opposite-sign phases never "
            "cancelled for pass)"
            if passed_any
            else "actual applied correction failed phasewise verification"
        )
    opposite_sign_phases = [
        int(item["true_ppm"])
        for item in phase_assessments
        if item["true_ppm"] is not None
        and abs(int(item["true_ppm"])) >= distinguishable_ppm
    ]
    return {
        "schema": "v12.applied-correction-assessment.v1",
        "method": ADAPTIVE_APPLIED_CORRECTION_METHOD,
        "uses_snapshot_planned_ppm": False,
        "required": required,
        "applicable": applicable,
        "checked": checked,
        "passed": passed_any,
        "status": status,
        "reason": reason,
        "note": note,
        "short_run_no_claim": not required,
        "tolerance_ppm": tolerance_ppm,
        "distinguishable_threshold_ppm": distinguishable_ppm,
        "min_tail_mapped_samples": min_tail_mapped_samples,
        "tail_window_ticks": configured_tail_ticks,
        "phasewise_required": True,
        "cumulative_average_used_for_pass": False,
        "opposite_sign_truth_phase_values": opposite_sign_phases,
        "phases": phase_assessments,
    }


def _evaluate_adaptive_long_horizon(
    *,
    seconds: float,
    phases: Sequence[Dict[str, object]],
    controller: Dict[str, object],
    buffer_diag: Dict[str, object],
    window_ticks: int,
    convergence_tolerance_ppm: float,
    buffer_tolerance_samples: int,
    tail_window_ticks: Optional[int] = None,
    applied_correction_tolerance_ppm: float = (
        ADAPTIVE_APPLIED_CORRECTION_TOLERANCE_PPM
    ),
    applied_correction_distinguishable_ppm: float = (
        ADAPTIVE_APPLIED_CORRECTION_DISTINGUISHABLE_PPM
    ),
    applied_correction_min_tail_mapped_samples: int = (
        ADAPTIVE_APPLIED_CORRECTION_MIN_TAIL_MAPPED_SAMPLES
    ),
) -> Dict[str, object]:
    convergence_limit_ticks = max(window_ticks * 2, 600)
    required = seconds >= ADAPTIVE_LONG_HORIZON_MIN_SECONDS
    applied_correction = _evaluate_applied_correction(
        seconds=seconds,
        phases=phases,
        window_ticks=window_ticks,
        tail_window_ticks=tail_window_ticks,
        tolerance_ppm=applied_correction_tolerance_ppm,
        distinguishable_ppm=applied_correction_distinguishable_ppm,
        min_tail_mapped_samples=(
            applied_correction_min_tail_mapped_samples
        ),
    )
    reasons: List[str] = []
    if not phases:
        reasons.append("no_phases")
    for phase in phases:
        index = int(phase.get("phase_index", 0))
        ticks = int(phase.get("ticks") or 0)
        if ticks <= 0:
            reasons.append("phase_%d_empty" % index)
            continue
        if ticks < window_ticks:
            reasons.append("phase_%d_shorter_than_window" % index)
        if phase.get("converged_within_phase") is not True:
            reasons.append("phase_%d_not_converged" % index)
        convergence_ticks = phase.get("convergence_ticks")
        if (
            convergence_ticks is None
            or int(convergence_ticks) > convergence_limit_ticks
        ):
            reasons.append("phase_%d_convergence_over_limit" % index)
        tail_max = phase.get("tail_estimate_error_ppm_max")
        if tail_max is None or float(tail_max) > convergence_tolerance_ppm:
            reasons.append("phase_%d_tail_error_over_tolerance" % index)
        events = phase.get("controller_events_delta", {})
        if isinstance(events, dict):
            for key in (
                "underrun_events",
                "stall_events",
                "rejection_events",
                "out_of_range_events",
            ):
                if int(events.get(key, 0)) > 0:
                    reasons.append("phase_%d_%s" % (index, key))
        buffer = phase.get("buffer", {})
        target = buffer.get("target_samples_last") if isinstance(buffer, dict) else None
        observed = (
            buffer.get("observed_samples", {})
            if isinstance(buffer, dict)
            else {}
        )
        obs_min = observed.get("min") if isinstance(observed, dict) else None
        obs_max = observed.get("max") if isinstance(observed, dict) else None
        if target is None or obs_min is None or obs_max is None:
            reasons.append("phase_%d_buffer_missing" % index)
        else:
            if (
                int(obs_min)
                < int(target) - buffer_tolerance_samples
                or int(obs_max)
                > int(target) + buffer_tolerance_samples
            ):
                reasons.append("phase_%d_buffer_outside_support" % index)
    if int(controller.get("lock_events", 0) or 0) < 1:
        reasons.append("no_lock_achieved")
    for key in (
        "out_of_range_events",
        "rejection_events",
        "stall_events",
        "underrun_events",
    ):
        if int(controller.get(key, 0) or 0) > 0:
            reasons.append("controller_%s" % key)
    if bool(controller.get("out_of_range")):
        reasons.append("controller_out_of_range")
    if int(controller.get("buffer_control_updates", 0) or 0) <= 0:
        reasons.append("no_buffer_control_updates")
    acct = buffer_diag.get("input_accounting", {})
    frames = buffer_diag.get("frames", {})
    if isinstance(acct, dict):
        if int(acct.get("overflow_rejections", 0) or 0) > 0:
            reasons.append("overflow_rejections")
        if int(acct.get("dropped_queued_samples_total", 0) or 0) > 0:
            reasons.append("dropped_queued_samples")
        if isinstance(frames, dict):
            if int(frames.get("underrun_frames_total", 0) or 0) > 0:
                reasons.append("buffer_underruns")
    if required and applied_correction["status"] == "failed":
        reasons.append("applied_correction_failed")
        for item in applied_correction["phases"]:
            if item["applicable"] and item["passed"] is not True:
                reasons.append(
                    "phase_%d_applied_correction_%s"
                    % (
                        int(item["phase_index"]),
                        item["reason"] or "failed",
                    )
                )
    metrics_ok = len(reasons) == 0
    claimed_verified = bool(required and metrics_ok)
    return {
        "eligible": required,
        "required_for_pass": required,
        "threshold_seconds": ADAPTIVE_LONG_HORIZON_MIN_SECONDS,
        "convergence_tolerance_ppm": convergence_tolerance_ppm,
        "convergence_limit_ticks": convergence_limit_ticks,
        "buffer_support_tolerance_samples": buffer_tolerance_samples,
        "applied_correction": applied_correction,
        "applied_correction_required": bool(
            required and applied_correction["applicable"]
        ),
        "applied_correction_status": applied_correction["status"],
        "metrics_ok": metrics_ok,
        "claimed_verified": claimed_verified,
        "reasons": reasons,
        "note": (
            "long-horizon convergence/tail metrics verified against driver truth"
            if claimed_verified
            else (
                "short wall run (<%.0f s): structural/safety checks only; "
                "does not claim long-horizon convergence or applied "
                "correction"
                % ADAPTIVE_LONG_HORIZON_MIN_SECONDS
                if not required
                else "long-horizon convergence/tail criteria not met"
            )
        ),
    }


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _maxrss_kib() -> float:
    raw = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    # macOS reports bytes; Linux reports KiB.
    return raw / 1024.0 if sys.platform == "darwin" else raw


def _pass_conditions(
    *,
    requested_seconds: float,
    elapsed: float,
    processed_ticks: int,
    minimum_ticks: int,
    input_clock_ppm: int,
    buffer_before_close: Dict[str, object],
    playback: Dict[str, object],
    events: Dict[str, object],
    cleanup: Dict[str, object],
    resource_metrics: Dict[str, object],
    exceptions: Sequence[object],
    adaptive_clock: bool = False,
    adaptive_correction: Optional[Dict[str, object]] = None,
) -> Dict[str, Optional[bool]]:
    acct = buffer_before_close["input_accounting"]
    frames = buffer_before_close["frames"]
    resampler = buffer_before_close["resampler"]
    output_clock = buffer_before_close["output_clock"]
    correction_ok = True
    if adaptive_clock:
        if adaptive_correction is None:
            correction_ok = False
        else:
            correction_status = adaptive_correction.get("status")
            if correction_status == "verified":
                correction_ok = True
            elif correction_status == "failed":
                correction_ok = False
            else:
                correction_ok = None
    elif input_clock_ppm > 0:
        correction_ok = (
            int(resampler["correction_scaled"]) > 0
            and resampler["correction_direction"]
            == "faster_input_consume_more"
        )
    elif input_clock_ppm < 0:
        correction_ok = (
            int(resampler["correction_scaled"]) < 0
            and resampler["correction_direction"]
            == "slower_input_consume_less"
        )
    else:
        correction_ok = (
            int(resampler["correction_scaled"]) == 0
            and resampler["correction_direction"] == "none"
        )
    return {
        "elapsed_ge_requested": elapsed >= requested_seconds,
        "minimum_work_ticks_met": processed_ticks >= minimum_ticks,
        "input_batches_observed": int(acct["accepted_samples_total"]) > 0,
        "samples_processed": (
            int(frames["mapped_output_samples_total"]) > 0
            and int(frames["output_samples_total"]) > 0
        ),
        "sample_conservation_ok": bool(acct["sample_conservation_ok"]),
        "byte_conservation_ok": bool(acct["byte_conservation_ok"]),
        "output_sample_partition_ok": bool(
            acct["output_sample_partition_ok"]
        ),
        "clock_accounting_ok": bool(acct["clock_accounting_ok"]),
        "position_identity_ok": bool(resampler["position_identity_ok"]),
        "correction_observed": correction_ok,
        "no_overflow": int(acct["overflow_rejections"]) == 0
        and int(acct["dropped_queued_samples_total"]) == 0,
        "no_underrun": int(frames["underrun_frames_total"]) == 0,
        "queue_peak_within_limit": int(acct["queue_peak_samples"])
        <= int(buffer_before_close["max_queue_samples"]),
        "output_clock_started": bool(buffer_before_close["started"]),
        "turns_observed": (
            int(playback["turns_started"]) >= 1
            and int(playback["turns_completed"]) >= 1
            and int(playback["turns_unfinished"]) == 0
        ),
        "complete_playback_receipts": (
            int(playback.get("turn_receipts_completed_count", 0))
            == int(playback["turns_started"])
            and int(
                playback.get(
                    "turn_receipts_completed_with_frames_count", 0
                )
            )
            == int(playback["turns_started"])
            and int(playback.get("turn_receipts_other_count", 0)) == 0
            and int(
                playback.get(
                    "turn_receipts_completed_consumed_frames_total", 0
                )
            )
            > 0
            and isinstance(
                playback.get("last_completed_receipt"), dict
            )
            and playback["last_completed_receipt"].get("state")
            == "completed"
            and playback["last_completed_receipt"].get("terminal") is True
            and int(
                playback["last_completed_receipt"].get(
                    "consumed_frames", 0
                )
            )
            > 0
        ),
        "playback_finished_clean": bool(
            playback["active_playback_at_end"] is False
        ),
        "lip_final_zero": bool(playback["lip_final_zero"] is True),
        "lip_activity_valid": (
            bool(playback["lip_final_zero"] is True)
            and int(events.get("lip_audio_count", 0))
            >= max(1, int(playback["turns_completed"]))
            and float(events.get("lip_max_value", 0.0)) > 0.0
            and int(events.get("lip_reset_count", 0)) > 0
            and int(playback.get("lip_reset_events", 0)) > 0
            and int(events.get("lip_reset_count", 0))
            >= int(playback["turns_completed"])
        ),
        "no_error_events": int(events["error_count"]) == 0,
        "asr_idle_no_history": int(events["asr_opened_total"]) == 0,
        "cleanup_ok": bool(cleanup["cleanup_ok"]),
        "resource_metrics_present": (
            float(resource_metrics["maxrss_kib"]) > 0.0
            and float(resource_metrics["cpu_total_s"]) >= 0.0
        ),
        "no_exceptions": len(exceptions) == 0,
    }


def run_v11_stability(
    *,
    seconds: float,
    input_clock_ppm: int = 200,
    source_seed: int = 11,
    adaptive_clock: bool = False,
    true_ppm: Optional[int] = None,
    adaptive_initial_ppm: int = 0,
    adaptive_window_ticks: int = 400,
    adaptive_estimate_interval_ticks: int = 5,
    adaptive_target_samples: Optional[int] = None,
) -> Dict[str, object]:
    """Run an actual wall-clock V11/V12 pure-Python stability session."""

    if not isinstance(adaptive_clock, bool):
        raise TypeError("adaptive_clock must be a bool")
    if not adaptive_clock and (
        true_ppm is not None
        or adaptive_initial_ppm != 0
        or adaptive_window_ticks != 400
        or adaptive_estimate_interval_ticks != 5
        or adaptive_target_samples is not None
    ):
        raise ValueError("adaptive options require adaptive_clock=True")
    if (
        not isinstance(seconds, (int, float))
        or isinstance(seconds, bool)
        or not math.isfinite(float(seconds))
        or float(seconds) <= 0.0
    ):
        raise ValueError("seconds must be a positive finite number")
    seconds = float(seconds)
    if (
        not isinstance(input_clock_ppm, int)
        or isinstance(input_clock_ppm, bool)
        or abs(input_clock_ppm) > V11_MAX_INPUT_CLOCK_PPM
    ):
        raise ValueError(
            "input_clock_ppm must be an integer within +/-%d"
            % V11_MAX_INPUT_CLOCK_PPM
        )
    if adaptive_clock:
        if (
            not isinstance(adaptive_initial_ppm, int)
            or isinstance(adaptive_initial_ppm, bool)
            or abs(adaptive_initial_ppm) > V11_MAX_INPUT_CLOCK_PPM
        ):
            raise ValueError(
                "adaptive_initial_ppm must be an integer within +/-%d"
                % V11_MAX_INPUT_CLOCK_PPM
            )
        if true_ppm is not None and (
            not isinstance(true_ppm, int)
            or isinstance(true_ppm, bool)
            or abs(true_ppm) > V11_MAX_INPUT_CLOCK_PPM
        ):
            raise ValueError(
                "true_ppm must be an integer within +/-%d"
                % V11_MAX_INPUT_CLOCK_PPM
            )
        if true_ppm is None:
            switch_at = seconds / 2.0
            truth_phases = [
                (0.0, switch_at, 200),
                (switch_at, seconds, -200),
            ]
        else:
            truth_phases = [(0.0, seconds, int(true_ppm))]
    else:
        truth_phases = [(0.0, seconds, int(input_clock_ppm))]
    initial_clock_ppm = (
        adaptive_initial_ppm if adaptive_clock else input_clock_ppm
    )

    exceptions: List[Dict[str, object]] = []
    session: Optional[BufferedVoiceSession] = None
    transport: Optional[BoundedSyntheticTransport] = None
    asr_transport = BoundedNullAsrTransport()
    start_utc = _utc_now_iso()
    start_mono = time.monotonic()
    cpu_start = resource.getrusage(resource.RUSAGE_SELF)
    last_stage = "setup"
    processed_ticks = 0
    input_chunks_pushed = 0
    turns_started = 0
    turns_completed = 0
    turn_in_flight = False
    drain_ms_total = 0
    finish_events_count = 0
    advance_events_returned = 0
    buffer_level_min: Optional[int] = None
    buffer_level_max: Optional[int] = None
    event_counts = {
        "total": 0,
        "error_count": 0,
        "vad_count": 0,
        "barge_in_count": 0,
        "transcript_count": 0,
        "segment_receipt_count": 0,
        "turn_receipt_count": 0,
        "turn_receipt_completed_count": 0,
        "turn_receipt_completed_with_frames_count": 0,
        "turn_receipt_completed_consumed_frames_total": 0,
        "turn_receipt_other_count": 0,
        "last_completed_receipt": None,
        "lip_count": 0,
        "lip_audio_count": 0,
        "lip_reset_count": 0,
        "lip_max_value": 0.0,
    }
    buffer_before_close: Dict[str, object] = {}
    duplex_before_close: Dict[str, object] = {}
    playback_before_close: Dict[str, object] = {}
    cleanup: Dict[str, object] = {}
    failures_at_end: Optional[Dict[str, object]] = None
    adaptive_tracker: Optional[_AdaptiveStabilityTracker] = None
    adaptive_final: Optional[Dict[str, object]] = None
    controller_snapshot: Dict[str, object] = {}
    accepted_samples_pushed_total = 0
    try:
        source = synthetic_voice_pcm(
            16000,
            sample_rate=16000,
            seed=source_seed,
            amp=STABILITY_INPUT_AMP,
            env_hz=(2.3, 4.7),
        )
        source_bytes = len(source)
        transport = BoundedSyntheticTransport(
            chunk_ms=TICK_MS, segment_ms=STABILITY_SEGMENT_MS
        )

        def on_event(event) -> None:
            event_counts["total"] += 1
            if event.type == "error":
                event_counts["error_count"] += 1
            elif event.type == "vad":
                event_counts["vad_count"] += 1
            elif event.type == "barge_in":
                event_counts["barge_in_count"] += 1
            elif event.type == "transcript":
                event_counts["transcript_count"] += 1
            elif event.type == "segment_receipt":
                event_counts["segment_receipt_count"] += 1
            elif event.type == "turn_receipt":
                event_counts["turn_receipt_count"] += 1
                if (
                    event.state == "completed"
                    and event.terminal is True
                    and event.consumed_frames is not None
                    and int(event.consumed_frames) > 0
                ):
                    event_counts["turn_receipt_completed_count"] += 1
                    event_counts[
                        "turn_receipt_completed_with_frames_count"
                    ] += 1
                    event_counts[
                        "turn_receipt_completed_consumed_frames_total"
                    ] += int(event.consumed_frames)
                    event_counts["last_completed_receipt"] = {
                        "state": event.state,
                        "reason": event.reason,
                        "playback_id": event.playback_id,
                        "turn_id": event.turn_id,
                        "terminal": bool(event.terminal),
                        "consumed_frames": int(event.consumed_frames),
                        "position_ms": event.position_ms,
                    }
                else:
                    event_counts["turn_receipt_other_count"] += 1
            elif event.type == "lip":
                event_counts["lip_count"] += 1
                if event.state == "audio":
                    event_counts["lip_audio_count"] += 1
                elif event.state == "reset":
                    event_counts["lip_reset_count"] += 1
                if event.lip_value is not None:
                    event_counts["lip_max_value"] = max(
                        float(event_counts["lip_max_value"]),
                        float(event.lip_value),
                    )

        last_stage = "session_init"
        session = BufferedVoiceSession(
            asr_transport=asr_transport,
            tts_transport=transport,
            render_backend="python",
            echo_enabled=False,
            input_clock_ppm=initial_clock_ppm,
            startup_fill_samples=STABILITY_STARTUP_SAMPLES,
            max_queue_samples=STABILITY_MAX_QUEUE_SAMPLES,
            **(
                {
                    "adaptive_clock": True,
                    "adaptive_window_ticks": adaptive_window_ticks,
                    "adaptive_estimate_interval_ticks": (
                        adaptive_estimate_interval_ticks
                    ),
                    **(
                        {"adaptive_target_samples": adaptive_target_samples}
                        if adaptive_target_samples is not None
                        else {}
                    ),
                }
                if adaptive_clock
                else {}
            ),
            voice_enabled=True,
            lip_capable=True,
            barge_in_enabled=False,
            vad_config=V06_VAD_CONFIG,
            asr_config=AsrConfig(final_timeout_ms=None),
            input_generation=1,
            input_turn_id="stability-input-turn",
            session_id="stability-session",
            scope_id="stability-scope",
            character_id="synthetic-character",
            max_events=128,
            max_lipsync_history=64,
            max_segment_receipts=32,
            max_turn_receipts=8,
            max_asr_results=8,
            on_event=on_event,
        )
        if adaptive_clock:
            tail_window_ticks = min(
                max(adaptive_window_ticks, 500), 2000
            )
            adaptive_tracker = _AdaptiveStabilityTracker(
                phases=truth_phases,
                window_ticks=adaptive_window_ticks,
                tail_window_ticks=tail_window_ticks,
                convergence_tolerance_ppm=(
                    ADAPTIVE_CONVERGENCE_TOLERANCE_PPM
                ),
            )

        def push_stream(offset_bytes: int, sample_count: int) -> int:
            nonlocal input_chunks_pushed
            accepted = 0
            want_bytes = sample_count * 2
            data = bytearray()
            pos = offset_bytes % source_bytes
            while len(data) < want_bytes:
                take = min(want_bytes - len(data), source_bytes - pos)
                data.extend(source[pos : pos + take])
                pos = (pos + take) % source_bytes
            index = 0
            chunk_index = 0
            while index < len(data):
                size = STABILITY_CHUNK_SIZES[
                    chunk_index % len(STABILITY_CHUNK_SIZES)
                ]
                accepted += session.push_input(data[index : index + size])
                index += size
                chunk_index += 1
                input_chunks_pushed += 1
            return accepted

        # Initial startup fill, then real-time wall-clock loop.
        accepted_samples_pushed_total = push_stream(
            0, STABILITY_STARTUP_SAMPLES
        )
        initial_prefill_accepted = accepted_samples_pushed_total
        byte_cursor = STABILITY_STARTUP_SAMPLES * 2
        delivered_after = 0
        producer_acc = 0
        produced_total = 0
        last_applied_generation: Optional[int] = None
        last_applied_advance_scaled = 0
        last_applied_mapped_samples = 0
        if adaptive_clock:
            applied_baseline = session.applied_clock_snapshot()
            last_applied_generation = int(
                applied_baseline["input_stream_generation"]
            )
            last_applied_advance_scaled = int(
                applied_baseline["advance_scaled_total"]
            )
            last_applied_mapped_samples = int(
                applied_baseline["mapped_output_samples_total"]
            )
        next_tick_time = time.monotonic()
        next_turn_tick = 1
        tick = 0
        last_stage = "wall_run"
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
            tick += 1
            tick_elapsed = now - start_mono
            phase_index = 0
            true_ppm_now = (
                int(truth_phases[0][2]) if truth_phases else 0
            )
            if adaptive_clock:
                last_phase_index = len(truth_phases) - 1
                for candidate_index, (
                    _start_s,
                    end_s,
                    candidate_ppm,
                ) in enumerate(truth_phases):
                    if (
                        tick_elapsed < end_s
                        or candidate_index == last_phase_index
                    ):
                        phase_index = candidate_index
                        true_ppm_now = int(candidate_ppm)
                        break
            if (
                session.active_playback_handle is None
                and tick >= next_turn_tick
            ):
                turn_id = "stability-turn-%d" % turns_started
                session.start_text_turn(turn_id)
                session.append_text_segment(
                    "SYNTHETIC_STABILITY", "stability-seg-%d" % turns_started
                )
                session.end_text_input()
                turns_started += 1
                turn_in_flight = True
                next_turn_tick = tick + STABILITY_TURN_INTERVAL_TICKS
            advance_events = session.advance_output(TICK_MS)
            advance_events_returned += len(advance_events)
            processed_ticks += 1
            applied_advance_delta = 0
            applied_mapped_delta = 0
            if adaptive_clock:
                applied_now = session.applied_clock_snapshot()
                current_generation = int(
                    applied_now["input_stream_generation"]
                )
                if current_generation == last_applied_generation:
                    applied_advance_delta = (
                        int(applied_now["advance_scaled_total"])
                        - last_applied_advance_scaled
                    )
                    applied_mapped_delta = (
                        int(applied_now["mapped_output_samples_total"])
                        - last_applied_mapped_samples
                    )
                else:
                    applied_advance_delta = int(
                        applied_now["advance_scaled_total"]
                    )
                    applied_mapped_delta = int(
                        applied_now["mapped_output_samples_total"]
                    )
                    last_applied_generation = current_generation
                if applied_advance_delta < 0:
                    applied_advance_delta = 0
                if applied_mapped_delta < 0:
                    applied_mapped_delta = 0
                last_applied_advance_scaled = int(
                    applied_now["advance_scaled_total"]
                )
                last_applied_mapped_samples = int(
                    applied_now["mapped_output_samples_total"]
                )
            if turn_in_flight and session.active_playback_handle is None:
                turns_completed += 1
                turn_in_flight = False
            # Producer delivers samples generated during this wall interval
            # using exact integer incremental clock timing + bounded jitter.
            producer_acc += 160 * (
                V11_SAMPLE_POSITION_SCALE + true_ppm_now
            )
            increment = producer_acc // V11_SAMPLE_POSITION_SCALE
            producer_acc %= V11_SAMPLE_POSITION_SCALE
            produced_total += increment
            want = produced_total + STABILITY_JITTER[
                tick % len(STABILITY_JITTER)
            ]
            delta = want - delivered_after
            accepted_delta = 0
            if delta > 0:
                accepted_delta = push_stream(byte_cursor, delta)
                accepted_samples_pushed_total += accepted_delta
                byte_cursor = (byte_cursor + delta * 2) % source_bytes
                delivered_after += delta
            level = session.buffered_samples
            if buffer_level_min is None or level < buffer_level_min:
                buffer_level_min = level
            if buffer_level_max is None or level > buffer_level_max:
                buffer_level_max = level
            if adaptive_tracker is not None:
                adaptive_tracker.update(
                    elapsed_s=time.monotonic() - start_mono,
                    phase_index=phase_index,
                    true_ppm=float(true_ppm_now),
                    accepted_delta=accepted_delta
                    + (
                        initial_prefill_accepted
                        if tick == 1
                        else 0
                    ),
                    output_samples_delta=160,
                    applied_advance_scaled_delta=(
                        applied_advance_delta
                    ),
                    applied_mapped_samples_delta=(
                        applied_mapped_delta
                    ),
                    snapshot=session.adaptive_progress_snapshot(),
                    buffered_after_push=level,
                )
            next_tick_time += TICK_SECONDS

        # Explicit finish/end semantics: flush input tail, then V10 drain.
        last_stage = "finish_input"
        finish_events_count = len(session.finish_input())
        if turn_in_flight and session.active_playback_handle is None:
            turns_completed += 1
            turn_in_flight = False
        last_stage = "drain"
        drain_events = session.drain(10)
        drain_ms_total += 10
        finish_events_count += len(drain_events)
        for _ in range(200):
            dd = session.duplex_diagnostics()
            pending_asr = int(dd["drain"]["pending_asr_active"] or 0) + int(
                dd["drain"]["pending_asr_queued"] or 0
            )
            if (
                session.active_playback_handle is None
                and pending_asr == 0
            ):
                break
            drain_events = session.drain(10)
            drain_ms_total += 10
            finish_events_count += len(drain_events)
            if turn_in_flight and session.active_playback_handle is None:
                turns_completed += 1
                turn_in_flight = False
        if turn_in_flight and session.active_playback_handle is None:
            turns_completed += 1
            turn_in_flight = False

        last_stage = "snapshot"
        buffer_before_close = session.buffer_diagnostics()
        if adaptive_clock:
            controller_snapshot = dict(
                buffer_before_close.get("adaptive", {}) or {}
            )
            if adaptive_tracker is not None:
                adaptive_final = adaptive_tracker.finalize()
        duplex_before_close = session.duplex_diagnostics()
        pending_asr_end = int(
            duplex_before_close["drain"]["pending_asr_active"] or 0
        ) + int(duplex_before_close["drain"]["pending_asr_queued"] or 0)
        playback_before_close = {
            "turns_started": turns_started,
            "turns_completed": turns_completed,
            "turns_unfinished": turns_started - turns_completed,
            "active_playback_at_end": session.active_playback_handle
            is not None,
            "pending_asr_at_end": pending_asr_end,
            "lip_final_zero": session.current_mouth == 0.0,
            "turn_receipts_completed_count": int(
                event_counts["turn_receipt_completed_count"]
            ),
            "turn_receipts_completed_with_frames_count": int(
                event_counts[
                    "turn_receipt_completed_with_frames_count"
                ]
            ),
            "turn_receipts_completed_consumed_frames_total": int(
                event_counts[
                    "turn_receipt_completed_consumed_frames_total"
                ]
            ),
            "turn_receipts_other_count": int(
                event_counts["turn_receipt_other_count"]
            ),
            "last_completed_receipt": event_counts[
                "last_completed_receipt"
            ],
            "lip_audio_events": int(event_counts["lip_audio_count"]),
            "lip_reset_events": int(event_counts["lip_reset_count"]),
            "lip_max_value": float(event_counts["lip_max_value"]),
        }
        last_stage = "close"
        session.close()
        cleanup = {
            "session_closed": session.closed,
            "close_errors": int(session.diagnostics().get("close_errors", 0)),
            "sink_closed": bool(
                session.duplex_diagnostics()["sink"]["closed"]
            ),
            "input_buffer_empty": session.buffered_samples == 0
            and session.pending_odd_bytes == 0,
            "transport_closed": transport.closed,
            "asr_transport_closed": asr_transport.closed,
            "transport_active_segments": transport.diagnostics()[
                "active_segments"
            ],
            "transport_retains_history": transport.diagnostics()[
                "retains_history"
            ],
        }
        cleanup["cleanup_ok"] = bool(
            cleanup["session_closed"]
            and cleanup["close_errors"] == 0
            and cleanup["sink_closed"]
            and cleanup["input_buffer_empty"]
            and cleanup["transport_closed"]
            and cleanup["asr_transport_closed"]
            and cleanup["transport_active_segments"] == 0
            and cleanup["transport_retains_history"] is False
        )
    except Exception as exc:
        exceptions.append(
            {
                "stage": last_stage,
                "type": type(exc).__name__,
                "code": getattr(exc, "code", None),
            }
        )
        if session is not None:
            try:
                if not session.closed:
                    session.close()
                cleanup = {
                    "session_closed": session.closed,
                    "close_errors": int(
                        session.diagnostics().get("close_errors", 0)
                    ),
                    "input_buffer_empty": session.diagnostics()
                    .get("buffer", {})
                    .get("input_accounting", {})
                    .get("buffered_samples")
                    == 0,
                    "transport_closed": bool(
                        transport is not None and transport.closed
                    ),
                    "asr_transport_closed": asr_transport.closed,
                    "cleanup_ok": False,
                }
            except Exception:
                cleanup = {"cleanup_ok": False}

    end_mono = time.monotonic()
    end_utc = _utc_now_iso()
    cpu_end = resource.getrusage(resource.RUSAGE_SELF)
    elapsed_s = end_mono - start_mono
    cpu_user = max(0.0, cpu_end.ru_utime - cpu_start.ru_utime)
    cpu_system = max(0.0, cpu_end.ru_stime - cpu_start.ru_stime)
    cpu_total = cpu_user + cpu_system
    cpu_util = cpu_total / elapsed_s if elapsed_s > 0 else 0.0
    resource_metrics = {
        "maxrss_kib": round(_maxrss_kib(), 3),
        "cpu_user_s": round(cpu_user, 6),
        "cpu_system_s": round(cpu_system, 6),
        "cpu_total_s": round(cpu_total, 6),
        "cpu_utilization_ratio": round(cpu_util, 6),
    }
    minimum_ticks = max(1, int(float(seconds) * 100 * 0.5))
    asr_diag = asr_transport.diagnostics()
    events_summary = dict(event_counts)
    events_summary["asr_opened_total"] = asr_diag["opened_total"]
    events_summary["returned_advance_event_items"] = advance_events_returned
    events_summary["finish_drain_event_items"] = finish_events_count
    if buffer_before_close:
        buffer_for_conditions = buffer_before_close
    else:
        buffer_for_conditions = {
            "input_accounting": {
                "accepted_samples_total": 0,
                "sample_conservation_ok": False,
                "byte_conservation_ok": False,
                "output_sample_partition_ok": False,
                "clock_accounting_ok": False,
                "overflow_rejections": 0,
                "dropped_queued_samples_total": 0,
                "queue_peak_samples": 0,
            },
            "frames": {
                "mapped_output_samples_total": 0,
                "output_samples_total": 0,
                "underrun_frames_total": 0,
            },
            "resampler": {
                "correction_scaled": 0,
                "correction_direction": "none",
                "position_identity_ok": False,
            },
            "max_queue_samples": STABILITY_MAX_QUEUE_SAMPLES,
            "started": False,
        }
    playback_for_conditions = playback_before_close or {
        "turns_started": 0,
        "turns_completed": 0,
        "turns_unfinished": turns_started - turns_completed,
        "active_playback_at_end": True,
        "pending_asr_at_end": 0,
        "lip_final_zero": False,
        "turn_receipts_completed_count": 0,
        "turn_receipts_completed_with_frames_count": 0,
        "turn_receipts_completed_consumed_frames_total": 0,
        "turn_receipts_other_count": 0,
        "last_completed_receipt": None,
        "lip_audio_events": 0,
        "lip_reset_events": 0,
        "lip_max_value": 0.0,
    }
    cleanup_for_conditions = cleanup or {"cleanup_ok": False}
    adaptive_phases_final: List[Dict[str, object]] = []
    adaptive_stages_final: List[Dict[str, object]] = []
    adaptive_long_horizon: Optional[Dict[str, object]] = None
    adaptive_correction_assessment: Optional[Dict[str, object]] = None
    if adaptive_clock:
        if not controller_snapshot and session is not None:
            try:
                controller_snapshot = dict(
                    session.adaptive_diagnostics()
                )
            except Exception:
                controller_snapshot = {}
        if adaptive_final is None and adaptive_tracker is not None:
            try:
                adaptive_final = adaptive_tracker.finalize()
            except Exception:
                adaptive_final = {"phases": [], "stages": []}
        if adaptive_final is None:
            adaptive_final = {"phases": [], "stages": []}
        adaptive_phases_final = list(adaptive_final["phases"])
        adaptive_stages_final = list(adaptive_final["stages"])
        adaptive_long_horizon = _evaluate_adaptive_long_horizon(
            seconds=seconds,
            phases=adaptive_phases_final,
            controller=controller_snapshot,
            buffer_diag=buffer_for_conditions,
            window_ticks=adaptive_window_ticks,
            convergence_tolerance_ppm=ADAPTIVE_CONVERGENCE_TOLERANCE_PPM,
            buffer_tolerance_samples=(
                ADAPTIVE_BUFFER_SUPPORT_TOLERANCE_SAMPLES
            ),
            tail_window_ticks=(
                adaptive_tracker.tail_window_ticks
                if adaptive_tracker is not None
                else None
            ),
            applied_correction_tolerance_ppm=(
                ADAPTIVE_APPLIED_CORRECTION_TOLERANCE_PPM
            ),
            applied_correction_distinguishable_ppm=(
                ADAPTIVE_APPLIED_CORRECTION_DISTINGUISHABLE_PPM
            ),
            applied_correction_min_tail_mapped_samples=(
                ADAPTIVE_APPLIED_CORRECTION_MIN_TAIL_MAPPED_SAMPLES
            ),
        )
        adaptive_correction_assessment = adaptive_long_horizon[
            "applied_correction"
        ]
    pass_conditions = _pass_conditions(
        requested_seconds=seconds,
        elapsed=elapsed_s,
        processed_ticks=processed_ticks,
        minimum_ticks=minimum_ticks,
        input_clock_ppm=input_clock_ppm,
        buffer_before_close=buffer_for_conditions,
        playback=playback_for_conditions,
        events=events_summary,
        cleanup=cleanup_for_conditions,
        resource_metrics=resource_metrics,
        exceptions=exceptions,
        adaptive_clock=adaptive_clock,
        adaptive_correction=adaptive_correction_assessment,
    )
    adaptive_report: Optional[Dict[str, object]] = None
    if adaptive_clock:
        assert adaptive_long_horizon is not None
        assert adaptive_correction_assessment is not None
        phases_final = adaptive_phases_final
        stages_final = adaptive_stages_final
        long_horizon = adaptive_long_horizon
        target_samples = controller_snapshot.get("target_samples")
        bounds = controller_snapshot.get("bounds_ppm")
        effective_ppm = controller_snapshot.get("effective_ppm")
        history_points = int(
            controller_snapshot.get("history_points", 0) or 0
        )
        history_capacity = int(
            controller_snapshot.get("history_capacity", 0) or 0
        )
        enabled_bounded_ok = bool(
            controller_snapshot.get("enabled") is True
            and controller_snapshot.get("mode") == "adaptive_clock"
            and target_samples is not None
            and isinstance(bounds, list)
            and len(bounds) == 2
            and effective_ppm is not None
            and int(bounds[0]) <= int(effective_ppm) <= int(bounds[1])
            and history_capacity == adaptive_window_ticks
            and 0 <= history_points <= history_capacity
            and int(
                controller_snapshot.get("buffer_control_updates", 0) or 0
            )
            > 0
        )
        clean_events_ok = bool(
            all(
                int(controller_snapshot.get(key, 0) or 0) == 0
                for key in (
                    "out_of_range_events",
                    "rejection_events",
                    "stall_events",
                    "underrun_events",
                )
            )
            and not bool(controller_snapshot.get("out_of_range"))
        )
        buffer_support_ok = bool(phases_final)
        for phase in phases_final:
            if int(phase.get("ticks") or 0) <= 0:
                buffer_support_ok = False
                break
            buffer_info = phase.get("buffer", {})
            target = (
                buffer_info.get("target_samples_last")
                if isinstance(buffer_info, dict)
                else None
            )
            observed = (
                buffer_info.get("observed_samples", {})
                if isinstance(buffer_info, dict)
                else {}
            )
            obs_min = (
                observed.get("min") if isinstance(observed, dict) else None
            )
            obs_max = (
                observed.get("max") if isinstance(observed, dict) else None
            )
            if target is None or obs_min is None or obs_max is None:
                buffer_support_ok = False
                break
            if (
                int(obs_min)
                < int(target) - ADAPTIVE_BUFFER_SUPPORT_TOLERANCE_SAMPLES
                or int(obs_max)
                > int(target) + ADAPTIVE_BUFFER_SUPPORT_TOLERANCE_SAMPLES
            ):
                buffer_support_ok = False
                break
        long_claim_ok = (
            bool(long_horizon["claimed_verified"])
            if bool(long_horizon["required_for_pass"])
            else bool(
                (not bool(long_horizon["eligible"]))
                and (not bool(long_horizon["claimed_verified"]))
            )
        )
        pass_conditions.update(
            {
                "adaptive_controller_enabled_and_bounded": (
                    enabled_bounded_ok
                ),
                "adaptive_clean_supported_events": clean_events_ok,
                "adaptive_buffer_within_support": buffer_support_ok,
                "adaptive_long_horizon_claim": long_claim_ok,
            }
        )
        adaptive_report = {
            "schema": "v12.adaptive-stability.v1",
            "enabled": True,
            "truth_driver_only": {
                "note": (
                    "true synthetic ppm is applied only by the driver producer; "
                    "controller receives causal V11 observations only"
                ),
                "schedule": [
                    {
                        "start_s": round(float(start_s), 6),
                        "end_s": round(float(end_s), 6),
                        "true_ppm": int(ppm_value),
                    }
                    for start_s, end_s, ppm_value in truth_phases
                ],
                "jitter_pattern_samples": list(STABILITY_JITTER),
            },
            "initial_ppm": initial_clock_ppm,
            "window_ticks": adaptive_window_ticks,
            "window_semantics": (
                "window_ticks counts new accepted-sample observations "
                "(deque points), not every output tick unconditionally; "
                "400 observations are about 4 s only when new accepted "
                "samples arrive every 10 ms tick and longer when arrivals "
                "are sparse"
            ),
            "estimate_interval_ticks": adaptive_estimate_interval_ticks,
            "target_samples": target_samples,
            "signal_semantics": {
                "driver_truth": (
                    "truth_driver_only.schedule and phases[].true_ppm; "
                    "driver-only synthetic producer offset, never passed "
                    "to the session or controller"
                ),
                "estimated": (
                    "controller.estimate_ppm/raw_estimate_ppm and "
                    "phases[].estimate_ppm from causal V11 observations"
                ),
                "planned_controller_snapshot": (
                    "controller.effective_ppm and phases[].effective_ppm "
                    "are tick-end controller snapshots for the next frame; "
                    "they are not proof of actually applied correction"
                ),
                "actually_applied": (
                    "adaptive.applied_correction, "
                    "phases[].applied_clock_correction and "
                    "phases[].tail_applied_clock_correction from cumulative "
                    "successful V11 frame source position advancement minus "
                    "mapped output samples (scaled 1e6)"
                ),
            },
            "controller": controller_snapshot,
            "phases": phases_final,
            "stages": stages_final,
            "applied_correction": {
                **adaptive_correction_assessment,
                "totals": adaptive_final.get(
                    "applied_correction_totals", {}
                ),
                "cumulative_average_used_for_pass": False,
                "phasewise_required": True,
            },
            "long_horizon": long_horizon,
            "long_convergence_verified": bool(
                long_horizon["claimed_verified"]
            ),
            "correction_observed_applicable": bool(
                adaptive_correction_assessment["applicable"]
            ),
            "correction_observed_status": (
                adaptive_correction_assessment["status"]
            ),
            "support_conditions": {
                "long_horizon_min_seconds": (
                    ADAPTIVE_LONG_HORIZON_MIN_SECONDS
                ),
                "convergence_tolerance_ppm": (
                    ADAPTIVE_CONVERGENCE_TOLERANCE_PPM
                ),
                "convergence_limit_ticks": long_horizon[
                    "convergence_limit_ticks"
                ],
                "tail_window_ticks": (
                    adaptive_tracker.tail_window_ticks
                    if adaptive_tracker is not None
                    else None
                ),
                "applied_correction_method": (
                    ADAPTIVE_APPLIED_CORRECTION_METHOD
                ),
                "applied_correction_tolerance_ppm": (
                    ADAPTIVE_APPLIED_CORRECTION_TOLERANCE_PPM
                ),
                "applied_correction_distinguishable_threshold_ppm": (
                    ADAPTIVE_APPLIED_CORRECTION_DISTINGUISHABLE_PPM
                ),
                "applied_correction_min_tail_mapped_samples": (
                    ADAPTIVE_APPLIED_CORRECTION_MIN_TAIL_MAPPED_SAMPLES
                ),
                "applied_correction_phasewise_required": True,
                "buffer_support_tolerance_samples": (
                    ADAPTIVE_BUFFER_SUPPORT_TOLERANCE_SAMPLES
                ),
                "assumptions": [
                    "streaming producer delivers accepted samples at least once per adaptive stall window while active",
                    "bounded deterministic per-tick arrival jitter pattern ±2 samples with odd input chunking",
                    "stable truth offset within adaptive bounds ±10000 ppm; out-of-range requires deterministic acceptance tests",
                    "default adaptive window is 400 new accepted-sample observations (about 4 s only when every 10 ms tick has new accepted samples; longer if arrivals are sparse); short wall runs below %.0f s never claim long-horizon convergence or applied correction"
                    % ADAPTIVE_LONG_HORIZON_MIN_SECONDS,
                ],
            },
        }
    ok = all(
        value is True
        or (key == "correction_observed" and value is None)
        for key, value in pass_conditions.items()
    )
    report: Dict[str, object] = {
        "schema": STABILITY_REPORT_SCHEMA,
        "ok": bool(ok),
        "requested_seconds": seconds,
        "started_utc": start_utc,
        "finished_utc": end_utc,
        "monotonic_elapsed_s": round(elapsed_s, 6),
        "requested_duration_met": elapsed_s >= seconds,
        "processed_output_ticks": processed_ticks,
        "processed_output_ms": processed_ticks * TICK_MS,
        "minimum_required_ticks": minimum_ticks,
        "input_chunks_pushed": input_chunks_pushed,
        "input_clock_ppm": initial_clock_ppm,
        "jitter_pattern_samples": list(STABILITY_JITTER),
        "source_profile": {
            "kind": "deterministic_synthetic_cyclic_nonzero",
            "sample_rate": 16000,
            "amplitude_below_vad_threshold": STABILITY_INPUT_AMP,
            "seed": source_seed,
            "bytes_retained": 16000 * 2,
        },
        "buffer": buffer_for_conditions,
        "buffer_level_after_push_samples": {
            "min": buffer_level_min,
            "max": buffer_level_max,
        },
        "duplex_clock": {
            "engine_now_ms": duplex_before_close.get("clock", {}).get(
                "engine_now_ms"
            ),
            "asr_now_ms": duplex_before_close.get("clock", {}).get(
                "asr_now_ms"
            ),
            "steps_completed": duplex_before_close.get("steps_completed"),
            "drain_ticks_completed": duplex_before_close.get(
                "drain_ticks_completed"
            ),
            "rendered_24k_frames_total": duplex_before_close.get(
                "rendered_24k_frames_total"
            ),
            "reference_16k_frames_total": duplex_before_close.get(
                "reference_16k_frames_total"
            ),
        },
        "playback": playback_for_conditions,
        "events": events_summary,
        "finish_and_drain": {
            "finish_input_called": bool(buffer_for_conditions.get("input_finished")),
            "finish_event_items": finish_events_count,
            "drain_ms_total": drain_ms_total,
            "drain_calls": buffer_for_conditions.get("output_clock", {}).get(
                "drain_calls"
            ),
            "tail_flush_frames_total": buffer_for_conditions.get(
                "frames", {}
            ).get("tail_flush_frames_total"),
        },
        "transport": transport.diagnostics()
        if transport is not None
        else {"closed": False, "retains_history": False},
        "asr_transport": asr_diag,
        "resource": resource_metrics,
        "exceptions": exceptions,
        "cleanup": cleanup_for_conditions,
        "pass_conditions": pass_conditions,
        "notes": [
            "wall-clock run uses time.monotonic pacing with real V11 work per tick",
            "echo disabled to avoid expensive DSP; V10 pure rendered reference path remains active",
            "bounded transport retains no request/emission history; ASR double retains counters only",
            "no raw audio, paths, credentials, host or user data in report",
        ],
    }
    if adaptive_report is not None:
        report["adaptive"] = adaptive_report
        report["notes"].append(
            "V12 adaptive clock is explicit opt-in; controller never receives true ppm"
        )
        report["notes"].append(
            "adaptive applied correction is verified only from successful V11 frame accounting; estimation, planned controller snapshot, actually applied correction, and driver-only truth are reported separately"
        )
        if not adaptive_report["long_horizon"]["required_for_pass"]:
            report["notes"].append(
                "short wall run does not claim long-horizon convergence or applied correction (not applicable)"
            )
        elif adaptive_correction_assessment is not None:
            if adaptive_correction_assessment["status"] == "not_applicable":
                report["notes"].append(
                    "applied correction not applicable for this long run (truth unknown/below distinguishable threshold or insufficient observation)"
                )
            elif adaptive_correction_assessment["status"] == "failed":
                report["notes"].append(
                    "applied correction verification failed phasewise; see adaptive.applied_correction.phases"
                )
            else:
                report["notes"].append(
                    "applied correction verified phasewise from successful V11 frame accounting"
                )
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "V11/V12 pure-Python wall-clock stability CLI"
        )
    )
    parser.add_argument(
        "--seconds",
        type=float,
        required=True,
        help="monotonic wall-clock run duration in seconds (e.g. 1800)",
    )
    parser.add_argument(
        "--input-clock-ppm",
        type=int,
        default=200,
        help="fixed V11 mode input clock ppm (default +200)",
    )
    parser.add_argument(
        "--adaptive",
        "--adaptive-clock",
        dest="adaptive_clock",
        action="store_true",
        help="V12 opt-in adaptive clock estimation/dynamic buffer control",
    )
    parser.add_argument(
        "--true-ppm",
        type=int,
        default=None,
        help=(
            "adaptive driver-only constant true ppm; default driver schedule "
            "is +200 first half -> -200 second half"
        ),
    )
    parser.add_argument(
        "--adaptive-initial-ppm",
        type=int,
        default=0,
        help="adaptive initial estimate guess (default 0; true ppm not required)",
    )
    parser.add_argument(
        "--adaptive-window-ticks",
        type=int,
        default=400,
        help=(
            "adaptive estimator window in new accepted-sample observations "
            "(default 400; about 4 s only when samples arrive every 10 ms "
            "tick, longer when arrivals are sparse)"
        ),
    )
    parser.add_argument(
        "--adaptive-estimate-interval-ticks",
        type=int,
        default=5,
        help="adaptive estimate update interval ticks (default 5)",
    )
    parser.add_argument(
        "--adaptive-target-samples",
        type=int,
        default=None,
        help="optional adaptive pre-output buffer target samples",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit sanitized JSON report"
    )
    args = parser.parse_args(argv)
    if not args.adaptive_clock and (
        args.true_ppm is not None
        or args.adaptive_initial_ppm != 0
        or args.adaptive_window_ticks != 400
        or args.adaptive_estimate_interval_ticks != 5
        or args.adaptive_target_samples is not None
    ):
        parser.error("adaptive options require --adaptive-clock")
    if args.adaptive_clock and args.true_ppm is not None and (
        abs(args.true_ppm) > V11_MAX_INPUT_CLOCK_PPM
    ):
        parser.error("--true-ppm must be within +/-10000")
    try:
        report = run_v11_stability(
            seconds=args.seconds,
            input_clock_ppm=args.input_clock_ppm,
            adaptive_clock=args.adaptive_clock,
            true_ppm=args.true_ppm,
            adaptive_initial_ppm=args.adaptive_initial_ppm,
            adaptive_window_ticks=args.adaptive_window_ticks,
            adaptive_estimate_interval_ticks=(
                args.adaptive_estimate_interval_ticks
            ),
            adaptive_target_samples=args.adaptive_target_samples,
        )
    except Exception as exc:
        report = {
            "schema": STABILITY_REPORT_SCHEMA,
            "ok": False,
            "requested_seconds": args.seconds,
            "exceptions": [
                {
                    "stage": "cli",
                    "type": type(exc).__name__,
                    "code": getattr(exc, "code", None),
                }
            ],
        }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok"):
            suffix = ""
            adaptive = report.get("adaptive")
            if isinstance(adaptive, dict):
                suffix = (
                    " adaptive_ok=%s long_convergence_verified=%s lock_events=%s"
                    % (
                        str(adaptive["controller"].get("state")),
                        adaptive["long_convergence_verified"],
                        adaptive["controller"].get("lock_events"),
                    )
                )
            print(
                "V11/V12 stability OK: elapsed=%.3fs ticks=%d mapped_samples=%d "
                "queue_peak=%s rss_kib=%s cpu_s=%s%s"
                % (
                    float(report["monotonic_elapsed_s"]),
                    int(report["processed_output_ticks"]),
                    int(
                        report["buffer"]["frames"][
                            "mapped_output_samples_total"
                        ]
                    ),
                    report["buffer"]["input_accounting"]["queue_peak_samples"],
                    report["resource"]["maxrss_kib"],
                    report["resource"]["cpu_total_s"],
                    suffix,
                )
            )
        else:
            failed = [
                k
                for k, v in report.get("pass_conditions", {}).items()
                if not v
            ]
            print(
                "V11 stability FAILED: exceptions=%s failed_conditions=%s"
                % (report.get("exceptions"), failed)
            )
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
