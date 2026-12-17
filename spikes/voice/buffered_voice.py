"""V11 explicit opt-in elastic input buffering / clock-skew adapter over V10.

V11 is a light adapter around :class:`duplex_voice.DuplexVoiceSession`. It
accepts arbitrary 16 kHz mono PCM16LE byte chunks (including odd byte tails
split across calls), buffers whole samples in a bounded queue, and is driven by
an independent integer-millisecond output clock. Existing V10 strict 10 ms
render/reference/echo/VAD/ASR/lifecycle behavior is reused unchanged: every
rendered V10 tick receives a complete 320-byte 16 kHz frame and still captures
its echo reference only from the actual rendered output.

Clock skew is handled by actual fractional-position linear-interpolation
resampling with an integer scaled source position (1e6 units/sample), not by
dropping whole frames, zero-filling frames, or changing counters alone:

    input_clock_ppm > 0: input clock faster (more input samples per output
        second); source position advances (1e6+ppm)/1e6 per output sample.
    input_clock_ppm < 0: input clock slower; source position advances
        (1e6+ppm)/1e6 (fewer samples read, interpolation repeats/warps).

Underrun zero frames (when insufficient input is available after start) and
final tail zero-padding are separately accounted and are never reported as
clock correction. Odd trailing bytes are carried across push calls; an odd
byte discarded at finish/reset/close is counted. The adapter does no content,
dialogue, or character policy decisions.

V12 adds an explicit opt-in adaptive mode (``adaptive_clock=True``) driven by
the causal :class:`adaptive_clock.AdaptiveClockController`. The controller
only observes accepted-input/output-clock totals, pre-output buffer level,
underrun, and queue rejection; it never receives the true producer ppm. It
estimates a bounded window slope and adjusts the per-tick effective
resampling step within explicit bounds/slew limits while retaining all V11
integer-phase, interpolation, conservation, lifecycle, and failure-cleanup
semantics. Default ``adaptive_clock=False`` keeps the fixed-ppm V11 path.
"""

from __future__ import annotations

from collections import deque
from itertools import islice
import math
import struct
from typing import Callable, Deque, Dict, List, Optional, Tuple

from adaptive_clock import (
    ADAPTIVE_ABS_MAX_PPM,
    ADAPTIVE_CLOCK_DIAGNOSTICS_SCHEMA,
    AdaptiveClockController,
)
from duplex_voice import (
    DuplexVoiceSession,
    V10_INPUT_TICK_BYTES,
    V10_INPUT_TICK_FRAMES,
    V10_MAX_ADVANCE_MS,
    V10_TICK_MS,
)
from voice_session import VoiceSessionError, VoiceSessionEvent


V11_BUFFER_DIAGNOSTICS_SCHEMA = "v11.buffered-voice.diagnostics.v1"
V11_SAMPLE_POSITION_SCALE = 1_000_000
V11_MAX_INPUT_CLOCK_PPM = 10_000
V11_MAX_OUTPUT_CALL_MS = V10_MAX_ADVANCE_MS
V12_ADAPTIVE_DEFAULT_WINDOW_TICKS = 400
V12_ADAPTIVE_DEFAULT_ESTIMATE_INTERVAL_TICKS = 5
V12_ADAPTIVE_DEFAULT_DEADBAND_SAMPLES = 4
V12_ADAPTIVE_DEFAULT_KP = 200.0
V12_ADAPTIVE_DEFAULT_MAX_TRIM_PPM = 2000
V12_ADAPTIVE_DEFAULT_MAX_EFFECTIVE_STEP_PPM = 50
V12_ADAPTIVE_DEFAULT_MAX_ESTIMATE_STEP_PPM = 200.0
V12_ADAPTIVE_DEFAULT_FILTER_ALPHA = 0.25
V12_ADAPTIVE_DEFAULT_STALL_TICKS = 10
_SILENCE_FRAME = b"\x00\x00" * V10_INPUT_TICK_FRAMES
_INT16_MIN = -32768
_INT16_MAX = 32767
_BLOCKED_DIRECT = frozenset(
    {"step", "advance", "poll", "feed_input_pcm", "push_reference_pcm"}
)
_OBSERVER_BLOCKED_DELEGATES = frozenset(
    {
        "playback_engine",
        "input_pipeline",
        "lip_processor",
        "echo_processor",
        "barge_in_controller",
        "drain_events",
    }
)


def _bytes_nbytes(value: object) -> Optional[int]:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        return None
    if isinstance(value, memoryview):
        return value.nbytes
    return len(value)


def _strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _minimum_queue_samples_for_ppm(ppm: int) -> int:
    """Exact worst-phase source samples needed for one 160-output frame."""

    step_scaled = V11_SAMPLE_POSITION_SCALE + ppm
    phase_rem = (
        V10_INPUT_TICK_FRAMES * step_scaled
    ) % V11_SAMPLE_POSITION_SCALE
    phase_gcd = (
        math.gcd(phase_rem, V11_SAMPLE_POSITION_SCALE)
        if phase_rem
        else V11_SAMPLE_POSITION_SCALE
    )
    max_start_fraction_scaled = (
        V11_SAMPLE_POSITION_SCALE - phase_gcd
    )
    max_last_position_scaled = (
        max_start_fraction_scaled
        + (V10_INPUT_TICK_FRAMES - 1) * step_scaled
    )
    need_index_ceil = (
        max_last_position_scaled + V11_SAMPLE_POSITION_SCALE - 1
    ) // V11_SAMPLE_POSITION_SCALE
    return need_index_ceil + 1


def _interpolate(s0: int, s1: int, frac: int) -> int:
    delta = s1 - s0
    half = V11_SAMPLE_POSITION_SCALE // 2
    if delta >= 0:
        value = s0 + (delta * frac + half) // V11_SAMPLE_POSITION_SCALE
    else:
        value = s0 - ((-delta) * frac + half) // V11_SAMPLE_POSITION_SCALE
    if value < _INT16_MIN:
        return _INT16_MIN
    if value > _INT16_MAX:
        return _INT16_MAX
    return value


