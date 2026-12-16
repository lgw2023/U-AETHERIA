"""V08 causal streaming lip-sync refinement and neutral timeline/fixture adapters.

This module turns actual played PCM energy (consumed by PlaybackEngine) into a
normalized mouth-openness envelope. It is not phoneme/viseme recognition and
does not read text, queued/unplayed audio, or future samples. Defaults are
compatible: the processor is opt-in and disabled/zero unless explicitly
enabled with Voice enabled and lip capability granted.

Time origin: engine/sink playback clock in milliseconds (0 at engine/sink
creation). Neutral timeline points use absolute playback-clock ms; static
avatar fixtures use relative ms from the bound playback origin and are
resampled to 30/60 fps instead of exporting raw high-rate samples.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math
import struct
from typing import Deque, Dict, List, Optional, Sequence, Tuple

from voice_engine import LipSyncCue

V08_TIMELINE_SCHEMA = "v08.lip-timeline.v1"
V08_FIXTURE_SCHEMA = "v08.avatar-lip-fixture.v1"
V08_METRICS_SCHEMA = "v08.lip-metrics.v1"
V08_VERSION = 1

DEFAULT_SAMPLE_RATE = 24000
DEFAULT_NOISE_FLOOR = 0.012
DEFAULT_OPENNESS_GAIN = 2.4
DEFAULT_RMS_WINDOW_MS = 10.0
DEFAULT_ATTACK_TAU_MS = 6.0
DEFAULT_RELEASE_TAU_MS = 35.0
DEFAULT_SILENCE_CLOSE_MS = 200.0
DEFAULT_ZERO_EPS = 0.001
DEFAULT_TIMELINE_RESOLUTION_MS = 2.0
DEFAULT_MAX_TIMELINE_POINTS = 8192
DEFAULT_MAX_BREAKPOINTS = 256
MAX_TIMELINE_POINTS = 65536
MAX_BREAKPOINTS = 4096
MAX_CLOCK_MS = 1_000_000_000.0
MAX_FALLBACK_SPAN_MS = 5_000.0
MAX_FIXTURE_POINTS = 20000
_ALLOWED_FPS = (30, 60)


class LipTimelineError(RuntimeError):
    """Sanitized V08 lip processor/timeline error."""

    def __init__(self, code: str, message: Optional[str] = None) -> None:
        self.code = code
        super().__init__(message or f"V08 lip error: {code}")


def _strict_int(value: object, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise LipTimelineError(f"invalid_{name}")
    return value


def _positive_float(value: object, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise LipTimelineError(f"invalid_{name}")
    out = float(value)
    if not math.isfinite(out) or out <= 0.0:
        raise LipTimelineError(f"invalid_{name}")
    return out


def _nonneg_float(value: object, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise LipTimelineError(f"invalid_{name}")
    out = float(value)
    if not math.isfinite(out) or out < 0.0:
        raise LipTimelineError(f"invalid_{name}")
    return out


def _clock_ms(value: object, name: str) -> float:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise LipTimelineError(f"invalid_{name}")
    out = float(value)
    if not math.isfinite(out) or out < 0.0 or out > MAX_CLOCK_MS:
        raise LipTimelineError(f"invalid_{name}")
    return out


def _is_finite_number(value: object) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _nonempty_token(value: object, name: str, *, allow_int: bool = False) -> object:
    if allow_int and isinstance(value, int) and not isinstance(value, bool):
        if value <= 0:
            raise LipTimelineError(f"invalid_{name}")
        return value
    if not isinstance(value, str) or not value or len(value) > 96:
        raise LipTimelineError(f"invalid_{name}")
    if any(ord(ch) < 32 or ch in "\r\n" for ch in value):
        raise LipTimelineError(f"invalid_{name}")
    return value


@dataclass(frozen=True)
class LipObserveResult:
    accepted: bool
    reason: str
    openness: float
    playback_ms: float
    playback_id: Optional[object] = None


class LipSyncProcessor:
    """Explicitly enabled causal streaming lip openness processor.

    Gating: nonzero openness requires enabled=True, voice_enabled=True,
    lip_capable=True, an active bound playback generation, and actual consumed
    PCM energy. Text-only / unplayed audio / unsupported capability yields
    zero. The processor is bounded: fixed-sample energy window plus a capped
    timeline/breakpoint ring; no unbounded queues or future lookahead.
    """

    requires_binding_generation = True

    def __init__(
        self,
        *,
        enabled: bool = False,
        voice_enabled: bool = False,
        lip_capable: bool = False,
        scope_id: str = "default",
        character_id: Optional[str] = None,
        sample_rate: int = DEFAULT_SAMPLE_RATE,
        noise_floor: float = DEFAULT_NOISE_FLOOR,
        openness_gain: float = DEFAULT_OPENNESS_GAIN,
        rms_window_ms: float = DEFAULT_RMS_WINDOW_MS,
        attack_tau_ms: float = DEFAULT_ATTACK_TAU_MS,
        release_tau_ms: float = DEFAULT_RELEASE_TAU_MS,
        silence_close_ms: float = DEFAULT_SILENCE_CLOSE_MS,
        zero_epsilon: float = DEFAULT_ZERO_EPS,
        timeline_resolution_ms: float = DEFAULT_TIMELINE_RESOLUTION_MS,
        max_timeline_points: int = DEFAULT_MAX_TIMELINE_POINTS,
        max_breakpoints: int = DEFAULT_MAX_BREAKPOINTS,
    ) -> None:
        for name, value in (
            ("enabled", enabled),
            ("voice_enabled", voice_enabled),
            ("lip_capable", lip_capable),
        ):
            if not isinstance(value, bool):
                raise TypeError(f"{name} must be a bool")
        self._enabled = enabled
        self._voice_enabled = voice_enabled
        self._lip_capable = lip_capable
        self._scope_id = str(_nonempty_token(scope_id, "scope_id"))
        self._character_id = (
            None
            if character_id is None
            else str(_nonempty_token(character_id, "character_id"))
        )
        self._sample_rate = _strict_int(sample_rate, "sample_rate")
        if self._sample_rate <= 0 or self._sample_rate > 192000:
            raise LipTimelineError("invalid_sample_rate")
        for name, value in (
            ("noise_floor", noise_floor),
            ("openness_gain", openness_gain),
            ("rms_window_ms", rms_window_ms),
            ("attack_tau_ms", attack_tau_ms),
            ("release_tau_ms", release_tau_ms),
            ("silence_close_ms", silence_close_ms),
            ("timeline_resolution_ms", timeline_resolution_ms),
        ):
            _positive_float(value, name)
        if float(noise_floor) >= 1.0:
            raise LipTimelineError("invalid_noise_floor")
        self._noise_floor = float(noise_floor)
        self._openness_gain = float(openness_gain)
        self._rms_window_ms = float(rms_window_ms)
        self._attack_tau_ms = float(attack_tau_ms)
        self._release_tau_ms = float(release_tau_ms)
        self._silence_close_ms = float(silence_close_ms)
        self._zero_epsilon = _nonneg_float(zero_epsilon, "zero_epsilon")
        self._timeline_resolution_ms = float(timeline_resolution_ms)
        if self._rms_window_ms > 1000.0:
            raise LipTimelineError("invalid_rms_window_ms")
        if self._silence_close_ms > 60_000.0:
            raise LipTimelineError("invalid_silence_close_ms")
        if self._attack_tau_ms > 60_000.0 or self._release_tau_ms > 60_000.0:
            raise LipTimelineError("invalid_tau_ms")
        if self._timeline_resolution_ms > 60_000.0:
            raise LipTimelineError("invalid_timeline_resolution_ms")
        self._max_timeline_points = _strict_int(
            max_timeline_points, "max_timeline_points"
        )
        if self._max_timeline_points < 8:
            raise LipTimelineError("invalid_max_timeline_points")
        if self._max_timeline_points > MAX_TIMELINE_POINTS:
            raise LipTimelineError("invalid_max_timeline_points")
        self._max_breakpoints = _strict_int(max_breakpoints, "max_breakpoints")
        if self._max_breakpoints < 1:
            raise LipTimelineError("invalid_max_breakpoints")
        if self._max_breakpoints > MAX_BREAKPOINTS:
            raise LipTimelineError("invalid_max_breakpoints")

        dt_ms = 1000.0 / self._sample_rate
        self._dt_ms = dt_ms
        self._window_frames = max(
            1, int(round(self._sample_rate * self._rms_window_ms / 1000.0))
        )
        self._attack_coeff = math.exp(-dt_ms / self._attack_tau_ms)
        self._release_coeff = math.exp(-dt_ms / self._release_tau_ms)
        self._active_sample_threshold = self._noise_floor * 0.5

        self._enabled_state = enabled and voice_enabled and lip_capable
        self._closed = False
        self._revoked = False
        self._scope_generation = 1
        self._playback_generation = 0
        self._binding_generation = 0
        self._binding_valid = False
        self._playback_id: Optional[object] = None
        self._turn_id: Optional[str] = None
        self._playback_origin_ms: Optional[float] = None
        self._now_ms = 0.0
        self._next_record_ms: Optional[float] = None
        self._requires_new_binding = True
        self._active = False
        self._retired_playback_ids: Deque[object] = deque(maxlen=32)
        self._current_openness = 0.0
        self._points: Deque[Tuple[float, float]] = deque()
        self._raw_points: Deque[Tuple[float, float]] = deque()
        self._breakpoints: Deque[Dict[str, object]] = deque()
        self._raw_energy_accum = 0.0
        self._raw_frames_accum = 0
        self._window: Deque[float] = deque(maxlen=self._window_frames)
        self._window_sum = 0.0
        self._silence_ms = 0.0
        self._timeline_truncated_count = 0
        self._raw_timeline_truncated_count = 0
        self._breakpoints_truncated_count = 0
        self._dropped_through_ms: Optional[float] = None
        self._raw_dropped_through_ms: Optional[float] = None
        self._rejected_cue_count = 0
        self._stale_cue_count = 0
        self._last_audio_event_key: Optional[Tuple[object, object, int, int]] = None
        self._reset_count = 0
        self._revoke_count = 0
        self._released_events: List[Dict[str, object]] = []

    # ------------------------------------------------------------------ properties
    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def voice_enabled(self) -> bool:
        return self._voice_enabled

    @property
    def lip_capable(self) -> bool:
        return self._lip_capable

    @property
    def scope_id(self) -> str:
        return self._scope_id

    @property
    def character_id(self) -> Optional[str]:
        return self._character_id

    @property
    def scope_generation(self) -> int:
        return self._scope_generation

    @property
    def binding_generation(self) -> int:
        return self._binding_generation

    @property
    def binding_valid(self) -> bool:
        return self._binding_valid

    @property
    def playback_id(self) -> Optional[object]:
        return self._playback_id

    @property
    def turn_id(self) -> Optional[str]:
        return self._turn_id

    @property
    def current_openness(self) -> float:
        return self._current_openness

    @property
    def active(self) -> bool:
        return self._active

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def revoked(self) -> bool:
        return self._revoked

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def timeline_points(self) -> List[Tuple[float, float]]:
        return list(self._points)

    @property
    def raw_timeline_points(self) -> List[Tuple[float, float]]:
        return list(self._raw_points)

    @property
    def breakpoints(self) -> List[Dict[str, object]]:
        return [dict(item) for item in self._breakpoints]

    def _eligible(self) -> bool:
        return (
            not self._closed
            and not self._revoked
            and self._enabled
            and self._voice_enabled
            and self._lip_capable
        )

    def _trim_points(self) -> None:
        while len(self._points) > self._max_timeline_points:
            dropped_ms, _ = self._points.popleft()
            self._dropped_through_ms = (
                dropped_ms
                if self._dropped_through_ms is None
                else max(self._dropped_through_ms, dropped_ms)
            )
            self._timeline_truncated_count += 1
        while len(self._raw_points) > self._max_timeline_points:
            dropped_ms, _ = self._raw_points.popleft()
            self._raw_dropped_through_ms = (
                dropped_ms
                if self._raw_dropped_through_ms is None
                else max(self._raw_dropped_through_ms, dropped_ms)
            )
            self._raw_timeline_truncated_count += 1
        while len(self._breakpoints) > self._max_breakpoints:
            self._breakpoints.popleft()
            self._breakpoints_truncated_count += 1

    def _reset_window_metadata(self) -> None:
        self._timeline_truncated_count = 0
        self._raw_timeline_truncated_count = 0
        self._breakpoints_truncated_count = 0
        self._dropped_through_ms = None
        self._raw_dropped_through_ms = None

    def _window_complete(self) -> bool:
        return (
            self._timeline_truncated_count == 0
            and self._raw_timeline_truncated_count == 0
            and self._breakpoints_truncated_count == 0
        )

    def _window_info(self) -> Dict[str, object]:
        first = self._points[0][0] if self._points else None
        last = self._points[-1][0] if self._points else None
        raw_first = self._raw_points[0][0] if self._raw_points else None
        raw_last = self._raw_points[-1][0] if self._raw_points else None
        return {
            "complete": self._window_complete(),
            "retained_from_ms": None if first is None else round(first, 6),
            "retained_to_ms": None if last is None else round(last, 6),
            "raw_retained_from_ms": None if raw_first is None else round(raw_first, 6),
            "raw_retained_to_ms": None if raw_last is None else round(raw_last, 6),
            "dropped_point_count": self._timeline_truncated_count,
            "raw_dropped_point_count": self._raw_timeline_truncated_count,
            "breakpoints_truncated_count": self._breakpoints_truncated_count,
            "dropped_through_ms": None
            if self._dropped_through_ms is None
            else round(self._dropped_through_ms, 6),
            "raw_dropped_through_ms": None
            if self._raw_dropped_through_ms is None
            else round(self._raw_dropped_through_ms, 6),
            "max_timeline_points": self._max_timeline_points,
            "max_breakpoints": self._max_breakpoints,
        }

    def _clear_playback_audio_state(self) -> None:
        self._window.clear()
        self._window_sum = 0.0
        self._silence_ms = 0.0
        self._raw_energy_accum = 0.0
        self._raw_frames_accum = 0
        self._current_openness = 0.0

    def _record_point(
        self,
        ms: float,
        value: float,
        *,
        raw_rms: Optional[float] = None,
        replace_same: bool = True,
    ) -> None:
        value = min(1.0, max(0.0, float(value)))
        if self._points and ms < self._points[-1][0] - 1e-9:
            return
        if (
            replace_same
            and self._points
            and abs(ms - self._points[-1][0]) <= 1e-9
        ):
            self._points[-1] = (ms, value)
        else:
            self._points.append((ms, value))
        if raw_rms is not None:
            rv = min(1.0, max(0.0, float(raw_rms)))
            if (
                replace_same
                and self._raw_points
                and abs(ms - self._raw_points[-1][0]) <= 1e-9
            ):
                self._raw_points[-1] = (ms, rv)
            else:
                self._raw_points.append((ms, rv))
        self._trim_points()

    def _record_grid_if_due(self) -> None:
        if self._next_record_ms is None:
            return
        if self._now_ms + 1e-9 < self._next_record_ms:
            return
        if self._now_ms - self._next_record_ms > self._timeline_resolution_ms * 2.0:
            steps = int(
                math.floor(
                    (self._now_ms - self._next_record_ms)
                    / self._timeline_resolution_ms
                    + 1e-9
                )
            )
            self._next_record_ms += steps * self._timeline_resolution_ms
        raw = (
            math.sqrt(self._raw_energy_accum / self._raw_frames_accum)
            if self._raw_frames_accum > 0
            else 0.0
        )
        self._record_point(
            self._next_record_ms, self._current_openness, raw_rms=raw
        )
        self._raw_energy_accum = 0.0
        self._raw_frames_accum = 0
        self._next_record_ms += self._timeline_resolution_ms
        # Bound work per sample: skip any still-missed grid positions in O(1).
        if self._now_ms + 1e-9 >= self._next_record_ms:
            steps = int(
                math.floor(
                    (self._now_ms - self._next_record_ms)
                    / self._timeline_resolution_ms
                    + 1e-9
                )
            ) + 1
            self._next_record_ms += steps * self._timeline_resolution_ms

    def _append_breakpoint(self, ms: float, reason: str) -> None:
        ms = max(float(ms), self._now_ms)
        self._record_point(ms, 0.0, raw_rms=0.0)
        if not self._breakpoints or abs(float(self._breakpoints[-1]["ms"]) - ms) > 1e-9:
            self._breakpoints.append(
                {"ms": ms, "value": 0.0, "reason": reason}
            )
            self._trim_points()
        self._current_openness = 0.0
        self._active = False

    # ------------------------------------------------------------------ lifecycle/control
    def begin_playback(
        self,
        playback_id: object,
        turn_id: str,
        *,
        origin_ms: float = 0.0,
    ) -> bool:
        """Explicitly bind a new playback generation (strictly new timeline/state)."""
        return self._bind_playback(playback_id, turn_id, origin_ms)

    def _bind_playback(
        self, playback_id: object, turn_id: str, origin_ms: float
    ) -> bool:
        if self._closed:
            return False
        self._playback_id_validator(playback_id)
        self._turn_id_validator(turn_id)
        origin = _clock_ms(origin_ms, "origin_ms")
        if self._revoked:
            return False
        if self._playback_id is not None:
            self._release_binding_runtime(
                "superseded", preserve_timeline_breakpoint=False
            )
        self._playback_generation += 1
        self._binding_generation += 1
        self._playback_id = playback_id
        self._turn_id = turn_id
        self._playback_origin_ms = origin
        self._now_ms = origin
        self._next_record_ms = origin + self._timeline_resolution_ms
        self._points.clear()
        self._raw_points.clear()
        self._breakpoints.clear()
        self._reset_window_metadata()
        self._last_audio_event_key = None
        self._clear_playback_audio_state()
        self._record_point(origin, 0.0, raw_rms=0.0)
        eligible = self._eligible()
        self._binding_valid = True
        self._requires_new_binding = not eligible
        self._active = eligible
        return eligible

    @staticmethod
    def _playback_id_validator(playback_id: object) -> None:
        _nonempty_token(playback_id, "playback_id", allow_int=True)

    @staticmethod
    def _turn_id_validator(turn_id: object) -> str:
        if not isinstance(turn_id, str) or not turn_id or len(turn_id) > 128:
            raise LipTimelineError("invalid_turn_id")
        if any(ord(ch) < 32 or ch in "\r\n" for ch in turn_id):
            raise LipTimelineError("invalid_turn_id")
        return turn_id

    def _release_binding_runtime(
        self, reason: str, *, preserve_timeline_breakpoint: bool
    ) -> None:
        if (
            preserve_timeline_breakpoint
            and self._playback_id is not None
            and self._playback_origin_ms is not None
            and (self._active or self._current_openness > 0.0)
        ):
            reachable = max(self._now_ms, self._playback_origin_ms)
            self._append_breakpoint(reachable, reason)
        if (
            self._playback_id is not None
            and self._playback_id not in self._retired_playback_ids
        ):
            self._retired_playback_ids.append(self._playback_id)
        self._active = False
        self._current_openness = 0.0
        self._clear_playback_audio_state()
        self._binding_valid = False
        self._requires_new_binding = True
        self._released_events.append(
            {"reason": reason, "at_ms": self._now_ms, "playback_id": self._playback_id}
        )
        if len(self._released_events) > 32:
            self._released_events = self._released_events[-32:]

    def _clear_bound_data_and_metadata(self, reason: str) -> None:
        had_binding = self._playback_id is not None
        if had_binding:
            self._release_binding_runtime(
                reason, preserve_timeline_breakpoint=False
            )
        else:
            self._active = False
            self._current_openness = 0.0
            self._clear_playback_audio_state()
            self._binding_valid = False
            self._requires_new_binding = True
        self._playback_id = None
        self._turn_id = None
        self._playback_origin_ms = None
        self._now_ms = 0.0
        self._next_record_ms = None
        self._last_audio_event_key = None
        self._points.clear()
        self._raw_points.clear()
        self._breakpoints.clear()
        self._reset_window_metadata()

    def set_enabled(self, enabled: bool) -> None:
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if self._closed:
            return
        if enabled == self._enabled:
            return
        self._clear_bound_data_and_metadata("disabled" if not enabled else "enabled")
        self._enabled = enabled
        self._scope_generation += 1
        self._requires_new_binding = True

    def set_voice_enabled(self, enabled: bool) -> None:
        if not isinstance(enabled, bool):
            raise TypeError("voice_enabled must be a bool")
        if self._closed:
            return
        if enabled == self._voice_enabled:
            return
        self._clear_bound_data_and_metadata(
            "voice_disabled" if not enabled else "voice_enabled"
        )
        self._voice_enabled = enabled
        self._scope_generation += 1
        self._requires_new_binding = True

    def set_character(self, character_id: str, *, lip_capable: bool) -> None:
        if not isinstance(lip_capable, bool):
            raise TypeError("lip_capable must be a bool")
        if self._closed:
            return
        cid = str(_nonempty_token(character_id, "character_id"))
        changed = cid != self._character_id or lip_capable != self._lip_capable
        if not changed:
            return
        self._clear_bound_data_and_metadata("character_switch_or_capability")
        self._character_id = cid
        self._lip_capable = lip_capable
        self._scope_generation += 1
        self._requires_new_binding = True

    def revoke(self, reason: str = "revoked") -> None:
        if not isinstance(reason, str) or not reason or len(reason) > 64:
            raise LipTimelineError("invalid_reason")
        if self._closed:
            return
        self._release_binding_runtime(
            "revoked", preserve_timeline_breakpoint=True
        )
        self._revoked = True
        self._revoke_count += 1
        self._requires_new_binding = True

    def restart(
        self,
        *,
        scope_id: Optional[str] = None,
        character_id: Optional[str] = None,
        voice_enabled: Optional[bool] = None,
        lip_capable: Optional[bool] = None,
        enabled: Optional[bool] = None,
    ) -> None:
        if self._closed:
            raise LipTimelineError("closed")
        if scope_id is not None:
            self._scope_id = str(_nonempty_token(scope_id, "scope_id"))
        if character_id is not None:
            self._character_id = str(_nonempty_token(character_id, "character_id"))
        for name, value in (
            ("voice_enabled", voice_enabled),
            ("lip_capable", lip_capable),
            ("enabled", enabled),
        ):
            if value is not None and not isinstance(value, bool):
                raise TypeError(f"{name} must be a bool")
        if voice_enabled is not None:
            self._voice_enabled = voice_enabled
        if lip_capable is not None:
            self._lip_capable = lip_capable
        if enabled is not None:
            self._enabled = enabled
        if self._playback_id is not None:
            self._release_binding_runtime(
                "restart", preserve_timeline_breakpoint=False
            )
        self._scope_generation += 1
        self._playback_generation = 0
        self._playback_id = None
        self._turn_id = None
        self._playback_origin_ms = None
        self._now_ms = 0.0
        self._next_record_ms = None
        self._points.clear()
        self._raw_points.clear()
        self._breakpoints.clear()
        self._reset_window_metadata()
        self._retired_playback_ids.clear()
        self._revoked = False
        self._requires_new_binding = True
        self._binding_valid = False
        self._active = False
        self._last_audio_event_key = None
        self._clear_playback_audio_state()
        self._reset_count += 1

    def close(self) -> None:
        if self._closed:
            return
        if self._playback_id is not None:
            self._release_binding_runtime(
                "closed", preserve_timeline_breakpoint=True
            )
        self._enabled = False
        self._active = False
        self._binding_valid = False
        self._clear_playback_audio_state()
        self._closed = True
        self._requires_new_binding = True

    def __enter__(self) -> "LipSyncProcessor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def on_playback_started(
        self, playback_id: object, turn_id: str, clock_ms: float = 0.0
    ) -> bool:
        """Engine hook: explicit binding for a new playback generation.

        Never auto-binds from cue ingestion. Always clears any previous
        round/window before binding, including when gating is ineligible, so old
        frames can never be exported under a new character/round.
        """
        if self._closed:
            return False
        self._playback_id_validator(playback_id)
        self._turn_id_validator(turn_id)
        origin = _clock_ms(clock_ms, "clock_ms")
        if self._revoked:
            return False
        return self._bind_playback(playback_id, turn_id, origin)

    # ------------------------------------------------------------------ cue ingestion
    def _reject(self, reason: str, *, stale: bool = False) -> LipObserveResult:
        self._rejected_cue_count += 1
        if stale:
            self._stale_cue_count += 1
        return LipObserveResult(
            accepted=False,
            reason=reason,
            openness=self._current_openness,
            playback_ms=self._now_ms,
            playback_id=self._playback_id,
        )

    def _cue_playback_matches(self, playback_id: object) -> bool:
        return self._playback_id is not None and playback_id == self._playback_id

    def _cue_turn_matches(self, turn_id: object) -> bool:
        return self._turn_id is not None and turn_id == self._turn_id

    def observe_cue(
        self,
        cue: LipSyncCue,
        *,
        pcm: Optional[bytes] = None,
        frames: int = 0,
        sample_rate: Optional[int] = None,
        binding_generation: Optional[int] = None,
    ) -> LipObserveResult:
        """Consume a PlaybackEngine LipSyncCue plus optional raw consumed PCM.

        Engine integration passes the exact consumed PCM bytes/frames for
        kind=="audio"; without PCM, a documented cue-only fallback treats cue.rms
        as piecewise-constant over the cue interval (less chunk-invariant).
        Explicit binding is required (begin_playback/on_playback_started): this
        method never auto-binds. Engine callers pass the binding_generation
        token returned via the binding property so stale cues from a prior
        binding with reused IDs are rejected; direct callers may pass it too.
        """
        if not isinstance(cue, LipSyncCue):
            raise LipTimelineError("invalid_cue")
        if self._closed:
            return self._reject("closed")
        if self._revoked:
            return self._reject("revoked")
        if cue.kind not in ("audio", "underrun", "reset"):
            return self._reject("unsupported_cue_kind")
        self._playback_id_validator(cue.playback_id)
        if not _is_finite_number(cue.start_ms) or not _is_finite_number(cue.end_ms):
            raise LipTimelineError("invalid_cue_clock")
        start_ms = float(cue.start_ms)
        end_ms = float(cue.end_ms)
        if (
            start_ms < 0.0
            or end_ms < start_ms
            or start_ms > MAX_CLOCK_MS
            or end_ms > MAX_CLOCK_MS
        ):
            raise LipTimelineError("invalid_cue_clock")
        if binding_generation is not None:
            if not isinstance(binding_generation, int) or isinstance(
                binding_generation, bool
            ):
                return self._reject("invalid_binding_generation")
            if (
                self._binding_generation == 0
                or binding_generation != self._binding_generation
            ):
                return self._reject("binding_generation_mismatch", stale=True)
        if not self._eligible():
            return self._reject("not_eligible")
        if (
            self._playback_id is None
            or not self._binding_valid
            or self._requires_new_binding
        ):
            return self._reject(
                "not_bound" if self._playback_id is None else "awaiting_new_binding",
                stale=True,
            )
        if not self._cue_playback_matches(cue.playback_id):
            return self._reject("playback_id_mismatch", stale=True)
        if not self._cue_turn_matches(cue.turn_id):
            return self._reject("turn_id_mismatch", stale=True)
        if cue.kind == "reset":
            return self._observe_reset(
                cue, has_binding_generation=binding_generation is not None
            )
        if not self._active:
            return self._reject("not_active", stale=True)
        if cue.kind == "audio":
            return self._observe_audio(cue, pcm=pcm, frames=frames, sample_rate=sample_rate)
        return self._observe_underrun(cue)

    def _observe_reset(
        self, cue: LipSyncCue, *, has_binding_generation: bool
    ) -> LipObserveResult:
        if not self._active:
            return self._reject("duplicate_reset", stale=True)
        if not has_binding_generation:
            # Direct no-token reset must match the actual current playback clock
            # (engine calls always carry the explicit binding_generation token).
            if abs(float(cue.start_ms) - self._now_ms) > 1.0:
                return self._reject("reset_time_mismatch", stale=True)
        reset_ms = max(self._now_ms, float(cue.start_ms))
        self._now_ms = reset_ms
        self._append_breakpoint(reset_ms, cue.reason or "reset")
        self._active = False
        self._current_openness = 0.0
        self._clear_playback_audio_state()
        if self._playback_id not in self._retired_playback_ids:
            self._retired_playback_ids.append(self._playback_id)
        self._binding_valid = False
        self._requires_new_binding = True
        self._reset_count += 1
        return LipObserveResult(
            accepted=True,
            reason=cue.reason or "reset",
            openness=0.0,
            playback_ms=self._now_ms,
            playback_id=self._playback_id,
        )

    def _observe_underrun(self, cue: LipSyncCue) -> LipObserveResult:
        start = float(cue.start_ms)
        end = float(cue.end_ms)
        if start + 1e-9 < self._now_ms:
            return self._reject("stale_underrun", stale=True)
        if start > self._now_ms + 1e-9:
            self._advance_silence_to(start)
        if end > self._now_ms + 1e-9:
            self._advance_silence_to(end)
        elif end == start and end == self._now_ms:
            # Zero-length waiting_input marker: no time passes; natural release
            # continues on subsequent silence/underrun ticks or reset.
            pass
        return LipObserveResult(
            accepted=True,
            reason="underrun",
            openness=self._current_openness,
            playback_ms=self._now_ms,
            playback_id=self._playback_id,
        )

    def _ensure_audio_clock(self, start: float) -> Optional[LipObserveResult]:
        if start + 1e-9 < self._now_ms:
            return self._reject("stale_audio", stale=True)
        if start > self._now_ms + 1e-9:
            self._advance_silence_to(start)
        return None

    def _process_sample(self, x: float, *, record_raw: bool = True) -> None:
        x2 = x * x
        if self._window.maxlen:
            if len(self._window) == self._window.maxlen:
                old = self._window.popleft()
                self._window_sum -= old
            self._window.append(x2)
            self._window_sum += x2
        if self._window_sum < 0.0:
            self._window_sum = 0.0
        rms = math.sqrt(self._window_sum / self._window_frames)
        if rms > self._noise_floor:
            target = min(
                1.0, (rms - self._noise_floor) * self._openness_gain
            )
        else:
            target = 0.0
        if target > self._current_openness:
            self._current_openness += (
                target - self._current_openness
            ) * (1.0 - self._attack_coeff)
        else:
            self._current_openness += (
                target - self._current_openness
            ) * (1.0 - self._release_coeff)
        if abs(x) >= self._active_sample_threshold:
            self._silence_ms = 0.0
        else:
            self._silence_ms += self._dt_ms
            if self._silence_ms >= self._silence_close_ms:
                self._current_openness = 0.0
                self._window.clear()
                self._window_sum = 0.0
        if self._current_openness < self._zero_epsilon and target <= 0.0:
            self._current_openness = 0.0
        if record_raw:
            self._raw_energy_accum += x2
            self._raw_frames_accum += 1
        self._now_ms += self._dt_ms
        self._record_grid_if_due()

    def _process_zero_samples(self, count: int, *, record_raw: bool = True) -> None:
        for _ in range(max(0, count)):
            self._process_sample(0.0, record_raw=record_raw)

    def _advance_silence_to(self, target_ms: float) -> None:
        target_ms = _clock_ms(target_ms, "clock_ms")
        if target_ms <= self._now_ms + 1e-9:
            return
        duration_ms = target_ms - self._now_ms
        if duration_ms <= 1e-9:
            return
        # Process at most up to the bounded closure point; then skip remaining
        # time in O(1) while keeping the timeline clock exact.
        remaining_until_closed = max(0.0, self._silence_close_ms - self._silence_ms)
        process_ms = min(duration_ms, remaining_until_closed)
        if process_ms > 0.0:
            n = int(round(process_ms * self._sample_rate / 1000.0))
            self._process_zero_samples(n)
        if self._now_ms < target_ms - 1e-9:
            skipped_ms = target_ms - self._now_ms
            skipped_frames = int(
                round(skipped_ms * self._sample_rate / 1000.0)
            )
            self._current_openness = 0.0
            self._window.clear()
            self._window_sum = 0.0
            self._silence_ms = self._silence_close_ms
            if skipped_frames > 0:
                self._raw_frames_accum += skipped_frames
            self._now_ms = target_ms
            self._record_point(target_ms, 0.0, raw_rms=0.0)
            if self._next_record_ms is not None:
                if self._next_record_ms <= target_ms + 1e-9:
                    steps = int(
                        math.floor(
                            (target_ms - self._next_record_ms)
                            / self._timeline_resolution_ms
                            + 1e-9
                        )
                    ) + 1
                    self._next_record_ms += steps * self._timeline_resolution_ms

    def _observe_audio(
        self,
        cue: LipSyncCue,
        *,
        pcm: Optional[bytes],
        frames: int,
        sample_rate: Optional[int],
    ) -> LipObserveResult:
        start = float(cue.start_ms)
        end = float(cue.end_ms)
        key = (
            cue.playback_id,
            cue.turn_id,
            cue.seq,
            round(start, 6),
            round(end, 6),
        )
        if key == self._last_audio_event_key:
            return self._reject("duplicate_audio", stale=True)
        if pcm is None or frames <= 0:
            span = max(0.0, end - start)
            if span <= 0.0:
                return self._reject("invalid_audio_span")
            if span > MAX_FALLBACK_SPAN_MS:
                return self._reject("cue_span_too_large")
            if not _is_finite_number(cue.rms) or float(cue.rms) < 0.0 or float(cue.rms) > 1.0:
                return self._reject("invalid_cue_rms")
            sr = self._sample_rate
            n_frames = int(round(span * sr / 1000.0))
            if n_frames <= 0:
                return self._reject("invalid_audio_span")
            rate = int(round(float(cue.rms) * 32767.0))
            rate = max(0, min(32767, rate))
            sample_value = rate / 32768.0
            source_end = start + n_frames * 1000.0 / sr
            if source_end > MAX_CLOCK_MS:
                return self._reject("clock_out_of_range", stale=True)
        else:
            if not isinstance(frames, int) or isinstance(frames, bool) or frames < 0:
                return self._reject("invalid_frame_count")
            sr = self._sample_rate if sample_rate is None else _strict_int(
                sample_rate, "sample_rate"
            )
            if sr != self._sample_rate:
                return self._reject("sample_rate_mismatch")
            if not isinstance(pcm, (bytes, bytearray, memoryview)):
                return self._reject("invalid_pcm")
            data = bytes(pcm)
            if len(data) % 2 != 0:
                return self._reject("odd_pcm_bytes")
            n_frames = len(data) // 2
            if frames != n_frames:
                return self._reject("frame_count_mismatch")
            source_end = start + n_frames * 1000.0 / sr
            if source_end > MAX_CLOCK_MS:
                return self._reject("clock_out_of_range", stale=True)
        reject = self._ensure_audio_clock(start)
        if reject is not None:
            return reject
        self._last_audio_event_key = key
        if self._window.maxlen is None:
            raise AssertionError
        # Process exact source samples starting at cue.start_ms.
        self._now_ms = start
        if pcm is None or frames <= 0:
            for _ in range(n_frames):
                self._process_sample(sample_value)
        else:
            for (sample,) in struct.iter_unpack("<h", data):
                self._process_sample(sample / 32768.0)
        self._now_ms = source_end
        if end > source_end + 1e-9:
            self._advance_silence_to(end)
        elif self._now_ms < end - 1e-9:
            self._now_ms = end
        if self._next_record_ms is not None and self._next_record_ms <= source_end:
            self._record_grid_if_due()
        return LipObserveResult(
            accepted=True,
            reason="audio",
            openness=self._current_openness,
            playback_ms=self._now_ms,
            playback_id=self._playback_id,
        )

    # ------------------------------------------------------------------ timelines/queries
    def _raw_rms_curve_value(self, ms: float) -> float:
        pts = list(self._raw_points)
        if not pts:
            return 0.0
        if ms <= pts[0][0]:
            return pts[0][1]
        if ms >= pts[-1][0]:
            return pts[-1][1]
        lo, hi = 0, len(pts) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if pts[mid][0] <= ms:
                lo = mid
            else:
                hi = mid
        t0, v0 = pts[lo]
        t1, v1 = pts[hi]
        if t1 <= t0:
            return v1
        frac = (ms - t0) / (t1 - t0)
        return v0 + (v1 - v0) * frac

    def _query_ms(self, playback_ms: float) -> float:
        if not _is_finite_number(playback_ms):
            raise LipTimelineError("invalid_query_ms")
        ms = float(playback_ms)
        if ms < 0.0 or ms > MAX_CLOCK_MS:
            raise LipTimelineError("invalid_query_ms")
        return ms

    def sample_at(self, playback_ms: float) -> float:
        """Return refined openness at an absolute playback clock position (ms)."""

        ms = self._query_ms(playback_ms)
        if ms < 0.0:
            return 0.0
        for bp in self._breakpoints:
            if ms >= float(bp["ms"]) - 1e-9:
                return 0.0
        pts = self._points
        if not pts:
            return 0.0
        if (
            self._playback_origin_ms is not None
            and ms < self._playback_origin_ms - 1e-9
        ):
            return 0.0
        if self._timeline_truncated_count > 0 and ms < pts[0][0] - 1e-9:
            # Retained window does not cover this time; never project the first
            # surviving point backward into the discarded region.
            return 0.0
        if ms <= pts[0][0]:
            return pts[0][1]
        if ms >= pts[-1][0]:
            return pts[-1][1]
        # Deque indexing is not O(1); timeline is bounded and small enough.
        values = list(pts)
        lo, hi = 0, len(values) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if values[mid][0] <= ms:
                lo = mid
            else:
                hi = mid
        t0, v0 = values[lo]
        t1, v1 = values[hi]
        if t1 <= t0:
            return v1
        frac = (ms - t0) / (t1 - t0)
        return min(1.0, max(0.0, v0 + (v1 - v0) * frac))

    def raw_rms_at(self, playback_ms: float) -> float:
        ms = self._query_ms(playback_ms)
        if ms < 0.0:
            return 0.0
        if (
            self._playback_origin_ms is not None
            and ms < self._playback_origin_ms - 1e-9
        ):
            return 0.0
        if not self._raw_points:
            return 0.0
        if (
            self._raw_timeline_truncated_count > 0
            and ms < self._raw_points[0][0] - 1e-9
        ):
            return 0.0
        return self._raw_rms_curve_value(ms)

    def _timeline_error_bounds(self) -> Dict[str, object]:
        grid_bound = round(
            self._timeline_resolution_ms
            + 1.0
            + 1000.0 / self._sample_rate,
            6,
        )
        return {
            "time_unit": "ms",
            "playback_clock_quantization_ms": 1.0,
            "source_sample_period_ms": round(1000.0 / self._sample_rate, 6),
            "timeline_resolution_ms": self._timeline_resolution_ms,
            "timeline_grid_error_bound_ms": grid_bound,
            "bound_ms": grid_bound,
            "note": (
                "timeline_grid_error_bound_ms covers 2 ms timeline grid + "
                "integer-ms playback clock + one source sample; 30/60 fps "
                "render sampling interval is a separate fixture/render bound"
            ),
        }

    def duration_ms(self) -> float:
        if not self._points:
            return 0.0
        last = max(
            self._points[-1][0],
            float(self._breakpoints[-1]["ms"]) if self._breakpoints else 0.0,
        )
        origin = self._playback_origin_ms if self._playback_origin_ms is not None else 0.0
        return max(0.0, last - origin)

    def export_timeline(self, *, playback_id: Optional[object] = None) -> Dict[str, object]:
        pid = self._playback_id if playback_id is None else playback_id
        self._playback_id_validator(pid)
        origin = self._playback_origin_ms if self._playback_origin_ms is not None else (
            self._points[0][0] if self._points else 0.0
        )
        points = [
            {"ms": round(ms, 6), "value": round(min(1.0, max(0.0, value)), 6)}
            for ms, value in self._points
        ]
        raw_points = [
            {"ms": round(ms, 6), "raw_rms": round(min(1.0, max(0.0, value)), 6)}
            for ms, value in self._raw_points
        ]
        breaks = [
            {
                "ms": round(float(bp["ms"]), 6),
                "value": 0.0,
                "reason": str(bp["reason"]),
            }
            for bp in self._breakpoints
        ]
        return {
            "schema": V08_TIMELINE_SCHEMA,
            "version": V08_VERSION,
            "kind": "refined_openness_timeline",
            "playback_id": pid,
            "turn_id": self._turn_id,
            "scope_id": self._scope_id,
            "scope_generation": self._scope_generation,
            "binding_generation": self._binding_generation,
            "binding_valid": self._binding_valid,
            "character_id": self._character_id,
            "sample_rate": self._sample_rate,
            "time_origin": "absolute_playback_clock_ms",
            "playback_origin_ms": round(float(origin), 6),
            "time_unit": "ms",
            "value_unit": "normalized_openness",
            "value_range": [0.0, 1.0],
            "error_bounds": {
                **self._timeline_error_bounds(),
                "cue_timing_note": (
                    "cue timestamps are integer-ms playback-clock values from the sink; "
                    "source samples are placed sample-accurately within consumed blocks; "
                    "non-tick tails are treated as source frames followed by silence fill"
                ),
            },
            "signal_basis": "consumed_pcm_energy_envelope_not_phoneme_or_viseme",
            "audio_input_requirement": (
                "consumed_played_pcm_only; no text, queued/unplayed audio, or future samples"
            ),
            "points": points,
            "raw_rms_points": raw_points,
            "breakpoints": breaks,
            "duration_ms": round(self.duration_ms(), 6),
            "window": self._window_info(),
            "timeline_truncated_count": self._timeline_truncated_count,
            "raw_timeline_truncated_count": self._raw_timeline_truncated_count,
            "breakpoints_truncated_count": self._breakpoints_truncated_count,
            "algorithm": {
                "rms_window_ms": self._rms_window_ms,
                "noise_floor": self._noise_floor,
                "openness_gain": self._openness_gain,
                "attack_tau_ms": self._attack_tau_ms,
                "release_tau_ms": self._release_tau_ms,
                "silence_close_ms": self._silence_close_ms,
                "timeline_resolution_ms": self._timeline_resolution_ms,
            },
        }

    def export_fixture(
        self, *, fps: int = 30, playback_id: Optional[object] = None
    ) -> Dict[str, object]:
        if fps not in _ALLOWED_FPS:
            raise LipTimelineError("invalid_fps")
        pid = self._playback_id if playback_id is None else playback_id
        self._playback_id_validator(pid)
        if not self._window_complete():
            raise LipTimelineError(
                "timeline_truncated",
                "full static fixture refused: bounded timeline was truncated",
            )
        origin = self._playback_origin_ms if self._playback_origin_ms is not None else (
            self._points[0][0] if self._points else 0.0
        )
        duration = self.duration_ms()
        if not math.isfinite(duration) or duration < 0.0 or duration > MAX_CLOCK_MS:
            raise LipTimelineError("invalid_duration")
        # Ensure a zero closure at playback end when duration is present and the
        # final sampled value is nonzero (e.g., terminal reset missing).
        points_out: List[Dict[str, float]] = []
        frame_count = int(math.floor(duration * fps / 1000.0 + 1e-9))
        if frame_count + 1 > MAX_FIXTURE_POINTS:
            raise LipTimelineError(
                "fixture_too_long",
                "full static fixture refused: frame count exceeds bounded limit",
            )
        for frame_index in range(frame_count + 1):
            rel_ms = frame_index * 1000.0 / fps
            if rel_ms > duration + 1e-6:
                break
            value = self.sample_at(origin + rel_ms)
            points_out.append(
                {"ms": round(rel_ms, 6), "value": round(value, 6)}
            )
        breaks_rel: List[Dict[str, object]] = []
        for bp in self._breakpoints:
            rel = float(bp["ms"]) - origin
            if rel < -1e-9:
                continue
            rel = max(0.0, rel)
            breaks_rel.append(
                {"ms": round(rel, 6), "value": 0.0, "reason": str(bp["reason"])}
            )
        # Insert breakpoints as exact zero samples so low-fps renderers that
        # only consume timeline points clear immediately at the breakpoint.
        for br in breaks_rel:
            rel_ms = float(br["ms"])
            inserted = False
            for item in points_out:
                if abs(item["ms"] - rel_ms) <= 1e-6:
                    item["value"] = 0.0
                    inserted = True
                    break
            if not inserted:
                points_out.append({"ms": round(rel_ms, 6), "value": 0.0})
        points_out.sort(key=lambda p: p["ms"])
        deduped: List[Dict[str, float]] = []
        for item in points_out:
            if deduped and abs(deduped[-1]["ms"] - item["ms"]) <= 1e-6:
                deduped[-1]["value"] = min(deduped[-1]["value"], item["value"])
            else:
                deduped.append(item)
        # Endpoint at exact duration with zero closure for static playback.
        if duration > 0.0:
            if abs(deduped[-1]["ms"] - duration) <= 1e-6:
                deduped[-1]["value"] = 0.0 if deduped[-1]["value"] > 0.0 else deduped[-1]["value"]
            elif deduped[-1]["ms"] < duration:
                deduped.append(
                    {"ms": round(duration, 6), "value": 0.0}
                )
        for item in deduped:
            item["value"] = round(min(1.0, max(0.0, item["value"])), 6)
            item["ms"] = round(max(0.0, item["ms"]), 6)
        timeline_bounds = self._timeline_error_bounds()
        render_interval_ms = round(1000.0 / fps, 6)
        fixture_error_bounds = {
            **timeline_bounds,
            "fps": fps,
            "render_sampling_interval_ms": render_interval_ms,
            "render_time_error_bound_ms": round(
                float(timeline_bounds["timeline_grid_error_bound_ms"])
                + render_interval_ms,
                6,
            ),
            "note": (
                "timeline_grid_error_bound_ms is the 2 ms timeline/placement "
                "bound; render_sampling_interval_ms is the 30/60 fps frame "
                "interval; breakpoint zero samples are inserted at exact ms"
            ),
        }
        fixture = {
            "schema": V08_FIXTURE_SCHEMA,
            "version": V08_VERSION,
            "kind": "static_avatar_lip_fixture",
            "playback_id": pid,
            "timeline": deduped,
            "fps": fps,
            "time_origin": "relative_to_playback_start_ms",
            "time_unit": "ms",
            "value_unit": "normalized_openness",
            "value_range": [0.0, 1.0],
            "duration_ms": round(duration, 6),
            "breakpoints": breaks_rel,
            "time_error_bound_ms": timeline_bounds["timeline_grid_error_bound_ms"],
            "render_sampling_interval_ms": render_interval_ms,
            "error_bounds": fixture_error_bounds,
            "window_complete": True,
            "source_timeline_schema": V08_TIMELINE_SCHEMA,
            "resampling_basis": "absolute_frame_index_times_1000_over_fps",
            "note": (
                "static resampled fixture for low-refresh display; not live playback; "
                "low-fps renderer must sample absolute playback position and clear on breakpoints"
            ),
        }
        return fixture

    def diagnostics(self) -> Dict[str, object]:
        return {
            "enabled": self._enabled,
            "voice_enabled": self._voice_enabled,
            "lip_capable": self._lip_capable,
            "eligible": self._eligible(),
            "closed": self._closed,
            "revoked": self._revoked,
            "scope_id": self._scope_id,
            "scope_generation": self._scope_generation,
            "character_id": self._character_id,
            "playback_id": self._playback_id,
            "turn_id": self._turn_id,
            "active": self._active,
            "current_openness": round(self._current_openness, 6),
            "frames_window": self._window_frames,
            "window_frames_live": len(self._window),
            "timeline_points": len(self._points),
            "raw_points": len(self._raw_points),
            "breakpoints": len(self._breakpoints),
            "max_timeline_points": self._max_timeline_points,
            "timeline_truncated_count": self._timeline_truncated_count,
            "raw_timeline_truncated_count": self._raw_timeline_truncated_count,
            "breakpoints_truncated_count": self._breakpoints_truncated_count,
            "window": self._window_info(),
            "rejected_cue_count": self._rejected_cue_count,
            "stale_cue_count": self._stale_cue_count,
            "reset_count": self._reset_count,
            "revoke_count": self._revoke_count,
            "released_events": [dict(e) for e in self._released_events],
            "raw_rms_points_live": len(self._raw_points),
        }


# ---------------------------------------------------------------------- fixture/display adapters
def validate_avatar_lip_fixture(fixture: Dict[str, object]) -> Dict[str, object]:
    if not isinstance(fixture, dict):
        raise LipTimelineError("invalid_fixture")
    if fixture.get("schema") != V08_FIXTURE_SCHEMA:
        raise LipTimelineError("fixture_schema_mismatch")
    if fixture.get("version") != V08_VERSION:
        raise LipTimelineError("fixture_version_mismatch")
    _nonempty_token(fixture.get("playback_id"), "playback_id", allow_int=True)
    fps = fixture.get("fps")
    if fps not in _ALLOWED_FPS:
        raise LipTimelineError("invalid_fixture_fps")
    timeline = fixture.get("timeline")
    if not isinstance(timeline, list) or not timeline:
        raise LipTimelineError("invalid_fixture_timeline")
    if len(timeline) > MAX_FIXTURE_POINTS:
        raise LipTimelineError("fixture_too_long")
    last_ms = -1.0
    for item in timeline:
        if not isinstance(item, dict):
            raise LipTimelineError("invalid_fixture_timeline_point")
        ms = item.get("ms")
        value = item.get("value")
        if (
            not isinstance(ms, (int, float))
            or isinstance(ms, bool)
            or not math.isfinite(float(ms))
            or float(ms) < last_ms - 1e-9
        ):
            raise LipTimelineError("invalid_fixture_timeline_point")
        if (
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(float(value))
            or not (0.0 <= float(value) <= 1.0)
        ):
            raise LipTimelineError("invalid_fixture_timeline_value")
        last_ms = float(ms)
    return fixture


def sample_fixture_at(fixture: Dict[str, object], relative_ms: float) -> float:
    validate_avatar_lip_fixture(fixture)
    if not _is_finite_number(relative_ms):
        raise LipTimelineError("invalid_query_ms")
    ms = float(relative_ms)
    if ms > MAX_CLOCK_MS:
        raise LipTimelineError("invalid_query_ms")
    if ms < 0.0:
        return 0.0
    breaks = fixture.get("breakpoints") or []
    if isinstance(breaks, list):
        for bp in breaks:
            if isinstance(bp, dict):
                bp_ms = bp.get("ms")
                if isinstance(bp_ms, (int, float)) and not isinstance(bp_ms, bool):
                    if ms >= float(bp_ms) - 1e-9:
                        return 0.0
    timeline = fixture["timeline"]
    assert isinstance(timeline, list)
    if ms <= float(timeline[0]["ms"]):
        return float(timeline[0]["value"])
    if ms >= float(timeline[-1]["ms"]):
        return float(timeline[-1]["value"])
    lo, hi = 0, len(timeline) - 1
    while lo + 1 < hi:
        mid = (lo + hi) // 2
        if float(timeline[mid]["ms"]) <= ms:
            lo = mid
        else:
            hi = mid
    t0 = float(timeline[lo]["ms"])
    t1 = float(timeline[hi]["ms"])
    v0 = float(timeline[lo]["value"])
    v1 = float(timeline[hi]["value"])
    if t1 <= t0:
        return min(1.0, max(0.0, v1))
    frac = (ms - t0) / (t1 - t0)
    return min(1.0, max(0.0, v0 + (v1 - v0) * frac))


def frame_playback_ms(frame_index: int, fps: int) -> float:
    """Absolute relative playback position for a display frame (no accumulation)."""

    idx = _strict_int(frame_index, "frame_index")
    if idx < 0:
        raise LipTimelineError("invalid_frame_index")
    if fps not in _ALLOWED_FPS:
        raise LipTimelineError("invalid_fps")
    value = idx * 1000.0 / fps
    if not math.isfinite(value) or value > MAX_CLOCK_MS:
        raise LipTimelineError("invalid_frame_index")
    return value


class AvatarLipTimelineAdapter:
    """Low-refresh adapter: absolute-time sampling, stale skip, immediate zero."""

    def __init__(self, fixture: Dict[str, object]) -> None:
        self._fixture = validate_avatar_lip_fixture(fixture)
        self._fps = int(self._fixture["fps"])
        self._timeline = self._fixture["timeline"]
        assert isinstance(self._timeline, list)
        self._breaks = [
            float(bp["ms"])
            for bp in (self._fixture.get("breakpoints") or [])
            if isinstance(bp, dict) and isinstance(bp.get("ms"), (int, float))
        ]
        self._last_applied_ms = -1.0
        self._current_value = 0.0
        self._forced_breaks: List[float] = []
        self._stale_skipped = 0
        self._applied_frames = 0
        self._playback_id = self._fixture["playback_id"]

    @property
    def playback_id(self) -> object:
        return self._playback_id

    @property
    def current_value(self) -> float:
        return self._current_value

    @property
    def fps(self) -> int:
        return self._fps

    @property
    def stale_skipped(self) -> int:
        return self._stale_skipped

    def sample_at(self, relative_ms: float) -> float:
        if not _is_finite_number(relative_ms):
            raise LipTimelineError("invalid_query_ms")
        ms = float(relative_ms)
        if ms > MAX_CLOCK_MS:
            raise LipTimelineError("invalid_query_ms")
        if ms < 0.0:
            return 0.0
        if any(ms >= b - 1e-9 for b in self._forced_breaks):
            return 0.0
        return sample_fixture_at(self._fixture, ms)

    def frame_ms(self, frame_index: int, fps: Optional[int] = None) -> float:
        info = validate_avatar_lip_fixture(self._fixture)
        return frame_playback_ms(frame_index, fps or int(info["fps"]))

    def sample_frame(self, frame_index: int, fps: Optional[int] = None) -> float:
        return self.sample_at(self.frame_ms(frame_index, fps))

    def apply_frame(
        self,
        frame_index: int,
        *,
        fps: Optional[int] = None,
        playback_id: Optional[object] = None,
    ) -> Dict[str, object]:
        """Apply one absolute-clocked display frame; stale frames are skipped."""

        if playback_id is not None and playback_id != self._playback_id:
            self._stale_skipped += 1
            return {
                "applied": False,
                "reason": "playback_id_mismatch",
                "value": self._current_value,
                "frame_ms": None,
            }
        ms = self.frame_ms(frame_index, fps)
        if ms + 1e-9 < self._last_applied_ms:
            self._stale_skipped += 1
            return {
                "applied": False,
                "reason": "stale_frame",
                "value": self._current_value,
                "frame_ms": ms,
            }
        value = self.sample_at(ms)
        self._last_applied_ms = ms
        self._current_value = value
        self._applied_frames += 1
        return {
            "applied": True,
            "reason": "ok",
            "value": value,
            "frame_ms": ms,
        }

    def force_zero(self, *, at_ms: Optional[float] = None, reason: str = "break") -> None:
        """Immediate zero breakpoint (interrupt/revoke/unsupported/close)."""

        if at_ms is None:
            at_ms = max(self._last_applied_ms, 0.0)
        if not _is_finite_number(at_ms):
            raise LipTimelineError("invalid_query_ms")
        ms = max(0.0, float(at_ms))
        if ms > MAX_CLOCK_MS:
            raise LipTimelineError("invalid_query_ms")
        if not isinstance(reason, str):
            raise LipTimelineError("invalid_reason")
        self._forced_breaks.append(ms)
        self._last_applied_ms = max(self._last_applied_ms, ms)
        self._current_value = 0.0
        self._applied_frames += 0

    def reset_for_new_playback(self, fixture: Dict[str, object]) -> None:
        new = AvatarLipTimelineAdapter(fixture)
        self.__dict__.update(new.__dict__)


def resample_fixture_frames(
    fixture: Dict[str, object], *, fps: int = 30, max_frames: Optional[int] = None
) -> List[Dict[str, float]]:
    """Return absolute-position 30/60 fps frame samples from a static fixture."""

    if fps not in _ALLOWED_FPS:
        raise LipTimelineError("invalid_fps")
    validate_avatar_lip_fixture(fixture)
    duration = float(fixture.get("duration_ms", fixture["timeline"][-1]["ms"]))
    if not math.isfinite(duration) or duration < 0.0 or duration > MAX_CLOCK_MS:
        raise LipTimelineError("invalid_fixture_duration")
    count = int(math.floor(duration * fps / 1000.0 + 1e-9)) + 1
    if max_frames is not None:
        if not isinstance(max_frames, int) or isinstance(max_frames, bool) or max_frames <= 0:
            raise LipTimelineError("invalid_max_frames")
        count = min(count, max_frames)
    if count > MAX_FIXTURE_POINTS:
        raise LipTimelineError("fixture_too_long")
    out: List[Dict[str, float]] = []
    for idx in range(count):
        ms = frame_playback_ms(idx, fps)
        out.append({"frame_index": idx, "ms": round(ms, 6), "value": round(sample_fixture_at(fixture, ms), 6)})
    return out


__all__ = [
    "V08_TIMELINE_SCHEMA",
    "V08_FIXTURE_SCHEMA",
    "V08_METRICS_SCHEMA",
    "V08_VERSION",
    "LipTimelineError",
    "LipObserveResult",
    "LipSyncProcessor",
    "AvatarLipTimelineAdapter",
    "validate_avatar_lip_fixture",
    "sample_fixture_at",
    "frame_playback_ms",
    "resample_fixture_frames",
]
