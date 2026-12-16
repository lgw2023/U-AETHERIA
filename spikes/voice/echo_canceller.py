"""V07 bounded, causal, frame-streaming echo canceller/suppressor prototype.

The processor consumes only a 16 kHz mono PCM16LE microphone frame and a
time-aligned far-end render frame (or an explicit missing-reference marker).
It never receives synthetic channel parameters, near-end truth, labels, or
future samples. Processing is frame-causal at a fixed 10 ms block (160 frames):
future frames cannot affect earlier output frames.

Algorithm: overlap-save block frequency-domain adaptive filter
(FFT size 1024, 832 filter taps = 52 ms echo path span, frame hop 160 samples).
Each frequency bin is normalized by a smoothed power spectrum with a
block-mean power floor so colored speech, low-level onsets and level changes
remain stable while adapting quickly (two constrained iterative passes per
10 ms block at bounded step size). A hysteresis double-talk detector freezes
adaptation when residual energy jumps far above a slow echo-residual baseline
and exceeds the echo-estimate fraction, or after sustained convergence when it
exceeds a fraction of the echo estimate; it holds while near-end energy keeps
the residual elevated and releases only after the residual returns near the
echo-only baseline. Near-end speech is therefore passed through rather than
learned as echo. The output is the linear residual from native time-domain
reconstruction; no playing-period mute or VAD disabling is used. This is a
prototype, not a real device AEC. Channel parameters, reference/mic truth,
onset labels, transcript text and future samples are never inputs.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import struct
from typing import Dict, List, Optional, Sequence, Tuple

from voice_engine import PcmFormat

SAMPLE_RATE = 16000
FRAME_MS = 10
FRAME_FRAMES = SAMPLE_RATE * FRAME_MS // 1000  # 160
FRAME_BYTES = FRAME_FRAMES * 2
FFT_SIZE = 1024
FILTER_TAPS = 832  # 52 ms maximum modeled echo path (delay + tail/multipath)
MAX_SUPPORTED_ECHO_PATH_MS = FILTER_TAPS * 1000.0 / SAMPLE_RATE
STARTUP_BLOCKS = 12
STARTUP_PASSES = 5
STEADY_PASSES = 2
STEP_SIZE = 0.4
POWER_SMOOTHING = 0.5
POWER_FLOOR_FRACTION = 0.20
REGULARIZATION = 1e-3
CONVERGENCE_ERLE_DB = 10.0
CONVERGENCE_STREAK = 4
# Hysteresis double-talk detector (general energy/ratio/jump criteria only;
# no channel/delay/gain/label/file knowledge).
DTD_RATIO = 0.80
DTD_MIN_RESIDUAL_RMS = 0.012
DTD_JUMP_FACTOR = 8.0
DTD_JUMP_FLOOR_RMS = 0.012
DTD_RELEASE_RATIO = 0.50
DTD_RELEASE_JUMP_FACTOR = 2.0
DTD_HOLD_RELEASE_BLOCKS = 2
DTD_ARM_BLOCKS = 12
DTD_CONVERGED_TRIGGER_RATIO = 0.80
DTD_BASELINE_SMOOTHING = 0.85
_MIN_REFERENCE_ENERGY = 1e-10


class EchoProcessorError(RuntimeError):
    """Explicit sanitized V07 echo processor error."""

    def __init__(self, code: str, message: Optional[str] = None) -> None:
        self.code = code
        super().__init__(message or f"echo processor error: {code}")


@dataclass(frozen=True)
class EchoFrameResult:
    accepted: bool
    pcm: bytes
    mode: str  # disabled | active | missing_reference | stale_generation
    reason: Optional[str]
    frame_index: int
    frame_clock_frames: int
    generation: int
    adapted: bool = False
    frozen: bool = False
    near_end_suspected: bool = False
    reference_present: bool = True


class _FFTPlan:
    def __init__(self, n: int) -> None:
        self.n = n
        levels = n.bit_length() - 1
        rev = [0] * n
        for i in range(1, n):
            rev[i] = (rev[i >> 1] >> 1) | ((i & 1) << (levels - 1))
        self.rev = rev
        self.roots: List[Tuple[int, List[complex]]] = []
        length = 2
        while length <= n:
            angle = -2.0 * math.pi / length
            wlen = complex(math.cos(angle), math.sin(angle))
            roots = [1 + 0j] * (length // 2)
            for k in range(1, length // 2):
                roots[k] = roots[k - 1] * wlen
            self.roots.append((length, roots))
            length <<= 1

    def transform(self, values: List[complex], *, invert: bool = False) -> None:
        n = self.n
        rev = self.rev
        for i in range(n):
            j = rev[i]
            if i < j:
                values[i], values[j] = values[j], values[i]
        if not invert:
            for length, roots in self.roots:
                half = length >> 1
                for start in range(0, n, length):
                    for k in range(half):
                        u = values[start + k]
                        v = values[start + k + half] * roots[k]
                        values[start + k] = u + v
                        values[start + k + half] = u - v
        else:
            for length, roots in self.roots:
                half = length >> 1
                for start in range(0, n, length):
                    for k in range(half):
                        u = values[start + k]
                        v = values[start + k + half] * roots[k].conjugate()
                        values[start + k] = u + v
                        values[start + k + half] = u - v
            scale = 1.0 / n
            for i in range(n):
                values[i] *= scale


_PLAN = _FFTPlan(FFT_SIZE)


def _strict_int(value: object, name: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise EchoProcessorError(f"invalid_{name}")
    return value


def _decode_frame(pcm: object, name: str) -> List[float]:
    if not isinstance(pcm, (bytes, bytearray, memoryview)):
        raise EchoProcessorError(f"invalid_{name}_bytes")
    data = bytes(pcm)
    if len(data) != FRAME_BYTES:
        raise EchoProcessorError(f"{name}_size_mismatch")
    samples = struct.unpack("<%dh" % FRAME_FRAMES, data)
    return [sample / 32768.0 for sample in samples]


def _encode_frame(samples: Sequence[float]) -> bytes:
    pcm_values = []
    for value in samples:
        scaled = int(round(value * 32768.0))
        if scaled > 32767:
            scaled = 32767
        elif scaled < -32768:
            scaled = -32768
        pcm_values.append(scaled)
    return struct.pack("<%dh" % len(pcm_values), *pcm_values)


class DuplexEchoSuppressor:
    """Explicitly enabled 16 kHz frame-streaming duplex echo processor."""

    def __init__(self, *, enabled: bool = False) -> None:
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        self._enabled = enabled
        self._closed = False
        self._format = PcmFormat(sample_rate=SAMPLE_RATE)
        self._history: Optional[List[float]] = None
        self._h: Optional[List[float]] = None
        self._W: Optional[List[complex]] = None
        self._P: Optional[List[float]] = None
        self._snapshot: Optional[
            Tuple[List[float], List[complex], List[float], bool, int]
        ] = None
        self._converged = False
        self._converged_streak = 0
        self._jump_residual_ema = 0.0
        self._doubletalk_hold = False
        self._doubletalk_release_streak = 0
        self._frame_index = 0
        self._frame_clock_frames = 0
        self._generation = 1
        self._generation_frame_index = 0
        self._generation_frame_frames = 0
        self._adapted_blocks = 0
        self._active_blocks = 0
        self._frozen_blocks = 0
        self._bypass_frames = 0
        self._missing_reference_frames = 0
        self._stale_inputs_rejected = 0
        self._reset_count = 0
        self._undo_count = 0
        self._generation_count = 0
        if self._enabled:
            self._allocate()

    # ------------------------------------------------------------------ properties/helpers
    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def format(self) -> PcmFormat:
        return self._format

    @property
    def frame_frames(self) -> int:
        return FRAME_FRAMES

    @property
    def frame_bytes(self) -> int:
        return FRAME_BYTES

    @property
    def frame_clock_frames(self) -> int:
        return self._frame_clock_frames

    @property
    def frame_clock_ms(self) -> float:
        return self._frame_clock_frames * 1000.0 / SAMPLE_RATE

    @property
    def generation(self) -> int:
        return self._generation

    @property
    def buffers_allocated(self) -> bool:
        return self._h is not None

    def _allocate(self) -> None:
        if self._h is not None:
            return
        self._history = [0.0] * (FILTER_TAPS - 1)
        self._h = [0.0] * FILTER_TAPS
        self._W = [0j] * FFT_SIZE
        self._P = [0.0] * FFT_SIZE
        self._snapshot = None
        self._converged = False
        self._converged_streak = 0
        self._jump_residual_ema = 0.0
        self._doubletalk_hold = False
        self._doubletalk_release_streak = 0

    def _clear_state(self, *, reset_generation_clock: bool) -> None:
        self._history = None
        self._h = None
        self._W = None
        self._P = None
        self._snapshot = None
        self._converged = False
        self._converged_streak = 0
        self._jump_residual_ema = 0.0
        self._doubletalk_hold = False
        self._doubletalk_release_streak = 0
        self._active_blocks = 0
        if reset_generation_clock:
            self._generation_frame_index = 0
            self._generation_frame_frames = 0
        if self._enabled:
            self._allocate()

    def _new_pcm_result(
        self,
        *,
        accepted: bool,
        pcm: bytes,
        mode: str,
        reason: Optional[str],
        adapted: bool = False,
        frozen: bool = False,
        near_end_suspected: bool = False,
        reference_present: bool = True,
    ) -> EchoFrameResult:
        return EchoFrameResult(
            accepted=accepted,
            pcm=pcm,
            mode=mode,
            reason=reason,
            frame_index=self._frame_index - 1,
            frame_clock_frames=self._frame_clock_frames,
            generation=self._generation,
            adapted=adapted,
            frozen=frozen,
            near_end_suspected=near_end_suspected,
            reference_present=reference_present,
        )

    def _advance_clock(self) -> None:
        self._frame_clock_frames += FRAME_FRAMES
        self._generation_frame_frames += FRAME_FRAMES
        self._frame_index += 1
        self._generation_frame_index += 1

    # ------------------------------------------------------------------ public control
    def set_enabled(self, enabled: bool) -> None:
        if self._closed:
            raise EchoProcessorError("closed")
        if not isinstance(enabled, bool):
            raise TypeError("enabled must be a bool")
        if enabled == self._enabled:
            return
        self._enabled = enabled
        if enabled:
            self._allocate()
        else:
            self._clear_state(reset_generation_clock=False)

    def reset(self, *, reset_clock: bool = True) -> None:
        if self._closed:
            raise EchoProcessorError("closed")
        self._clear_state(reset_generation_clock=True)
        self._adapted_blocks = 0
        self._frozen_blocks = 0
        self._bypass_frames = 0
        self._missing_reference_frames = 0
        if reset_clock:
            self._frame_index = 0
            self._frame_clock_frames = 0
            self._generation_frame_index = 0
            self._generation_frame_frames = 0
        self._reset_count += 1

    def begin_generation(
        self, generation: int, *, preserve_echo_path: bool = False
    ) -> bool:
        """Start a new playback generation (strictly increasing integer >= 1).

        Stale-generation tagged inputs are rejected without state/clock changes.
        The per-generation clock resets; the global frame clock stays monotonic.
        ``preserve_echo_path=True`` retains the bounded past rendered-reference
        history and learned echo-path filter so an acoustic tail from the
        previous playback can still be cancelled (past rendered frames only,
        never unplayed queue/future frames), while detector state and undo
        snapshot are cleared. ``preserve_echo_path=False`` clears all echo
        state/tails as well.
        """

        if self._closed:
            raise EchoProcessorError("closed")
        if not isinstance(preserve_echo_path, bool):
            raise TypeError("preserve_echo_path must be a bool")
        gen = _strict_int(generation, "generation")
        if gen < 1:
            raise EchoProcessorError("invalid_generation")
        if gen < self._generation:
            raise EchoProcessorError("generation_not_monotonic")
        if gen == self._generation:
            return False
        if preserve_echo_path and self._history is not None and self._h is not None:
            self._snapshot = None
            self._converged = False
            self._converged_streak = 0
            self._jump_residual_ema = 0.0
            self._doubletalk_hold = False
            self._doubletalk_release_streak = 0
            self._active_blocks = 0
            self._generation_frame_index = 0
            self._generation_frame_frames = 0
        else:
            self._clear_state(reset_generation_clock=True)
        self._generation = gen
        self._generation_count += 1
        return True

    def undo_last_update(self) -> bool:
        if self._closed:
            raise EchoProcessorError("closed")
        if self._snapshot is None or self._h is None or self._W is None or self._P is None:
            return False
        h, W, P, converged, streak = self._snapshot
        self._h = list(h)
        self._W = list(W)
        self._P = list(P)
        self._converged = converged
        self._converged_streak = streak
        self._snapshot = None
        self._undo_count += 1
        return True

    def close(self) -> None:
        if self._closed:
            return
        self._enabled = False
        self._clear_state(reset_generation_clock=False)
        self._closed = True

    def __enter__(self) -> "DuplexEchoSuppressor":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    # ------------------------------------------------------------------ processing
    def process_frame(
        self,
        mic_pcm: bytes,
        reference_pcm: Optional[bytes] = None,
        *,
        reference_present: bool = True,
        generation: Optional[int] = None,
    ) -> EchoFrameResult:
        if self._closed:
            raise EchoProcessorError("closed")
        if not isinstance(reference_present, bool):
            raise EchoProcessorError("invalid_reference_present")
        mic_data = bytes(mic_pcm) if isinstance(mic_pcm, (bytes, bytearray, memoryview)) else None
        if mic_data is None:
            raise EchoProcessorError("invalid_mic_bytes")
        if len(mic_data) != FRAME_BYTES:
            raise EchoProcessorError("mic_size_mismatch")
        if generation is not None:
            requested_gen = _strict_int(generation, "generation")
            if requested_gen != self._generation:
                self._stale_inputs_rejected += 1
                return EchoFrameResult(
                    accepted=False,
                    pcm=b"",
                    mode="stale_generation",
                    reason="stale_generation",
                    frame_index=self._frame_index,
                    frame_clock_frames=self._frame_clock_frames,
                    generation=requested_gen,
                    reference_present=bool(reference_present),
                )
        missing_reference = (not reference_present) or (reference_pcm is None)
        ref_samples: Optional[List[float]] = None
        if not missing_reference:
            ref_samples = _decode_frame(reference_pcm, "reference")
        mic_samples = _decode_frame(mic_data, "mic")

        if not self._enabled:
            self._bypass_frames += 1
            self._advance_clock()
            return self._new_pcm_result(
                accepted=True,
                pcm=mic_data,
                mode="disabled",
                reason="disabled",
            )

        if self._history is None or self._h is None or self._W is None or self._P is None:
            self._allocate()

        if missing_reference:
            # Cannot estimate echo without a reference. Do not subtract stale
            # echo or adapt; advance reference history by silence for alignment
            # and bypass microphone unchanged so near-end is never lost.
            self._history = self._history[FRAME_FRAMES:] + [0.0] * FRAME_FRAMES
            self._missing_reference_frames += 1
            self._advance_clock()
            return self._new_pcm_result(
                accepted=True,
                pcm=mic_data,
                mode="missing_reference",
                reason="missing_reference",
                reference_present=False,
            )

        assert ref_samples is not None
        history = self._history
        h = self._h
        W = self._W
        P = self._P
        x_frame = history + ref_samples + [0.0] * (FFT_SIZE - (FILTER_TAPS - 1) - FRAME_FRAMES)
        X = list(x_frame)
        _PLAN.transform(X)
        Y = [X[i] * W[i] for i in range(FFT_SIZE)]
        _PLAN.transform(Y, invert=True)
        echo_est = [Y[FILTER_TAPS - 1 + j].real for j in range(FRAME_FRAMES)]
        error = [mic_samples[j] - echo_est[j] for j in range(FRAME_FRAMES)]

        mic_energy = sum(v * v for v in mic_samples)
        ref_energy = sum(v * v for v in ref_samples)
        echo_energy = sum(v * v for v in echo_est)
        error_energy = sum(v * v for v in error)
        if mic_energy > 1e-10:
            erle = 10.0 * math.log10((mic_energy + 1e-12) / (error_energy + 1e-12))
            if erle > CONVERGENCE_ERLE_DB:
                self._converged_streak += 1
            else:
                self._converged_streak = 0
            if self._converged_streak >= CONVERGENCE_STREAK:
                self._converged = True

        min_dtd_energy = DTD_MIN_RESIDUAL_RMS * DTD_MIN_RESIDUAL_RMS * FRAME_FRAMES
        jump_floor_energy = (
            DTD_JUMP_FLOOR_RMS * DTD_JUMP_FLOOR_RMS * FRAME_FRAMES
        )
        near_end_suspected = False
        if ref_energy > _MIN_REFERENCE_ENERGY:
            baseline = max(self._jump_residual_ema, jump_floor_energy)
            if self._doubletalk_hold:
                low_residual = (
                    error_energy <= DTD_RELEASE_RATIO * echo_energy
                    or error_energy <= DTD_RELEASE_JUMP_FACTOR * baseline
                )
                if low_residual:
                    self._doubletalk_release_streak += 1
                    if (
                        self._doubletalk_release_streak
                        >= DTD_HOLD_RELEASE_BLOCKS
                    ):
                        self._doubletalk_hold = False
                        self._doubletalk_release_streak = 0
                else:
                    self._doubletalk_release_streak = 0
                near_end_suspected = self._doubletalk_hold
            if not self._doubletalk_hold:
                if (
                    echo_energy > 1e-9
                    and error_energy > min_dtd_energy
                    and error_energy > DTD_RATIO * echo_energy
                ):
                    jump_trigger = bool(
                        self._active_blocks >= DTD_ARM_BLOCKS
                        and error_energy > DTD_JUMP_FACTOR * baseline
                    )
                    converged_trigger = bool(
                        self._converged
                        and error_energy
                        > DTD_CONVERGED_TRIGGER_RATIO * echo_energy
                    )
                    if jump_trigger or converged_trigger:
                        self._doubletalk_hold = True
                        self._doubletalk_release_streak = 0
                        near_end_suspected = True
            if not near_end_suspected:
                if self._jump_residual_ema > 0.0:
                    self._jump_residual_ema = (
                        DTD_BASELINE_SMOOTHING * self._jump_residual_ema
                        + (1.0 - DTD_BASELINE_SMOOTHING) * error_energy
                    )
                else:
                    self._jump_residual_ema = error_energy

        adapted = False
        frozen = False
        if ref_energy > _MIN_REFERENCE_ENERGY and not near_end_suspected:
            snapshot = (
                list(h),
                list(W),
                list(P),
                self._converged,
                self._converged_streak,
            )
            self._snapshot = snapshot
            for i in range(FFT_SIZE):
                power = X[i].real * X[i].real + X[i].imag * X[i].imag
                P[i] = POWER_SMOOTHING * P[i] + (1.0 - POWER_SMOOTHING) * power
            mean_power = sum(P) / FFT_SIZE
            power_floor = max(
                REGULARIZATION, POWER_FLOOR_FRACTION * mean_power
            )
            passes = (
                STARTUP_PASSES
                if self._active_blocks < STARTUP_BLOCKS
                else STEADY_PASSES
            )
            for _ in range(passes):
                ef = [0j] * FFT_SIZE
                for j in range(FRAME_FRAMES):
                    ef[FILTER_TAPS - 1 + j] = error[j]
                _PLAN.transform(ef)
                G = [
                    X[i].conjugate()
                    * ef[i]
                    / (max(P[i], power_floor) + REGULARIZATION)
                    for i in range(FFT_SIZE)
                ]
                _PLAN.transform(G, invert=True)
                for k in range(FILTER_TAPS):
                    h[k] += STEP_SIZE * G[k].real
                W_new = [0j] * FFT_SIZE
                for k in range(FILTER_TAPS):
                    W_new[k] = complex(h[k], 0.0)
                _PLAN.transform(W_new)
                W = W_new
                Y = [X[i] * W[i] for i in range(FFT_SIZE)]
                _PLAN.transform(Y, invert=True)
                echo_est = [Y[FILTER_TAPS - 1 + j].real for j in range(FRAME_FRAMES)]
                error = [mic_samples[j] - echo_est[j] for j in range(FRAME_FRAMES)]
            self._W = W
            self._adapted_blocks += 1
            self._active_blocks += 1
            adapted = True
        elif ref_energy > _MIN_REFERENCE_ENERGY:
            frozen = True
            self._frozen_blocks += 1

        # Advance bounded reference history by current reference block.
        self._history = history[FRAME_FRAMES:] + ref_samples
        output_pcm = _encode_frame(error)
        self._advance_clock()
        return self._new_pcm_result(
            accepted=True,
            pcm=output_pcm,
            mode="active",
            reason="frozen_double_talk" if frozen else None,
            adapted=adapted,
            frozen=frozen,
            near_end_suspected=near_end_suspected,
            reference_present=True,
        )

    # ------------------------------------------------------------------ diagnostics
    def diagnostics(self) -> Dict[str, object]:
        return {
            "enabled": self._enabled,
            "closed": self._closed,
            "sample_rate": SAMPLE_RATE,
            "frame_ms": FRAME_MS,
            "frame_frames": FRAME_FRAMES,
            "frame_bytes": FRAME_BYTES,
            "max_buffered_frames": FILTER_TAPS - 1,
            "filter_taps": FILTER_TAPS,
            "max_supported_echo_path_ms": round(MAX_SUPPORTED_ECHO_PATH_MS, 3),
            "frame_index": self._frame_index,
            "frame_clock_frames": self._frame_clock_frames,
            "frame_clock_ms": round(self.frame_clock_ms, 3),
            "generation": self._generation,
            "generation_frame_index": self._generation_frame_index,
            "generation_frame_clock_frames": self._generation_frame_frames,
            "history_frames": len(self._history) if self._history is not None else 0,
            "buffers_allocated": self.buffers_allocated,
            "adapted_blocks": self._adapted_blocks,
            "active_blocks": self._active_blocks,
            "frozen_blocks": self._frozen_blocks,
            "bypass_frames": self._bypass_frames,
            "missing_reference_frames": self._missing_reference_frames,
            "stale_inputs_rejected": self._stale_inputs_rejected,
            "reset_count": self._reset_count,
            "undo_count": self._undo_count,
            "undo_available": self._snapshot is not None,
            "generation_count": self._generation_count,
            "converged": self._converged,
            "doubletalk_hold": self._doubletalk_hold,
            "jump_residual_ema": round(self._jump_residual_ema, 8),
        }
