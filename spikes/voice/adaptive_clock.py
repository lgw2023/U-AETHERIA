"""V12 explicit opt-in adaptive sampling-clock estimator and buffer controller.

The controller uses only causal observables supplied by V11:
accepted input sample totals, rendered output-clock sample totals, and the
pre-output-frame buffered sample level. It never receives the true producer
clock offset or future/fixture data.

Estimator: sliding least-squares slope of accepted samples versus rendered
output-clock samples over up to ``window_ticks`` new accepted-sample
observations (default 400; this is about 4 s only when new samples arrive on
every 10 ms output tick and longer when arrivals are sparse -- output ticks
with unchanged accepted totals are not appended), with slew-limited estimate
updates, explicit bounds, and lock conditions. Buffer controller: low-pass
buffered-level error around an explicit target with deadband, bounded
proportional trim, and per-tick slew-limited effective consumption ppm.
The estimator estimate and the buffer trim/effective ppm are reported
separately.
"""

from __future__ import annotations

from collections import deque
import math
from typing import Deque, Dict, Optional


ADAPTIVE_CLOCK_DIAGNOSTICS_SCHEMA = "v12.adaptive-clock.diagnostics.v1"
ADAPTIVE_ABS_MAX_PPM = 10_000
ADAPTIVE_MAX_WINDOW_TICKS = 4096


def _strict_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