class BufferedVoiceSession:
    """V11 arbitrary-chunk input buffer + output-clock elastic resampler.

    Parameters
    ----------
    input_clock_ppm:
        Explicit integer input-clock offset relative to the nominal 16 kHz
        output clock (supported +/-10000 ppm; tested at +/-200 ppm). Positive
        means the input clock is faster / produces more samples per output
        second. The adapter requires this explicit clock assumption rather
        than silently guessing drift from buffer occupancy.
    startup_fill_samples:
        Source samples required before the first output clock tick starts.
        ``None`` defaults to ``min(320, max_queue_samples)`` (20 ms when the
        default bound allows it). Zero disables startup gating and permits
        immediate accounted underrun frames if the queue is empty.
    max_queue_samples:
        Hard bound on buffered whole input samples. Push pre-checks the
        complete pending byte + new chunk before copying/enqueuing and rejects
        atomically if the bound would be exceeded.
    frame_observer:
        Optional read-only callback ``(frame_pcm_320, metadata)`` invoked for
        every exact 320-byte input frame passed into V10 ``step`` (including
        underrun zero frames and tail-padded frames, identified by metadata).
        Exceptions are counted/isolated; the callback must not mutate adapter.
    """

    def __init__(
        self,
        *,
        asr_transport: object,
        tts_transport: object,
        render_backend: str = "python",
        helper_path: Optional[object] = None,
        echo_enabled: bool = False,
        input_clock_ppm: int = 0,
        startup_fill_samples: Optional[int] = None,
        max_queue_samples: int = 3200,
        frame_observer: Optional[Callable[[bytes, Dict[str, object]], None]] = None,
        rendered_pcm_observer: Optional[
            Callable[[Dict[str, object]], None]
        ] = None,
        adaptive_clock: bool = False,
        adaptive_window_ticks: int = V12_ADAPTIVE_DEFAULT_WINDOW_TICKS,
        adaptive_estimate_interval_ticks: int = (
            V12_ADAPTIVE_DEFAULT_ESTIMATE_INTERVAL_TICKS
        ),
        adaptive_target_samples: Optional[int] = None,
        adaptive_min_ppm: int = -ADAPTIVE_ABS_MAX_PPM,
        adaptive_max_ppm: int = ADAPTIVE_ABS_MAX_PPM,
        adaptive_deadband_samples: int = (
            V12_ADAPTIVE_DEFAULT_DEADBAND_SAMPLES
        ),
        adaptive_kp_ppm_per_sample: float = V12_ADAPTIVE_DEFAULT_KP,
        adaptive_max_trim_ppm: int = V12_ADAPTIVE_DEFAULT_MAX_TRIM_PPM,
        adaptive_max_effective_step_ppm: int = (
            V12_ADAPTIVE_DEFAULT_MAX_EFFECTIVE_STEP_PPM
        ),
        adaptive_max_estimate_step_ppm: float = (
            V12_ADAPTIVE_DEFAULT_MAX_ESTIMATE_STEP_PPM
        ),
        adaptive_filter_alpha: float = V12_ADAPTIVE_DEFAULT_FILTER_ALPHA,
        adaptive_stall_ticks: int = V12_ADAPTIVE_DEFAULT_STALL_TICKS,
        **kwargs: object,
    ) -> None:
        if not isinstance(adaptive_clock, bool):
            raise TypeError("adaptive_clock must be a bool")
        if not _strict_int(input_clock_ppm) or abs(input_clock_ppm) > V11_MAX_INPUT_CLOCK_PPM:
            raise ValueError(
                "input_clock_ppm must be an integer within +/-%d"
                % V11_MAX_INPUT_CLOCK_PPM
            )
        if not _strict_int(max_queue_samples) or max_queue_samples <= 0:
            raise ValueError("max_queue_samples must be a positive integer")
        adaptive_defaults = (
            adaptive_window_ticks == V12_ADAPTIVE_DEFAULT_WINDOW_TICKS
            and adaptive_estimate_interval_ticks
            == V12_ADAPTIVE_DEFAULT_ESTIMATE_INTERVAL_TICKS
            and adaptive_target_samples is None
            and adaptive_min_ppm == -ADAPTIVE_ABS_MAX_PPM
            and adaptive_max_ppm == ADAPTIVE_ABS_MAX_PPM
            and adaptive_deadband_samples
            == V12_ADAPTIVE_DEFAULT_DEADBAND_SAMPLES
            and adaptive_kp_ppm_per_sample == V12_ADAPTIVE_DEFAULT_KP
            and adaptive_max_trim_ppm
            == V12_ADAPTIVE_DEFAULT_MAX_TRIM_PPM
            and adaptive_max_effective_step_ppm
            == V12_ADAPTIVE_DEFAULT_MAX_EFFECTIVE_STEP_PPM
            and adaptive_max_estimate_step_ppm
            == V12_ADAPTIVE_DEFAULT_MAX_ESTIMATE_STEP_PPM
            and adaptive_filter_alpha == V12_ADAPTIVE_DEFAULT_FILTER_ALPHA
            and adaptive_stall_ticks
            == V12_ADAPTIVE_DEFAULT_STALL_TICKS
        )
        if not adaptive_clock and not adaptive_defaults:
            raise ValueError(
                "adaptive_* options require adaptive_clock=True"
            )
        if not _strict_int(adaptive_min_ppm) or not _strict_int(
            adaptive_max_ppm
        ):
            raise ValueError("adaptive ppm bounds must be strict integers")
        if (
            adaptive_min_ppm < -ADAPTIVE_ABS_MAX_PPM
            or adaptive_max_ppm > ADAPTIVE_ABS_MAX_PPM
            or adaptive_min_ppm > adaptive_max_ppm
        ):
            raise ValueError(
                "adaptive ppm bounds must satisfy -10000 <= min <= max <= 10000"
            )
        if adaptive_clock:
            minimum_queue = max(
                _minimum_queue_samples_for_ppm(ppm)
                for ppm in range(
                    adaptive_min_ppm, adaptive_max_ppm + 1
                )
            )
        else:
            minimum_queue = _minimum_queue_samples_for_ppm(input_clock_ppm)
        if max_queue_samples < minimum_queue:
            raise ValueError(
                "max_queue_samples must be >= %d for %s "
                "(one full interpolated 160-sample frame); got %d"
                % (
                    minimum_queue,
                    (
                        "adaptive ppm bounds [%d, %d]"
                        % (adaptive_min_ppm, adaptive_max_ppm)
                        if adaptive_clock
                        else "input_clock_ppm=%d" % input_clock_ppm
                    ),
                    max_queue_samples,
                )
            )
        if startup_fill_samples is None:
            startup_fill_samples = min(320, max_queue_samples)
        if (
            not _strict_int(startup_fill_samples)
            or startup_fill_samples < 0
            or startup_fill_samples > max_queue_samples
        ):
            raise ValueError(
                "startup_fill_samples must be an integer in [0, max_queue_samples]"
            )
        if frame_observer is not None and not callable(frame_observer):
            raise TypeError("frame_observer must be callable or None")
        if rendered_pcm_observer is not None and not callable(
            rendered_pcm_observer
        ):
            raise TypeError(
                "rendered_pcm_observer must be callable or None"
            )

        adaptive_controller: Optional[AdaptiveClockController] = None
        if adaptive_clock:
            if adaptive_target_samples is None:
                adaptive_target_samples = max(
                    startup_fill_samples, minimum_queue
                )
            if (
                not _strict_int(adaptive_target_samples)
                or adaptive_target_samples < minimum_queue
                or adaptive_target_samples > max_queue_samples
            ):
                raise ValueError(
                    "adaptive_target_samples must be in [%d, max_queue_samples]"
                    % minimum_queue
                )
            adaptive_controller = AdaptiveClockController(
                initial_ppm=input_clock_ppm,
                target_samples=adaptive_target_samples,
                window_ticks=adaptive_window_ticks,
                estimate_interval_ticks=adaptive_estimate_interval_ticks,
                min_ppm=adaptive_min_ppm,
                max_ppm=adaptive_max_ppm,
                deadband_samples=adaptive_deadband_samples,
                kp_ppm_per_sample=adaptive_kp_ppm_per_sample,
                max_trim_ppm=adaptive_max_trim_ppm,
                max_effective_step_ppm=adaptive_max_effective_step_ppm,
                max_estimate_step_ppm=adaptive_max_estimate_step_ppm,
                filter_alpha=adaptive_filter_alpha,
                stall_ticks=adaptive_stall_ticks,
            )

        self._session = DuplexVoiceSession(
            asr_transport=asr_transport,
            tts_transport=tts_transport,
            render_backend=render_backend,
            helper_path=helper_path,
            echo_enabled=echo_enabled,
            rendered_pcm_observer=rendered_pcm_observer,
            **kwargs,
        )
        self._adaptive = adaptive_controller
        self._input_clock_ppm = input_clock_ppm
        self._step_scaled = (
            V11_SAMPLE_POSITION_SCALE + adaptive_controller.effective_ppm
            if adaptive_controller is not None
            else V11_SAMPLE_POSITION_SCALE + input_clock_ppm
        )
        self._startup_fill_samples = startup_fill_samples
        self._max_queue_samples = max_queue_samples
        self._frame_observer = frame_observer

        self._samples: Deque[int] = deque()
        self._pending_byte = b""
        self._source_base_index = 0
        self._next_pos_scaled = 0
        self._generation_mapped_output_samples = 0
        self._generation_advance_scaled_total = 0
        self._input_stream_generation = 1
        self._generation_resets = 0

        self._started = False
        self._startup_bypassed_at_finish = False
        self._input_finished = False
        self._clock_remainder_ms = 0
        self._startup_wait_calls = 0
        self._startup_wait_ticks_total = 0
        self._startup_wait_ms_total = 0
        self._requested_output_ms_total = 0
        self._rendered_output_ms_total = 0
        self._discarded_output_remainder_ms_total = 0
        self._output_clock_ticks_total = 0
        self._advance_attempted_ticks_total = 0
        self._failed_step_ticks_total = 0
        self._failed_step_ms_total = 0
        self._unexecuted_step_ticks_total = 0
        self._unexecuted_step_ms_total = 0
        self._attempted_frames_total = 0
        self._failed_step_attempts_total = 0
        self._failed_step_by_kind = {
            "resampled": 0,
            "underrun": 0,
            "tail_flush": 0,
            "tail_pad": 0,
        }
        self._failed_step_mapped_samples_total = 0
        self._failed_step_underrun_samples_total = 0
        self._failed_step_tail_pad_samples_total = 0
        self._last_failed_frame: Optional[Dict[str, object]] = None
        self._frames_rendered_total = 0
        self._output_samples_total = 0
        self._mapped_output_samples_total = 0
        self._interpolated_output_samples_total = 0
        self._exact_source_output_samples_total = 0
        self._underrun_frames_total = 0
        self._underrun_samples_total = 0
        self._tail_flush_frames_total = 0
        self._tail_flush_output_ms_total = 0
        self._tail_pad_frames_total = 0
        self._tail_pad_samples_total = 0
        self._tail_flush_started = False
        self._tail_flush_finished = False
        self._tail_skipped_samples_total = 0
        self._drain_ms_total = 0
        self._drain_calls = 0

        self._accepted_bytes_total = 0
        self._accepted_samples_total = 0
        self._retired_samples_total = 0
        self._dropped_queued_samples_total = 0
        self._dropped_queued_bytes_total = 0
        self._dropped_incomplete_bytes_total = 0
        self._overflow_rejections = 0
        self._queue_peak_samples = 0
        self._queue_peak_buffered_bytes = 0
        self._frame_observer_errors = 0
        self._frame_observer_reentrant_rejections = 0
        self._in_frame_observer = False
        self._failure_cleanup_dropped_samples_total = 0
        self._failure_cleanup_dropped_bytes_total = 0
        self._failure_code: Optional[str] = None
        self._last_frame: Optional[Dict[str, object]] = None

    # ------------------------------------------------------------------ lifecycle helpers
    def _drop_buffer(
        self, *, reset_generation: bool = False, failure: bool = False
    ) -> None:
        if self._samples:
            count = len(self._samples)
            self._dropped_queued_samples_total += count
            self._dropped_queued_bytes_total += count * 2
            if failure:
                self._failure_cleanup_dropped_samples_total += count
                self._failure_cleanup_dropped_bytes_total += count * 2
            self._samples.clear()
        if self._pending_byte:
            self._dropped_incomplete_bytes_total += len(self._pending_byte)
            if failure:
                self._failure_cleanup_dropped_bytes_total += len(
                    self._pending_byte
                )
            self._pending_byte = b""
        if reset_generation:
            self._source_base_index = 0
            self._next_pos_scaled = 0
            self._generation_mapped_output_samples = 0
            self._generation_advance_scaled_total = 0
            self._input_stream_generation += 1
            self._generation_resets += 1

    def _reset_input_flow(self) -> None:
        """Clear old-generation bytes/phase and reset startup/clock remainder."""

        self._drop_buffer(reset_generation=True)
        self._started = False
        self._startup_bypassed_at_finish = False
        if self._clock_remainder_ms:
            self._discarded_output_remainder_ms_total += (
                self._clock_remainder_ms
            )
            self._clock_remainder_ms = 0
        if self._adaptive is not None:
            self._adaptive.reset("flow_reset")
            self._step_scaled = (
                V11_SAMPLE_POSITION_SCALE + self._adaptive.effective_ppm
            )

    def _record_session_failure(self, exc: BaseException) -> None:
        try:
            if self._session.closed or getattr(
                self._session, "duplex_failed", False
            ):
                self._drop_buffer(failure=True)
                diag = self._session.duplex_diagnostics()
                self._failure_code = (
                    diag.get("failure_code")
                    or getattr(exc, "code", None)
                    or "duplex_failed"
                )
                if self._adaptive is not None:
                    self._adaptive.mark_failed(self._failure_code)
        except Exception:
            pass

    def _ensure_mutable(self) -> None:
        if self._in_frame_observer:
            self._frame_observer_reentrant_rejections += 1
            raise VoiceSessionError("callback_reentrant")
        try:
            self._session._check_mutable()
        except VoiceSessionError as exc:
            self._record_session_failure(exc)
            raise

    def _require_voice(self, operation: str) -> None:
        if not self._session.voice_enabled:
            self._session._emit_error(
                "voice_disabled", reason=operation
            )
            raise VoiceSessionError("voice_disabled")

    def _reject_direct(self, operation: str) -> None:
        self._ensure_mutable()
        self._session._emit_error("buffer_mode_active", reason=operation)
        raise VoiceSessionError("buffer_mode_active")

    def _retire_before(self, index: int) -> None:
        while self._samples and self._source_base_index < index:
            self._samples.popleft()
            self._source_base_index += 1
            self._retired_samples_total += 1

    def _update_queue_peak(self) -> None:
        samples = len(self._samples)
        if samples > self._queue_peak_samples:
            self._queue_peak_samples = samples
        buffered_bytes = samples * 2 + len(self._pending_byte)
        if buffered_bytes > self._queue_peak_buffered_bytes:
            self._queue_peak_buffered_bytes = buffered_bytes

    # ------------------------------------------------------------------ input API
    def push_input(self, pcm: object) -> int:
        """Accept arbitrary 16 kHz mono PCM16LE bytes into bounded queue.

        Odd trailing bytes are carried across callback calls. Oversized chunks
        are rejected atomically before copying/enqueuing; returns the count of
        newly completed whole samples accepted.
        """

        self._ensure_mutable()
        self._require_voice("buffer_input_rejected")
        if self._input_finished:
            self._session._emit_error(
                "input_finished", reason="buffer_input_rejected"
            )
            raise VoiceSessionError("input_finished")
        raw_nbytes = _bytes_nbytes(pcm)
        if raw_nbytes is None:
            self._session._emit_error(
                "buffer_input_invalid", reason="bytes_like_required"
            )
            raise TypeError("pcm must be bytes-like")
        pending_len = len(self._pending_byte)
        new_samples = (pending_len + raw_nbytes) // 2
        if new_samples == 0 and raw_nbytes == 0:
            return 0
        if len(self._samples) + new_samples > self._max_queue_samples:
            self._overflow_rejections += 1
            if self._adaptive is not None:
                self._adaptive.on_rejection()
            self._session._emit_error(
                "input_queue_overflow", reason="limit_exceeded"
            )
            raise VoiceSessionError("input_queue_overflow")
        raw = bytes(pcm)
        combined = self._pending_byte + raw
        if len(combined) % 2:
            whole = combined[:-1]
            self._pending_byte = combined[-1:]
        else:
            whole = combined
            self._pending_byte = b""
        if whole:
            unpacked = struct.unpack("<%dh" % (len(whole) // 2), whole)
            self._samples.extend(unpacked)
        self._accepted_bytes_total += len(raw)
        self._accepted_samples_total += new_samples
        self._update_queue_peak()
        return new_samples

    feed_input = push_input

    # ------------------------------------------------------------------ output clock / resampler
    def _prepare_output_frame(
        self,
    ) -> Tuple[bytes, Dict[str, object], Dict[str, object]]:
        """Read-only prepare one normal output frame (commit after V10 success)."""

        pos_start = self._next_pos_scaled
        step = self._step_scaled
        pos_last = pos_start + (V10_INPUT_TICK_FRAMES - 1) * step
        need_index = pos_last // V11_SAMPLE_POSITION_SCALE
        if pos_last % V11_SAMPLE_POSITION_SCALE:
            need_index += 1
        base = self._source_base_index
        needed = need_index - base + 1
        if needed <= 0 or needed > len(self._samples):
            return _SILENCE_FRAME, {
                "kind": "underrun",
                "mapped_samples": 0,
                "interpolated_samples": 0,
                "exact_source_samples": 0,
                "under_run_samples": V10_INPUT_TICK_FRAMES,
                "tail_pad_samples": 0,
                "source_position_start_scaled": pos_start,
                "source_position_end_scaled": pos_start,
                "queue_samples_after": len(self._samples),
            }, {"type": "underrun"}
        available = list(islice(self._samples, needed))
        out = bytearray()
        pos = pos_start
        interpolated = 0
        exact = 0
        for _ in range(V10_INPUT_TICK_FRAMES):
            idx = pos // V11_SAMPLE_POSITION_SCALE
            frac = pos - idx * V11_SAMPLE_POSITION_SCALE
            rel = idx - base
            s0 = available[rel]
            if frac == 0:
                value = s0
                exact += 1
            else:
                s1 = available[rel + 1]
                value = _interpolate(s0, s1, frac)
                interpolated += 1
            out.extend(struct.pack("<h", value))
            pos += step
        retire_count = pos // V11_SAMPLE_POSITION_SCALE - base
        if retire_count < 0:
            retire_count = 0
        if retire_count > len(self._samples):
            retire_count = len(self._samples)
        return bytes(out), {
            "kind": "resampled",
            "mapped_samples": V10_INPUT_TICK_FRAMES,
            "interpolated_samples": interpolated,
            "exact_source_samples": exact,
            "under_run_samples": 0,
            "tail_pad_samples": 0,
            "source_position_start_scaled": pos_start,
            "source_position_end_scaled": pos,
            "queue_samples_after": len(self._samples) - retire_count,
        }, {
            "type": "resampled",
            "retire_count": retire_count,
            "next_pos_scaled": pos,
            "interpolated_samples": interpolated,
            "exact_source_samples": exact,
            "step_scaled_used": step,
        }

    def _prepare_tail_frame(
        self,
    ) -> Optional[Tuple[bytes, Dict[str, object], Dict[str, object]]]:
        """Read-only prepare one tail flush frame without pre-retiring samples."""

        if not self._samples:
            return None
        base = self._source_base_index
        available = list(self._samples)
        last_idx = base + len(available) - 1
        pos_start = self._next_pos_scaled
        pos = pos_start
        step = self._step_scaled
        out = bytearray()
        mapped = 0
        interpolated = 0
        exact = 0
        while mapped < V10_INPUT_TICK_FRAMES:
            if pos > last_idx * V11_SAMPLE_POSITION_SCALE:
                break
            idx = pos // V11_SAMPLE_POSITION_SCALE
            frac = pos - idx * V11_SAMPLE_POSITION_SCALE
            rel = idx - base
            if rel < 0 or rel >= len(available):
                break
            if frac == 0:
                value = available[rel]
                exact += 1
            else:
                if rel + 1 >= len(available):
                    break
                value = _interpolate(
                    available[rel], available[rel + 1], frac
                )
                interpolated += 1
            out.extend(struct.pack("<h", value))
            mapped += 1
            pos += step
        if mapped == 0:
            return None
        done = True
        if mapped == V10_INPUT_TICK_FRAMES:
            if pos <= last_idx * V11_SAMPLE_POSITION_SCALE:
                idx = pos // V11_SAMPLE_POSITION_SCALE
                frac = pos - idx * V11_SAMPLE_POSITION_SCALE
                rel = idx - base
                if 0 <= rel < len(available):
                    if frac == 0:
                        if rel < len(available):
                            done = False
                    elif rel + 1 < len(available):
                        done = False
        pad_samples = V10_INPUT_TICK_FRAMES - mapped
        frame = bytes(out) + b"\x00\x00" * pad_samples
        if done:
            commit = {
                "type": "tail",
                "final": True,
                "retire_all": True,
                "next_pos_scaled": pos,
                "interpolated_samples": interpolated,
                "exact_source_samples": exact,
                "step_scaled_used": step,
            }
            queue_after = 0
        else:
            retire_count = pos // V11_SAMPLE_POSITION_SCALE - base
            if retire_count < 0:
                retire_count = 0
            if retire_count > len(self._samples):
                retire_count = len(self._samples)
            commit = {
                "type": "tail",
                "final": False,
                "retire_all": False,
                "retire_count": retire_count,
                "next_pos_scaled": pos,
                "interpolated_samples": interpolated,
                "exact_source_samples": exact,
                "step_scaled_used": step,
            }
            queue_after = len(self._samples) - retire_count
        info = {
            "kind": "tail_pad" if pad_samples else "tail_flush",
            "mapped_samples": mapped,
            "interpolated_samples": interpolated,
            "exact_source_samples": exact,
            "under_run_samples": 0,
            "tail_pad_samples": pad_samples,
            "source_position_start_scaled": pos_start,
            "source_position_end_scaled": pos,
            "queue_samples_after": queue_after,
        }
        return frame, info, commit

    def _step_application_frame(
        self,
        frame: bytes,
        info: Dict[str, object],
        commit: Dict[str, object],
        *,
        tail: bool = False,
    ) -> List[VoiceSessionEvent]:
        meta = dict(info)
        meta["frame_index"] = self._attempted_frames_total + 1
        meta["v10_clock_ms_before"] = self._session.now_ms
        meta["tail_flush"] = tail
        if self._frame_observer is not None:
            previous_underlying_guard = bool(
                getattr(self._session, "_in_event_callback", False)
            )
            self._in_frame_observer = True
            try:
                self._session._in_event_callback = True
                try:
                    self._frame_observer(frame, dict(meta))
                except Exception:
                    self._frame_observer_errors += 1
            finally:
                self._session._in_event_callback = previous_underlying_guard
                self._in_frame_observer = False
        self._attempted_frames_total += 1
        try:
            events = self._session.step(frame)
        except Exception as exc:
            kind = str(info.get("kind", "unknown"))
            self._failed_step_attempts_total += 1
            if kind in self._failed_step_by_kind:
                self._failed_step_by_kind[kind] += 1
            self._failed_step_mapped_samples_total += int(
                info.get("mapped_samples", 0) or 0
            )
            self._failed_step_underrun_samples_total += int(
                info.get("under_run_samples", 0) or 0
            )
            self._failed_step_tail_pad_samples_total += int(
                info.get("tail_pad_samples", 0) or 0
            )
            failed_meta = dict(meta)
            failed_meta["v10_step_succeeded"] = False
            failed_meta["error_code"] = getattr(exc, "code", None)
            failed_meta["error_type"] = type(exc).__name__
            self._last_failed_frame = failed_meta
            self._record_session_failure(exc)
            if self._failure_code is None:
                self._failure_code = getattr(exc, "code", None)
            if self._adaptive is not None:
                self._adaptive.mark_failed(
                    self._failure_code or getattr(exc, "code", None)
                )
            raise
        commit_type = commit["type"]
        if commit_type == "resampled":
            retire_count = int(commit["retire_count"])
            for _ in range(retire_count):
                self._samples.popleft()
            self._source_base_index += retire_count
            self._retired_samples_total += retire_count
            self._next_pos_scaled = int(commit["next_pos_scaled"])
            self._generation_mapped_output_samples += V10_INPUT_TICK_FRAMES
            self._generation_advance_scaled_total += (
                V10_INPUT_TICK_FRAMES * int(commit["step_scaled_used"])
            )
            self._mapped_output_samples_total += V10_INPUT_TICK_FRAMES
            self._interpolated_output_samples_total += int(
                commit["interpolated_samples"]
            )
            self._exact_source_output_samples_total += int(
                commit["exact_source_samples"]
            )
        elif commit_type == "underrun":
            self._underrun_frames_total += 1
            self._underrun_samples_total += V10_INPUT_TICK_FRAMES
        elif commit_type == "tail":
            if commit.get("retire_all"):
                remaining = len(self._samples)
                if remaining:
                    self._samples.clear()
                    self._source_base_index += remaining
                    self._retired_samples_total += remaining
            else:
                retire_count = int(commit["retire_count"])
                for _ in range(retire_count):
                    self._samples.popleft()
                self._source_base_index += retire_count
                self._retired_samples_total += retire_count
            self._next_pos_scaled = int(commit["next_pos_scaled"])
            mapped = int(info["mapped_samples"])
            self._generation_mapped_output_samples += mapped
            self._generation_advance_scaled_total += (
                mapped * int(commit["step_scaled_used"])
            )
            self._mapped_output_samples_total += mapped
            self._interpolated_output_samples_total += int(
                commit["interpolated_samples"]
            )
            self._exact_source_output_samples_total += int(
                commit["exact_source_samples"]
            )
            self._tail_flush_frames_total += 1
            self._tail_flush_output_ms_total += V10_TICK_MS
            pad_samples = int(info.get("tail_pad_samples", 0) or 0)
            if pad_samples:
                self._tail_pad_frames_total += 1
                self._tail_pad_samples_total += pad_samples
            if commit.get("final"):
                self._tail_flush_finished = True
        self._frames_rendered_total += 1
        self._output_samples_total += V10_INPUT_TICK_FRAMES
        success_meta = dict(meta)
        success_meta["v10_step_succeeded"] = True
        success_meta["v10_clock_ms_after"] = self._session.now_ms
        success_meta["queue_samples_after"] = len(self._samples)
        self._last_frame = success_meta
        return events

    def advance_output(self, ms: int) -> List[VoiceSessionEvent]:
        """Drive the independent integer-millisecond output clock.

        Fractional sub-10 ms clock remainders are accumulated as integers with
        no cumulative rounding error. Before the startup fill threshold is
        met, completed 10 ms ticks are accounted as startup wait (not
        rendered), preserving sub-10 ms remainder. Once started, every 10 ms
        tick either resamples actual buffered PCM or, if insufficient input
        exists, passes an accounted zero underrun frame (never counted as
        clock correction). Returns V10 engineering events.
        """

        self._ensure_mutable()
        self._require_voice("advance_output_rejected")
        if not _strict_int(ms) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        if ms > V11_MAX_OUTPUT_CALL_MS:
            self._session._emit_error(
                "clock_advance_limit", reason="output_clock_limit"
            )
            raise VoiceSessionError("clock_advance_limit")
        if self._input_finished:
            self._session._emit_error(
                "input_finished", reason="advance_output_rejected"
            )
            raise VoiceSessionError("input_finished")
        if ms == 0:
            return []
        self._requested_output_ms_total += ms
        total = self._clock_remainder_ms + ms
        ticks = total // V10_TICK_MS
        new_remainder = total % V10_TICK_MS
        if not self._started:
            if len(self._samples) < self._startup_fill_samples:
                self._clock_remainder_ms = new_remainder
                self._startup_wait_calls += 1
                self._startup_wait_ticks_total += ticks
                self._startup_wait_ms_total += ticks * V10_TICK_MS
                return []
            self._started = True
        self._clock_remainder_ms = new_remainder
        events: List[VoiceSessionEvent] = []
        for tick_index in range(ticks):
            self._advance_attempted_ticks_total += 1
            pre_buffer_samples = len(self._samples)
            frame, info, commit = self._prepare_output_frame()
            try:
                events.extend(
                    self._step_application_frame(frame, info, commit)
                )
            except Exception:
                self._failed_step_ticks_total += 1
                self._failed_step_ms_total += V10_TICK_MS
                remaining = ticks - tick_index - 1
                if remaining > 0:
                    self._unexecuted_step_ticks_total += remaining
                    self._unexecuted_step_ms_total += (
                        remaining * V10_TICK_MS
                    )
                raise
            self._output_clock_ticks_total += 1
            self._rendered_output_ms_total += V10_TICK_MS
            if self._adaptive is not None:
                self._adaptive.on_output_tick(
                    output_samples=(
                        self._output_clock_ticks_total
                        * V10_INPUT_TICK_FRAMES
                    ),
                    accepted_samples_total=self._accepted_samples_total,
                    pre_buffer_samples=pre_buffer_samples,
                    underrun=info.get("kind") == "underrun",
                )
                self._step_scaled = (
                    V11_SAMPLE_POSITION_SCALE
                    + self._adaptive.effective_ppm
                )
        return events

    # ------------------------------------------------------------------ finish / drain
    def finish_input(self) -> List[VoiceSessionEvent]:
        """Close input, flush whole tail samples through V10, then finish V10 input.

        Any pending odd byte is dropped and counted. Unrendered sub-10 ms
        output-clock remainder is counted as discarded. Remaining whole input
        samples are resampled/flushed through exact V10 steps (final partial
        frame zero-padded and separately counted as tail padding). Afterwards
        V10 ``drain(ms)`` is available for output-only playback/ASR timers;
        input ``advance_output`` and ``push_input`` stay closed.
        """

        self._ensure_mutable()
        self._require_voice("finish_input_rejected")
        if self._input_finished:
            return []
        events: List[VoiceSessionEvent] = []
        if self._pending_byte:
            self._dropped_incomplete_bytes_total += len(self._pending_byte)
            self._pending_byte = b""
        if self._clock_remainder_ms:
            self._discarded_output_remainder_ms_total += (
                self._clock_remainder_ms
            )
            self._clock_remainder_ms = 0
        self._input_finished = True
        if self._adaptive is not None:
            self._adaptive.mark_finished()
        if self._samples:
            self._tail_flush_started = True
            if not self._started:
                self._started = True
                self._startup_bypassed_at_finish = True
            while self._samples:
                prepared = self._prepare_tail_frame()
                if prepared is None:
                    remaining = len(self._samples)
                    self._samples.clear()
                    self._source_base_index += remaining
                    self._retired_samples_total += remaining
                    self._tail_skipped_samples_total += remaining
                    self._tail_flush_finished = True
                    break
                frame, info, commit = prepared
                events.extend(
                    self._step_application_frame(
                        frame, info, commit, tail=True
                    )
                )
        else:
            self._tail_flush_finished = True
        try:
            events.extend(self._session.finish_input())
        except Exception as exc:
            self._record_session_failure(exc)
            if self._failure_code is None:
                self._failure_code = getattr(exc, "code", None)
            if self._adaptive is not None:
                self._adaptive.mark_failed(
                    self._failure_code or getattr(exc, "code", None)
                )
            raise
        return events

    def drain(self, ms: int) -> List[VoiceSessionEvent]:
        """Output-only V10 drain after ``finish_input()`` (delegates to V10)."""

        self._ensure_mutable()
        try:
            events = self._session.drain(ms)
        except Exception as exc:
            self._record_session_failure(exc)
            if self._adaptive is not None:
                self._adaptive.mark_failed(
                    self._failure_code or getattr(exc, "code", None)
                )
            raise
        self._drain_ms_total += ms
        self._drain_calls += 1
        return events

    # ------------------------------------------------------------------ reset / lifecycle
    def cancel_input(self, reason: str = "cancelled") -> int:
        """Delegate V10 cancel_input (returns cancelled count) and clear flow."""

        self._ensure_mutable()
        count = self._session.cancel_input(reason)
        self._reset_input_flow()
        return count

    def begin_input_turn(self, turn_id: str) -> List[VoiceSessionEvent]:
        """Switch input turn and discard/isolate previous generation bytes."""

        self._ensure_mutable()
        events = self._session.begin_input_turn(turn_id)
        self._reset_input_flow()
        return events

    def set_voice_enabled(self, enabled: bool) -> None:
        """Explicitly manage real voice stop/start and clear stale V11 input."""

        self._ensure_mutable()
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if enabled == self._session.voice_enabled:
            return
        if not enabled:
            self._session.set_voice_enabled(False)
            self._reset_input_flow()
        else:
            self._session.set_voice_enabled(True)

    def revoke(self, reason: str = "revoked") -> None:
        if self._session.closed or getattr(
            self._session, "_closing", False
        ):
            raise VoiceSessionError("closed")
        if self._in_frame_observer or getattr(
            self._session, "_in_event_callback", False
        ):
            if self._in_frame_observer:
                self._frame_observer_reentrant_rejections += 1
            raise VoiceSessionError("callback_reentrant")
        if self._session.revoked:
            self._drop_buffer()
            return
        self._session.revoke(reason)
        self._drop_buffer()
        if self._adaptive is not None:
            self._adaptive.mark_closed("revoked")

    def close(self) -> None:
        if self._in_frame_observer or getattr(
            self._session, "_in_event_callback", False
        ):
            if self._in_frame_observer:
                self._frame_observer_reentrant_rejections += 1
            raise VoiceSessionError("callback_reentrant")
        if self._session.closed:
            self._drop_buffer()
            if self._adaptive is not None:
                self._adaptive.mark_closed("closed")
            return
        self._session.close()
        self._drop_buffer()
        if self._adaptive is not None:
            self._adaptive.mark_closed("closed")

    # ------------------------------------------------------------------ mode exclusion
    def step(self, *args: object, **kwargs: object) -> List[VoiceSessionEvent]:
        self._reject_direct("step")
        return []

    def advance(self, *args: object, **kwargs: object) -> List[VoiceSessionEvent]:
        self._reject_direct("advance")
        return []

    def poll(self, *args: object, **kwargs: object) -> List[VoiceSessionEvent]:
        self._reject_direct("poll")
        return []

    def feed_input_pcm(
        self, *args: object, **kwargs: object
    ) -> List[VoiceSessionEvent]:
        self._reject_direct("feed_input_pcm")
        return []

    def push_reference_pcm(self, *args: object, **kwargs: object) -> int:
        self._reject_direct("push_reference_pcm")
        return 0

    # ------------------------------------------------------------------ diagnostics / delegation
    def __getattr__(self, name: str) -> object:
        if name.startswith("_") or name in _BLOCKED_DIRECT:
            raise AttributeError(name)
        if name in _OBSERVER_BLOCKED_DELEGATES and (
            self._in_frame_observer
            or getattr(self._session, "_in_event_callback", False)
        ):
            if self._in_frame_observer:
                self._frame_observer_reentrant_rejections += 1
            raise VoiceSessionError("callback_reentrant")
        return getattr(self._session, name)

    @property
    def closed(self) -> bool:
        return bool(self._session.closed)

    @property
    def input_finished(self) -> bool:
        return self._input_finished

    @property
    def started(self) -> bool:
        return self._started

    @property
    def input_stream_generation(self) -> int:
        return self._input_stream_generation

    @property
    def buffered_samples(self) -> int:
        return len(self._samples)

    @property
    def pending_odd_bytes(self) -> int:
        return len(self._pending_byte)

    def duplex_diagnostics(self) -> Dict[str, object]:
        return self._session.duplex_diagnostics()

    def set_rendered_pcm_observer(
        self,
        observer: Optional[Callable[[Dict[str, object]], None]],
    ) -> None:
        self._session.set_rendered_pcm_observer(observer)

    def applied_clock_snapshot(self) -> Dict[str, int]:
        """Cumulative actually applied source advancement (successful frames).

        Values are committed only after a V10/self step succeeds (normal
        resampled frames and committed tail frames); failed/unexecuted or
        underrun frames add nothing. ``correction_scaled_total`` is
        ``advance_scaled_total - mapped_output_samples_total * 1_000_000``
        (not the controller's planned next-frame ppm snapshot).
        """

        return {
            "input_stream_generation": self._input_stream_generation,
            "source_position_scaled": self._next_pos_scaled,
            "advance_scaled_total": self._generation_advance_scaled_total,
            "mapped_output_samples_total": (
                self._generation_mapped_output_samples
            ),
            "correction_scaled_total": (
                self._generation_advance_scaled_total
                - self._generation_mapped_output_samples
                * V11_SAMPLE_POSITION_SCALE
            ),
        }

    def adaptive_diagnostics(self) -> Dict[str, object]:
        if self._adaptive is not None:
            return self._adaptive.diagnostics()
        return {
            "schema": ADAPTIVE_CLOCK_DIAGNOSTICS_SCHEMA,
            "enabled": False,
            "mode": "fixed_ppm",
            "state": "fixed_ppm",
            "frozen": False,
            "failure_code": None,
            "locked": False,
            "lock_reason": "fixed_ppm",
            "initial_ppm": self._input_clock_ppm,
            "estimate_ppm": float(self._input_clock_ppm),
            "raw_estimate_ppm": float(self._input_clock_ppm),
            "effective_ppm": self._input_clock_ppm,
            "trim_ppm": 0.0,
            "target_samples": None,
            "observed_buffer_samples": None,
            "buffer_error_samples": None,
            "out_of_range": False,
            "stalled": False,
            "lock_events": 0,
            "reacquire_events": 0,
            "rejection_events": 0,
            "stall_events": 0,
            "stall_recoveries": 0,
            "underrun_events": 0,
            "out_of_range_events": 0,
            "estimate_updates": 0,
            "buffer_control_updates": 0,
            "effective_updates": 0,
            "estimate_slew_clipped_updates": 0,
            "effective_slew_clipped_ticks": 0,
            "trim_clamped_updates": 0,
            "effective_bound_clamped_ticks": 0,
            "history_points": 0,
            "history_capacity": 0,
            "generation": 1,
            "reset_events": 0,
        }

    def adaptive_progress_snapshot(self) -> Dict[str, object]:
        if self._adaptive is not None:
            return self._adaptive.progress_snapshot()
        return {
            "state": "fixed_ppm",
            "locked": False,
            "lock_reason": "fixed_ppm",
            "estimate_ppm": float(self._input_clock_ppm),
            "raw_estimate_ppm": float(self._input_clock_ppm),
            "effective_ppm": self._input_clock_ppm,
            "trim_ppm": 0.0,
            "target_samples": None,
            "observed_buffer_samples": None,
            "buffer_error_samples": None,
            "out_of_range": False,
            "stalled": False,
            "lock_events": 0,
            "reacquire_events": 0,
            "rejection_events": 0,
            "stall_events": 0,
            "stall_recoveries": 0,
            "underrun_events": 0,
            "out_of_range_events": 0,
            "estimate_updates": 0,
            "buffer_control_updates": 0,
            "effective_updates": 0,
            "estimate_slew_clipped_updates": 0,
            "effective_slew_clipped_ticks": 0,
            "trim_clamped_updates": 0,
            "effective_bound_clamped_ticks": 0,
            "history_points": 0,
            "generation": 1,
        }

    def buffer_diagnostics(self) -> Dict[str, object]:
        """Return bounded V11 buffering/clock accounting (no raw audio)."""

        buffered = len(self._samples)
        sample_conservation = (
            self._accepted_samples_total
            == self._retired_samples_total
            + buffered
            + self._dropped_queued_samples_total
        )
        byte_conservation = (
            self._accepted_bytes_total
            == self._accepted_samples_total * 2
            + len(self._pending_byte)
            + self._dropped_incomplete_bytes_total
        )
        output_partition = (
            self._output_samples_total
            == self._mapped_output_samples_total
            + self._underrun_samples_total
            + self._tail_pad_samples_total
        )
        clock_accounting = (
            self._requested_output_ms_total
            == self._rendered_output_ms_total
            + self._startup_wait_ms_total
            + self._clock_remainder_ms
            + self._discarded_output_remainder_ms_total
            + self._failed_step_ms_total
            + self._unexecuted_step_ms_total
        )
        position_identity = (
            self._next_pos_scaled
            == self._generation_advance_scaled_total
        )
        correction_scaled = (
            self._next_pos_scaled
            - self._generation_mapped_output_samples
            * V11_SAMPLE_POSITION_SCALE
        )
        return {
            "schema": V11_BUFFER_DIAGNOSTICS_SCHEMA,
            "mode": (
                "adaptive_clock_elastic_linear_resample"
                if self._adaptive is not None
                else "explicit_clock_elastic_linear_resample"
            ),
            "adaptive_clock_enabled": self._adaptive is not None,
            "input_clock_ppm": self._input_clock_ppm,
            "sample_position_scale": V11_SAMPLE_POSITION_SCALE,
            "resample_step_scaled": self._step_scaled,
            "max_queue_samples": self._max_queue_samples,
            "startup_fill_samples": self._startup_fill_samples,
            "started": self._started,
            "startup_bypassed_at_finish": self._startup_bypassed_at_finish,
            "input_finished": self._input_finished,
            "input_stream_generation": self._input_stream_generation,
            "generation_resets": self._generation_resets,
            "output_clock": {
                "requested_ms_total": self._requested_output_ms_total,
                "rendered_ms_total": self._rendered_output_ms_total,
                "startup_wait_calls": self._startup_wait_calls,
                "startup_wait_ticks_total": self._startup_wait_ticks_total,
                "startup_wait_ms_total": self._startup_wait_ms_total,
                "remainder_ms": self._clock_remainder_ms,
                "discarded_remainder_ms_total": (
                    self._discarded_output_remainder_ms_total
                ),
                "attempted_ticks_total": (
                    self._advance_attempted_ticks_total
                ),
                "advance_ticks_total": self._output_clock_ticks_total,
                "failed_ticks_total": self._failed_step_ticks_total,
                "failed_ms_total": self._failed_step_ms_total,
                "unexecuted_ticks_total": (
                    self._unexecuted_step_ticks_total
                ),
                "unexecuted_ms_total": self._unexecuted_step_ms_total,
                "drain_calls": self._drain_calls,
                "drain_ms_total": self._drain_ms_total,
            },
            "frames": {
                "attempted_total": self._attempted_frames_total,
                "rendered_total": self._frames_rendered_total,
                "output_samples_total": self._output_samples_total,
                "mapped_output_samples_total": (
                    self._mapped_output_samples_total
                ),
                "mapped_output_samples_generation": (
                    self._generation_mapped_output_samples
                ),
                "interpolated_output_samples_total": (
                    self._interpolated_output_samples_total
                ),
                "exact_source_output_samples_total": (
                    self._exact_source_output_samples_total
                ),
                "underrun_frames_total": self._underrun_frames_total,
                "underrun_samples_total": self._underrun_samples_total,
                "tail_flush_frames_total": self._tail_flush_frames_total,
                "tail_flush_output_ms_total": (
                    self._tail_flush_output_ms_total
                ),
                "tail_pad_frames_total": self._tail_pad_frames_total,
                "tail_pad_samples_total": self._tail_pad_samples_total,
                "tail_flush_started": self._tail_flush_started,
                "tail_flush_finished": self._tail_flush_finished,
                "tail_skipped_samples_total": (
                    self._tail_skipped_samples_total
                ),
            },
            "failed_steps": {
                "attempts_total": self._failed_step_attempts_total,
                "by_kind": dict(self._failed_step_by_kind),
                "prepared_mapped_samples_total": (
                    self._failed_step_mapped_samples_total
                ),
                "prepared_underrun_samples_total": (
                    self._failed_step_underrun_samples_total
                ),
                "prepared_tail_pad_samples_total": (
                    self._failed_step_tail_pad_samples_total
                ),
                "last_failed_frame": (
                    dict(self._last_failed_frame)
                    if self._last_failed_frame is not None
                    else None
                ),
            },
            "resampler": {
                "source_position_scaled": self._next_pos_scaled,
                "source_position_samples_floor": (
                    self._next_pos_scaled // V11_SAMPLE_POSITION_SCALE
                ),
                "position_advance_scaled_total": (
                    self._generation_advance_scaled_total
                ),
                "effective_clock_ppm": (
                    self._step_scaled - V11_SAMPLE_POSITION_SCALE
                ),
                "correction_scaled": correction_scaled,
                "correction_direction": (
                    "faster_input_consume_more"
                    if correction_scaled > 0
                    else (
                        "slower_input_consume_less"
                        if correction_scaled < 0
                        else "none"
                    )
                ),
                "position_identity_ok": bool(position_identity),
                "static_position_identity_ok": bool(
                    self._next_pos_scaled
                    == self._generation_mapped_output_samples
                    * self._step_scaled
                ),
            },
            "adaptive": self.adaptive_diagnostics(),
            "input_accounting": {
                "accepted_bytes_total": self._accepted_bytes_total,
                "accepted_samples_total": self._accepted_samples_total,
                "pending_odd_bytes": len(self._pending_byte),
                "buffered_samples": buffered,
                "buffered_bytes": buffered * 2 + len(self._pending_byte),
                "queue_peak_samples": self._queue_peak_samples,
                "queue_peak_buffered_bytes": (
                    self._queue_peak_buffered_bytes
                ),
                "retired_samples_total": self._retired_samples_total,
                "dropped_queued_samples_total": (
                    self._dropped_queued_samples_total
                ),
                "dropped_queued_bytes_total": (
                    self._dropped_queued_bytes_total
                ),
                "dropped_incomplete_bytes_total": (
                    self._dropped_incomplete_bytes_total
                ),
                "overflow_rejections": self._overflow_rejections,
                "sample_conservation_ok": bool(sample_conservation),
                "byte_conservation_ok": bool(byte_conservation),
                "output_sample_partition_ok": bool(output_partition),
                "clock_accounting_ok": bool(clock_accounting),
            },
            "failure": {
                "session_closed": bool(self._session.closed),
                "session_duplex_failed": bool(
                    getattr(self._session, "duplex_failed", False)
                ),
                "failure_code": self._failure_code
                or (
                    self._session.duplex_diagnostics().get("failure_code")
                    if self._session.closed
                    and getattr(self._session, "duplex_failed", False)
                    else None
                ),
                "frame_observer_errors": self._frame_observer_errors,
                "frame_observer_reentrant_rejections": (
                    self._frame_observer_reentrant_rejections
                ),
                "failure_cleanup_dropped_samples_total": (
                    self._failure_cleanup_dropped_samples_total
                ),
                "failure_cleanup_dropped_bytes_total": (
                    self._failure_cleanup_dropped_bytes_total
                ),
            },
            "last_frame": (
                dict(self._last_frame) if self._last_frame is not None else None
            ),
        }

    def diagnostics(self) -> Dict[str, object]:
        result = self._session.diagnostics()
        result["buffer"] = self.buffer_diagnostics()
        return result


__all__ = [
    "V11_BUFFER_DIAGNOSTICS_SCHEMA",
    "V11_SAMPLE_POSITION_SCALE",
    "V11_MAX_INPUT_CLOCK_PPM",
    "V11_MAX_OUTPUT_CALL_MS",
    "BufferedVoiceSession",
]
