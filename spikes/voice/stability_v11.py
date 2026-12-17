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
) -> Dict[str, bool]:
    acct = buffer_before_close["input_accounting"]
    frames = buffer_before_close["frames"]
    resampler = buffer_before_close["resampler"]
    output_clock = buffer_before_close["output_clock"]
    correction_ok = True
    if input_clock_ppm > 0:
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
) -> Dict[str, object]:
    """Run an actual wall-clock V11 pure-Python stability session."""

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
            input_clock_ppm=input_clock_ppm,
            startup_fill_samples=STABILITY_STARTUP_SAMPLES,
            max_queue_samples=STABILITY_MAX_QUEUE_SAMPLES,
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

        def push_stream(offset_bytes: int, sample_count: int) -> None:
            nonlocal input_chunks_pushed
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
                session.push_input(data[index : index + size])
                index += size
                chunk_index += 1
                input_chunks_pushed += 1

        # Initial startup fill, then real-time wall-clock loop.
        push_stream(0, STABILITY_STARTUP_SAMPLES)
        byte_cursor = STABILITY_STARTUP_SAMPLES * 2
        delivered_after = 0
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
            if turn_in_flight and session.active_playback_handle is None:
                turns_completed += 1
                turn_in_flight = False
            # Producer delivers samples generated during this wall interval
            # using exact integer cumulative input-clock timing + jitter.
            target = (
                tick
                * 160
                * (V11_SAMPLE_POSITION_SCALE + input_clock_ppm)
            ) // V11_SAMPLE_POSITION_SCALE
            want = target + STABILITY_JITTER[tick % len(STABILITY_JITTER)]
            delta = want - delivered_after
            if delta > 0:
                push_stream(byte_cursor, delta)
                byte_cursor = (byte_cursor + delta * 2) % source_bytes
                delivered_after += delta
            level = session.buffered_samples
            if buffer_level_min is None or level < buffer_level_min:
                buffer_level_min = level
            if buffer_level_max is None or level > buffer_level_max:
                buffer_level_max = level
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
    )
    ok = all(pass_conditions.values())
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
        "input_clock_ppm": input_clock_ppm,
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
    return report


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V11 pure-Python wall-clock stability CLI"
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
        help="explicit input clock ppm (default +200)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit sanitized JSON report"
    )
    args = parser.parse_args(argv)
    try:
        report = run_v11_stability(
            seconds=args.seconds, input_clock_ppm=args.input_clock_ppm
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
            print(
                "V11 stability OK: elapsed=%.3fs ticks=%d mapped_samples=%d "
                "queue_peak=%s rss_kib=%s cpu_s=%s"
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