class AdaptiveClockController:
    """Bounded causal clock estimator + dynamic buffer controller."""

    def __init__(
        self,
        *,
        initial_ppm: int,
        target_samples: int,
        window_ticks: int = 400,
        estimate_interval_ticks: int = 5,
        min_ppm: int = -ADAPTIVE_ABS_MAX_PPM,
        max_ppm: int = ADAPTIVE_ABS_MAX_PPM,
        deadband_samples: int = 4,
        kp_ppm_per_sample: float = 200.0,
        max_trim_ppm: int = 2000,
        max_effective_step_ppm: int = 50,
        max_estimate_step_ppm: float = 200.0,
        filter_alpha: float = 0.25,
        stall_ticks: int = 10,
    ) -> None:
        if not _strict_int(min_ppm) or not _strict_int(max_ppm):
            raise ValueError("adaptive ppm bounds must be strict integers")
        if (
            min_ppm < -ADAPTIVE_ABS_MAX_PPM
            or max_ppm > ADAPTIVE_ABS_MAX_PPM
            or min_ppm > max_ppm
        ):
            raise ValueError(
                "adaptive ppm bounds must satisfy -10000 <= min <= max <= 10000"
            )
        if not _strict_int(initial_ppm) or not (min_ppm <= initial_ppm <= max_ppm):
            raise ValueError(
                "input_clock_ppm initial value must be within adaptive bounds"
            )
        if not _strict_int(target_samples) or target_samples <= 0:
            raise ValueError("adaptive target samples must be a positive integer")
        if (
            not _strict_int(window_ticks)
            or window_ticks < 2
            or window_ticks > ADAPTIVE_MAX_WINDOW_TICKS
        ):
            raise ValueError(
                "adaptive window ticks must be in [2, %d]"
                % ADAPTIVE_MAX_WINDOW_TICKS
            )
        if (
            not _strict_int(estimate_interval_ticks)
            or estimate_interval_ticks < 1
            or estimate_interval_ticks > window_ticks
        ):
            raise ValueError(
                "adaptive estimate interval ticks must be in [1, window_ticks]"
            )
        if not _strict_int(deadband_samples) or deadband_samples < 0:
            raise ValueError("adaptive deadband samples must be a non-negative integer")
        if not _finite_number(kp_ppm_per_sample) or float(kp_ppm_per_sample) < 0.0:
            raise ValueError("adaptive kp must be a finite non-negative number")
        if not _strict_int(max_trim_ppm) or max_trim_ppm < 0:
            raise ValueError("adaptive max trim ppm must be a non-negative integer")
        if not _strict_int(max_effective_step_ppm) or max_effective_step_ppm <= 0:
            raise ValueError(
                "adaptive max effective step ppm must be a positive integer"
            )
        if not _finite_number(max_estimate_step_ppm) or float(max_estimate_step_ppm) <= 0.0:
            raise ValueError(
                "adaptive max estimate step ppm must be a positive finite number"
            )
        if (
            not _finite_number(filter_alpha)
            or not (0.0 < float(filter_alpha) <= 1.0)
        ):
            raise ValueError("adaptive filter alpha must be in (0, 1]")
        if not _strict_int(stall_ticks) or stall_ticks < 1:
            raise ValueError("adaptive stall ticks must be a positive integer")

        self.initial_ppm = initial_ppm
        self.target_samples = target_samples
        self.window_ticks = window_ticks
        self.estimate_interval_ticks = estimate_interval_ticks
        self.min_ppm = min_ppm
        self.max_ppm = max_ppm
        self.deadband_samples = deadband_samples
        self.kp_ppm_per_sample = float(kp_ppm_per_sample)
        self.max_trim_ppm = max_trim_ppm
        self.max_effective_step_ppm = max_effective_step_ppm
        self.max_estimate_step_ppm = float(max_estimate_step_ppm)
        self.filter_alpha = float(filter_alpha)
        self.stall_ticks = stall_ticks

        self.history: Deque[tuple[int, int]] = deque(maxlen=window_ticks)
        self.generation = 1
        self.reset_events = 0
        self.last_reset_reason: Optional[str] = None
        self._init_generation_state()

    def _init_generation_state(self) -> None:
        self.history.clear()
        self.estimate_ppm = float(self.initial_ppm)
        self.raw_estimate_ppm = float(self.initial_ppm)
        self.effective_ppm = int(self.initial_ppm)
        self.trim_ppm = 0.0
        self.trim_target_ppm = 0.0
        self.desired_effective_ppm = float(self.initial_ppm)
        self.filtered_error = 0.0
        self.locked = False
        self.lock_reason = "warming_up"
        self.stalled = False
        self.stall_count = 0
        self.last_accepted: Optional[int] = None
        self.out_of_range = False
        self.frozen = False
        self.state = "active"
        self.failure_code: Optional[str] = None
        self.last_pre_buffer_samples: Optional[int] = None
        self.last_buffer_error_samples: Optional[int] = None
        self.observed_buffer_min: Optional[int] = None
        self.observed_buffer_max: Optional[int] = None
        self._ticks_since_reset = 0
        self._last_estimate_tick = 0
        self.lock_events = 0
        self.reacquire_events = 0
        self.rejection_events = 0
        self.stall_events = 0
        self.stall_recoveries = 0
        self.underrun_events = 0
        self.out_of_range_events = 0
        self.estimate_updates = 0
        self.buffer_control_updates = 0
        self.effective_updates = 0
        self.estimate_slew_clipped_updates = 0
        self.effective_slew_clipped_ticks = 0
        self.trim_clamped_updates = 0
        self.effective_bound_clamped_ticks = 0

    def reset(self, reason: str = "flow_reset") -> None:
        """Clear causal history and reset estimate/effective/trim for new stream."""

        self.generation += 1
        self.reset_events += 1
        self._init_generation_state()
        self.lock_reason = "warming_up"
        self.last_reset_reason = reason

    def mark_finished(self) -> None:
        if self.frozen:
            return
        self.frozen = True
        self.state = "finished"
        self.locked = False
        self.lock_reason = "finished"
        self.history.clear()

    def mark_failed(self, code: Optional[str]) -> None:
        self.frozen = True
        self.state = "failed"
        self.failure_code = code
        self.locked = False
        self.lock_reason = "failed"
        self.history.clear()

    def mark_closed(self, reason: str = "closed") -> None:
        if self.state == "failed":
            self.frozen = True
            self.history.clear()
            return
        self.frozen = True
        self.state = reason if reason in ("closed", "revoked") else "closed"
        self.locked = False
        self.lock_reason = self.state
        self.history.clear()

    def _disrupt(self, reason: str) -> None:
        if self.locked or self.history:
            self.reacquire_events += 1
        self.history.clear()
        self.locked = False
        self.lock_reason = reason
        self._last_estimate_tick = 0
        self.filtered_error = 0.0

    def on_rejection(self) -> None:
        """Called when V11 atomically rejects input due to queue bound."""

        if self.frozen:
            return
        self.rejection_events += 1
        if self.stalled:
            self.stalled = False
            self.stall_count = 0
        if (
            self.lock_reason != "input_rejection"
            or self.locked
            or self.history
        ):
            self._disrupt("input_rejection")
        self.state = "active"

    def _update_estimate(self) -> None:
        points = list(self.history)
        count = len(points)
        if count < self.window_ticks:
            return
        sum_x = 0
        sum_y = 0
        sum_xx = 0
        sum_xy = 0
        for output_samples, accepted_samples in points:
            x = output_samples // 160
            sum_x += x
            sum_y += accepted_samples
            sum_xx += x * x
            sum_xy += x * accepted_samples
        denominator = count * sum_xx - sum_x * sum_x
        if denominator <= 0:
            return
        numerator = count * sum_xy - sum_x * sum_y
        slope = numerator / denominator
        raw_ppm = (slope / 160.0 - 1.0) * 1_000_000.0
        if not math.isfinite(raw_ppm):
            return
        self.raw_estimate_ppm = raw_ppm
        self.estimate_updates += 1
        self._last_estimate_tick = self._ticks_since_reset
        in_range = self.min_ppm <= raw_ppm <= self.max_ppm
        if not in_range:
            if not self.out_of_range:
                self.out_of_range = True
                self.out_of_range_events += 1
                if self.locked or self.history:
                    self.reacquire_events += 1
            self.locked = False
            self.lock_reason = "out_of_range"
            self.state = "out_of_range"
            target = float(
                max(self.min_ppm, min(self.max_ppm, raw_ppm))
            )
        else:
            self.out_of_range = False
            self.lock_reason = "estimate_slewing"
            self.state = "active"
            target = raw_ppm
        difference = target - self.estimate_ppm
        slewing = abs(difference) > self.max_estimate_step_ppm
        if slewing:
            step = self.max_estimate_step_ppm
            self.estimate_slew_clipped_updates += 1
            self.estimate_ppm += step if difference > 0 else -step
        else:
            self.estimate_ppm = target
        self.estimate_ppm = max(
            float(self.min_ppm), min(float(self.max_ppm), self.estimate_ppm)
        )
        if in_range and not slewing:
            self.lock_reason = "locked"
            self.state = "active"
            if not self.locked:
                self.locked = True
                self.lock_events += 1
        else:
            self.locked = False
            if in_range:
                self.lock_reason = "estimate_slewing"

    def _update_buffer_control(self, pre_buffer_samples: int) -> None:
        error = float(pre_buffer_samples - self.target_samples)
        self.last_buffer_error_samples = pre_buffer_samples - self.target_samples
        self.filtered_error += (
            error - self.filtered_error
        ) * self.filter_alpha
        filtered = self.filtered_error
        if abs(filtered) <= self.deadband_samples:
            trim_target = 0.0
        else:
            adjusted = (
                filtered - self.deadband_samples
                if filtered > 0
                else filtered + self.deadband_samples
            )
            trim_target = self.kp_ppm_per_sample * adjusted
            if abs(trim_target) > self.max_trim_ppm:
                trim_target = math.copysign(
                    float(self.max_trim_ppm), trim_target
                )
                self.trim_clamped_updates += 1
        self.trim_target_ppm = float(trim_target)
        desired = self.estimate_ppm + trim_target
        if desired < self.min_ppm:
            desired = float(self.min_ppm)
            self.effective_bound_clamped_ticks += 1
        elif desired > self.max_ppm:
            desired = float(self.max_ppm)
            self.effective_bound_clamped_ticks += 1
        self.desired_effective_ppm = desired
        current = float(self.effective_ppm)
        if desired > current + self.max_effective_step_ppm:
            new_value = current + self.max_effective_step_ppm
            self.effective_slew_clipped_ticks += 1
        elif desired < current - self.max_effective_step_ppm:
            new_value = current - self.max_effective_step_ppm
            self.effective_slew_clipped_ticks += 1
        else:
            new_value = desired
        rounded = int(round(new_value))
        rounded = max(self.min_ppm, min(self.max_ppm, rounded))
        if rounded != self.effective_ppm:
            self.effective_updates += 1
        self.effective_ppm = rounded
        self.trim_ppm = float(self.effective_ppm) - self.estimate_ppm
        self.buffer_control_updates += 1

    def on_output_tick(
        self,
        *,
        output_samples: int,
        accepted_samples_total: int,
        pre_buffer_samples: int,
        underrun: bool = False,
    ) -> None:
        """Process one successful output-clock tick with causal observations."""

        if self.frozen:
            return
        if (
            not _strict_int(output_samples)
            or output_samples < 0
            or not _strict_int(accepted_samples_total)
            or accepted_samples_total < 0
            or not _strict_int(pre_buffer_samples)
            or pre_buffer_samples < 0
        ):
            raise ValueError(
                "adaptive observations must be non-negative strict integers"
            )
        self.last_pre_buffer_samples = pre_buffer_samples
        if (
            self.observed_buffer_min is None
            or pre_buffer_samples < self.observed_buffer_min
        ):
            self.observed_buffer_min = pre_buffer_samples
        if (
            self.observed_buffer_max is None
            or pre_buffer_samples > self.observed_buffer_max
        ):
            self.observed_buffer_max = pre_buffer_samples

        if self.last_accepted is None:
            self.last_accepted = accepted_samples_total
            accepted_changed = True
        elif accepted_samples_total == self.last_accepted:
            self.stall_count += 1
            accepted_changed = False
        else:
            accepted_changed = True
            if self.stalled:
                self.stalled = False
                self.stall_recoveries += 1
                self.history.clear()
                self.locked = False
                self.lock_reason = "reacquiring"
                self._last_estimate_tick = 0
                self.filtered_error = 0.0
                self.state = "active"
            self.stall_count = 0
        self.last_accepted = accepted_samples_total
        if self.stall_count >= self.stall_ticks and not self.stalled:
            self.stalled = True
            self.stall_events += 1
            if self.locked or self.history:
                self.reacquire_events += 1
            self.history.clear()
            self.locked = False
            self.lock_reason = "stream_stall"
            self._last_estimate_tick = 0
            self.filtered_error = 0.0
            self.state = "stalled"
        if self.stalled:
            self.last_buffer_error_samples = (
                pre_buffer_samples - self.target_samples
            )
            self.state = "stalled"
            return

        self._ticks_since_reset += 1
        if underrun:
            self.underrun_events += 1
            self._disrupt("underrun")
        else:
            if accepted_changed:
                self.history.append(
                    (output_samples, accepted_samples_total)
                )
            if len(self.history) >= self.window_ticks and (
                self._last_estimate_tick == 0
                or self._ticks_since_reset - self._last_estimate_tick
                >= self.estimate_interval_ticks
            ):
                self._update_estimate()
        self._update_buffer_control(pre_buffer_samples)

    def progress_snapshot(self) -> Dict[str, object]:
        """Small causal snapshot for wall-clock stage aggregation."""

        return {
            "state": self.state,
            "locked": self.locked,
            "lock_reason": self.lock_reason,
            "estimate_ppm": self.estimate_ppm,
            "raw_estimate_ppm": self.raw_estimate_ppm,
            "effective_ppm": self.effective_ppm,
            "trim_ppm": self.trim_ppm,
            "target_samples": self.target_samples,
            "observed_buffer_samples": self.last_pre_buffer_samples,
            "buffer_error_samples": self.last_buffer_error_samples,
            "out_of_range": self.out_of_range,
            "stalled": self.stalled,
            "lock_events": self.lock_events,
            "reacquire_events": self.reacquire_events,
            "rejection_events": self.rejection_events,
            "stall_events": self.stall_events,
            "stall_recoveries": self.stall_recoveries,
            "underrun_events": self.underrun_events,
            "out_of_range_events": self.out_of_range_events,
            "estimate_updates": self.estimate_updates,
            "buffer_control_updates": self.buffer_control_updates,
            "effective_updates": self.effective_updates,
            "estimate_slew_clipped_updates": (
                self.estimate_slew_clipped_updates
            ),
            "effective_slew_clipped_ticks": (
                self.effective_slew_clipped_ticks
            ),
            "trim_clamped_updates": self.trim_clamped_updates,
            "effective_bound_clamped_ticks": (
                self.effective_bound_clamped_ticks
            ),
            "history_points": len(self.history),
            "generation": self.generation,
        }

    def diagnostics(self) -> Dict[str, object]:
        return {
            "schema": ADAPTIVE_CLOCK_DIAGNOSTICS_SCHEMA,
            "enabled": True,
            "mode": "adaptive_clock",
            "state": self.state,
            "frozen": self.frozen,
            "failure_code": self.failure_code,
            "locked": self.locked,
            "lock_reason": self.lock_reason,
            "lock_conditions": (
                "full_window_and_in_range_and_estimate_settled_"
                "and_no_stall_rejection_underrun"
            ),
            "initial_ppm": self.initial_ppm,
            "estimate_ppm": self.estimate_ppm,
            "raw_estimate_ppm": self.raw_estimate_ppm,
            "effective_ppm": self.effective_ppm,
            "trim_ppm": self.trim_ppm,
            "trim_target_ppm": self.trim_target_ppm,
            "desired_effective_ppm": self.desired_effective_ppm,
            "target_samples": self.target_samples,
            "observed_buffer_samples": self.last_pre_buffer_samples,
            "buffer_error_samples": self.last_buffer_error_samples,
            "filtered_buffer_error_samples": self.filtered_error,
            "observed_buffer_min": self.observed_buffer_min,
            "observed_buffer_max": self.observed_buffer_max,
            "bounds_ppm": [self.min_ppm, self.max_ppm],
            "out_of_range": self.out_of_range,
            "out_of_range_events": self.out_of_range_events,
            "lock_events": self.lock_events,
            "reacquire_events": self.reacquire_events,
            "rejection_events": self.rejection_events,
            "stall_events": self.stall_events,
            "stall_recoveries": self.stall_recoveries,
            "stalled": self.stalled,
            "stall_ticks": self.stall_ticks,
            "underrun_events": self.underrun_events,
            "estimate_updates": self.estimate_updates,
            "buffer_control_updates": self.buffer_control_updates,
            "effective_updates": self.effective_updates,
            "estimate_slew_clipped_updates": (
                self.estimate_slew_clipped_updates
            ),
            "effective_slew_clipped_ticks": (
                self.effective_slew_clipped_ticks
            ),
            "trim_clamped_updates": self.trim_clamped_updates,
            "effective_bound_clamped_ticks": (
                self.effective_bound_clamped_ticks
            ),
            "history_points": len(self.history),
            "history_capacity": self.window_ticks,
            "window_ticks": self.window_ticks,
            "estimate_interval_ticks": self.estimate_interval_ticks,
            "limits": {
                "deadband_samples": self.deadband_samples,
                "kp_ppm_per_sample": self.kp_ppm_per_sample,
                "max_trim_ppm": self.max_trim_ppm,
                "max_effective_step_ppm_per_tick": (
                    self.max_effective_step_ppm
                ),
                "max_estimate_step_ppm_per_update": (
                    self.max_estimate_step_ppm
                ),
                "filter_alpha": self.filter_alpha,
                "window_ticks": self.window_ticks,
            },
            "generation": self.generation,
            "reset_events": self.reset_events,
            "last_reset_reason": self.last_reset_reason,
        }


__all__ = [
    "ADAPTIVE_CLOCK_DIAGNOSTICS_SCHEMA",
    "ADAPTIVE_ABS_MAX_PPM",
    "ADAPTIVE_MAX_WINDOW_TICKS",
    "AdaptiveClockController",
]
