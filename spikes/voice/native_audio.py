"""V06 optional macOS native silent audio output for PlaybackEngine.

``MacOSNativeAudioOutput`` implements the existing V01/V02 ``AudioOutput``
boundary using a compiled Swift helper that runs AVFoundation ``AVAudioEngine``
in offline manual-rendering mode. It never opens a microphone, speaker, or any
audio hardware device; no network or third-party dependency is used. The
default pure-Python output (``DeterministicSilentSink``) is unchanged. Selecting
this backend is explicit: if the helper is missing or fails, construction or
rendering raises a sanitized ``NativeAudioError`` and never silently falls back
to the Python sink.

The Python side queues source PCM16LE fragments, builds each render tick's
input buffer (source frames first, then zero-filled underrun/interruption
silence), submits it to AVFoundation through a line-delimited JSON helper, and
derives consumed source blocks, receipts, and lip-sync energy from the frames
actually rendered by AVAudioEngine. The cumulative render clock counts all
rendered frames including silence, while per-playback-generation source frame
counts credit only source audio actually consumed. Helper pipe writes/reads use
non-blocking descriptors under one monotonic request deadline (bounded cleanup
on failure); large advances are capped by max_advance_ms and rendered in
bounded chunks without allocating full-advance silence. Native
AVAudioEngine.manualRenderingSampleTime before/after values are checked for
continuity and frame increments on every render (no hardware clock).
"""

from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
import select
import struct
import subprocess
import sys
import time
from typing import Callable, Deque, Dict, List, Optional, Tuple

from voice_engine import (
    AudioOutput,
    ConsumedAudio,
    EngineError,
    PcmFormat,
)

DEFAULT_BUILD_DIR = Path(__file__).resolve().parent / ".build_v06"
DEFAULT_HELPER_PATH = DEFAULT_BUILD_DIR / "macos_audio_renderer"
NATIVE_HELPER_PROTOCOL = "v06-jsonl-1"
NATIVE_ENGINE_NAME = "AVAudioEngine"
NATIVE_MANUAL_RENDERING_MODE = "offline"
DEFAULT_MAX_RENDER_FRAMES = 4096
DEFAULT_MAX_ADVANCE_MS = 60_000
DEFAULT_MAX_BUFFERED_BYTES = 4 * 1024 * 1024
DEFAULT_MAX_PENDING_CHUNKS = 4096
DEFAULT_HELPER_TIMEOUT_SECONDS = 5.0
DEFAULT_WAVEFORM_TOLERANCE_LSB = 2
_MAX_HELPER_RESPONSE_BYTES = 16 * 1024 * 1024

_SAFE_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


class NativeAudioError(EngineError):
    """Explicit sanitized native audio backend failure (no silent fallback)."""

    def __init__(self, code: str, message: Optional[str] = None) -> None:
        self.code = code if _SAFE_CODE_RE.fullmatch(str(code)) else "native_error"
        # Keep the message free of helper stderr/raw exception details.
        super().__init__(message or f"native audio backend failed: {self.code}")


class NativeAudioUnavailableError(NativeAudioError):
    """Native helper unavailable (unsupported platform or uncompiled helper)."""


class NativeAudioLimitError(NativeAudioError):
    """Native output queue or render limit exceeded."""


def _safe_helper_code(value: object, default: str) -> str:
    if isinstance(value, str) and _SAFE_CODE_RE.fullmatch(value):
        return value
    return default


def _strict_int(value: object) -> Optional[int]:
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return None


def _strict_nonneg_int(value: object) -> Optional[int]:
    parsed = _strict_int(value)
    if parsed is None or parsed < 0:
        return None
    return parsed


def _max_abs_pcm_error(expected: bytes, rendered: bytes) -> int:
    if len(expected) != len(rendered) or len(expected) % 2 != 0:
        raise NativeAudioError(
            "native_frame_mismatch", "native rendered PCM length mismatch"
        )
    frames = len(expected) // 2
    if frames == 0:
        return 0
    expected_samples = struct.unpack("<%dh" % frames, expected)
    rendered_samples = struct.unpack("<%dh" % frames, rendered)
    return max(abs(a - b) for a, b in zip(expected_samples, rendered_samples))


@dataclass(frozen=True)
class NativeRenderedChunk:
    """One validated actual native-rendered chunk (source + silence fill).

    Emitted through the optional ``rendered_observer`` after the native
    renderOffline call and waveform/sample-time validation succeeded. ``pcm``
    is the complete rendered PCM16LE block including underrun/pause silence,
    aligned to ``sample_time_before``..``sample_time_after``. It is never
    built from queued/unplayed source audio. The value is read-only for the
    observer; callbacks must be synchronous/read-only and must not re-enter
    the sink (no enqueue/advance/pause/resume/flush/close from the callback).
    """

    pcm: bytes
    frames: int
    sample_time_before: int
    sample_time_after: int
    source_frames: int
    playback_id: Optional[int]
    seq: Optional[int]


class _NativeRendererBridge:
    """Persistent JSON-lines client for the compiled Swift offline helper."""

    def __init__(
        self,
        helper_path: Path,
        *,
        sample_rate: int,
        max_frames: int,
        timeout_seconds: float,
    ) -> None:
        self._helper_path = helper_path
        self._sample_rate = sample_rate
        self._max_frames = max_frames
        self._timeout = timeout_seconds
        self._process: Optional[subprocess.Popen[bytes]] = None
        self._read_buffer = bytearray()
        self._next_request_id = 1
        self._started = False
        self._exited = False
        self._exit_code: Optional[int] = None
        self._shutdown_acknowledged = False
        self._pipes_closed = False
        self._cleanup_errors = 0
        self._aborted = False
        self._info: Dict[str, object] = {}

    @property
    def pid(self) -> Optional[int]:
        return self._process.pid if self._process is not None else None

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    @property
    def info(self) -> Dict[str, object]:
        return dict(self._info)

    def start(self) -> None:
        if sys.platform != "darwin":
            raise NativeAudioUnavailableError(
                "native_unavailable",
                "macOS native audio backend requires macOS/darwin; no fallback",
            )
        if not self._helper_path.is_file() or not os.access(self._helper_path, os.X_OK):
            raise NativeAudioUnavailableError(
                "native_unavailable",
                "native helper not built or not executable; "
                "run python3 spikes/voice/build_native_audio.py; no fallback",
            )
        try:
            self._process = subprocess.Popen(
                [str(self._helper_path)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
                close_fds=True,
            )
        except OSError:
            self._process = None
            raise NativeAudioUnavailableError(
                "native_unavailable", "failed to start native audio helper; no fallback"
            ) from None
        self._started = True
        try:
            os.set_blocking(self._process.stdin.fileno(), False)
            os.set_blocking(self._process.stdout.fileno(), False)
        except (OSError, AttributeError):
            self.abort()
            raise NativeAudioError(
                "native_init_failed", "failed to configure non-blocking helper pipes"
            ) from None
        try:
            response = self._request(
                {
                    "op": "init",
                    "sampleRate": float(self._sample_rate),
                    "maxFrames": int(self._max_frames),
                },
                timeout=self._timeout,
            )
        except NativeAudioError:
            self.abort()
            raise
        if response.get("ok") is not True:
            code = _safe_helper_code(response.get("error"), "native_init_failed")
            self.abort()
            raise NativeAudioError(
                "native_init_failed", f"native helper init failed: {code}"
            )
        engine = response.get("engine")
        mode = response.get("manualRenderingMode")
        channels = _strict_int(response.get("channels"))
        max_frames = _strict_int(response.get("maxFrames"))
        sample_rate = response.get("sampleRate")
        if (
            engine != NATIVE_ENGINE_NAME
            or mode != NATIVE_MANUAL_RENDERING_MODE
            or channels != 1
            or max_frames != self._max_frames
            or not isinstance(sample_rate, (int, float))
            or isinstance(sample_rate, bool)
            or float(sample_rate) != float(self._sample_rate)
        ):
            self.abort()
            raise NativeAudioError(
                "native_protocol_error", "native helper init metadata invalid"
            )
        self._info = {
            "protocol": NATIVE_HELPER_PROTOCOL,
            "engine": NATIVE_ENGINE_NAME,
            "manual_rendering_mode": NATIVE_MANUAL_RENDERING_MODE,
            "sample_rate": self._sample_rate,
            "channels": 1,
            "max_frames": self._max_frames,
            "device_io": "none (offline manual rendering)",
        }

    def _write_all_until(self, payload: bytes, deadline: float) -> None:
        if self._process is None or self._process.stdin is None:
            raise NativeAudioError("native_helper_exited", "native helper is not running")
        view = memoryview(payload)
        fd = self._process.stdin.fileno()
        while view:
            if self._process.poll() is not None:
                self._mark_exited()
                raise NativeAudioError(
                    "native_helper_exited", "native helper exited unexpectedly"
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise NativeAudioError(
                    "native_helper_timeout",
                    "native helper timed out during request write",
                )
            try:
                _, ready, _ = select.select([], [fd], [], remaining)
            except (OSError, ValueError):
                self._mark_exited()
                raise NativeAudioError(
                    "native_helper_exited", "native helper pipe unavailable"
                ) from None
            if not ready:
                raise NativeAudioError(
                    "native_helper_timeout",
                    "native helper timed out during request write",
                )
            try:
                written = os.write(fd, view)
            except BlockingIOError:
                continue
            except (BrokenPipeError, OSError):
                self._mark_exited()
                raise NativeAudioError(
                    "native_helper_exited", "native helper pipe closed"
                ) from None
            if written <= 0:
                self._mark_exited()
                raise NativeAudioError(
                    "native_helper_exited", "native helper pipe closed"
                )
            view = view[written:]

    def _read_response(self, deadline: float) -> Dict[str, object]:
        if self._process is None or self._process.stdout is None:
            raise NativeAudioError("native_helper_exited", "native helper is not running")
        fd = self._process.stdout.fileno()
        while b"\n" not in self._read_buffer:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise NativeAudioError(
                    "native_helper_timeout", "native helper timed out during response read"
                )
            try:
                ready, _, _ = select.select([fd], [], [], remaining)
            except (OSError, ValueError):
                self._mark_exited()
                raise NativeAudioError(
                    "native_helper_exited", "native helper pipe unavailable"
                ) from None
            if not ready:
                raise NativeAudioError(
                    "native_helper_timeout", "native helper timed out during response read"
                )
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                continue
            except OSError:
                self._mark_exited()
                raise NativeAudioError(
                    "native_helper_exited", "native helper read failed"
                ) from None
            if not chunk:
                self._mark_exited()
                raise NativeAudioError(
                    "native_helper_exited", "native helper exited unexpectedly"
                )
            self._read_buffer.extend(chunk)
            if len(self._read_buffer) > _MAX_HELPER_RESPONSE_BYTES:
                raise NativeAudioError(
                    "native_response_too_large", "native helper response too large"
                )
        newline_index = self._read_buffer.index(b"\n")
        line = bytes(self._read_buffer[:newline_index])
        del self._read_buffer[: newline_index + 1]
        try:
            decoded = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise NativeAudioError(
                "native_protocol_error", "native helper response is not valid JSON"
            ) from None
        if not isinstance(decoded, dict):
            raise NativeAudioError(
                "native_protocol_error", "native helper response is not an object"
            )
        return decoded

    def _request(
        self, payload: Dict[str, object], *, timeout: float
    ) -> Dict[str, object]:
        if self._process is None:
            raise NativeAudioError("native_helper_exited", "native helper is not running")
        if self._process.poll() is not None:
            self._mark_exited()
            raise NativeAudioError(
                "native_helper_exited", "native helper exited unexpectedly"
            )
        if not math.isfinite(float(timeout)) or float(timeout) <= 0:
            raise NativeAudioError(
                "native_protocol_error", "native request timeout must be positive"
            )
        deadline = time.monotonic() + float(timeout)
        message = (
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            + b"\n"
        )
        # One monotonic deadline covers both non-blocking write and response read.
        self._write_all_until(message, deadline)
        return self._read_response(deadline)

    def render(self, frames: int, pcm16: bytes) -> Dict[str, object]:
        request_id = self._next_request_id
        self._next_request_id += 1
        response = self._request(
            {
                "op": "render",
                "requestId": request_id,
                "frames": int(frames),
                "pcm": base64.b64encode(pcm16).decode("ascii"),
            },
            timeout=self._timeout,
        )
        if _strict_int(response.get("requestId")) != request_id:
            raise NativeAudioError(
                "native_protocol_error", "native helper response requestId mismatch"
            )
        if response.get("ok") is not True:
            code = _safe_helper_code(response.get("error"), "native_render_failed")
            if code == "native_sample_time_mismatch":
                raise NativeAudioError(
                    "native_sample_time_mismatch",
                    "native manual rendering sample time mismatch",
                )
            raise NativeAudioError(
                "native_render_failed", f"native helper render failed: {code}"
            )
        return response

    def _mark_exited(self) -> None:
        if self._process is not None:
            try:
                self._exit_code = self._process.poll()
            except Exception:
                self._exit_code = None
            if self._exit_code is not None:
                self._exited = True

    def _close_pipes(self) -> None:
        if self._pipes_closed:
            return
        self._pipes_closed = True
        if self._process is not None:
            for stream in (self._process.stdin, self._process.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        self._cleanup_errors += 1

    def abort(self) -> None:
        """Kill/reap the helper immediately; idempotent and never raises."""
        self._aborted = True
        process = self._process
        if process is None:
            if self._started:
                self._exited = True
            self._close_pipes()
            return
        try:
            if process.poll() is None:
                try:
                    process.terminate()
                except OSError:
                    self._cleanup_errors += 1
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    try:
                        process.kill()
                    except OSError:
                        self._cleanup_errors += 1
                    try:
                        process.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        self._cleanup_errors += 1
        except Exception:
            self._cleanup_errors += 1
        try:
            self._exit_code = process.poll()
        except Exception:
            self._exit_code = None
        if self._exit_code is not None:
            self._exited = True
        self._close_pipes()

    def shutdown(self, *, timeout: Optional[float] = None) -> None:
        """Graceful shutdown, then terminate/kill if needed; idempotent."""
        process = self._process
        if process is None:
            self._close_pipes()
            return
        if process.poll() is None:
            request_ok = False
            try:
                shutdown_timeout = (
                    min(self._timeout, 1.0) if timeout is None else float(timeout)
                )
                response = self._request(
                    {"op": "shutdown"},
                    timeout=shutdown_timeout,
                )
                self._shutdown_acknowledged = response.get("ok") is True
                request_ok = True
            except Exception:
                self._cleanup_errors += 1
            if request_ok:
                try:
                    process.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    try:
                        process.terminate()
                    except OSError:
                        self._cleanup_errors += 1
                    try:
                        process.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        try:
                            process.kill()
                        except OSError:
                            self._cleanup_errors += 1
                        try:
                            process.wait(timeout=0.5)
                        except subprocess.TimeoutExpired:
                            self._cleanup_errors += 1
            else:
                try:
                    process.terminate()
                except OSError:
                    self._cleanup_errors += 1
                try:
                    process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    try:
                        process.kill()
                    except OSError:
                        self._cleanup_errors += 1
                    try:
                        process.wait(timeout=0.5)
                    except subprocess.TimeoutExpired:
                        self._cleanup_errors += 1
        try:
            self._exit_code = process.poll()
        except Exception:
            self._exit_code = None
        if self._exit_code is not None:
            self._exited = True
        self._close_pipes()

    def cleanup_metrics(self) -> Dict[str, object]:
        return {
            "helper_started": bool(self._started),
            "helper_exited": bool(self._exited),
            "helper_exit_code": self._exit_code,
            "shutdown_acknowledged": bool(self._shutdown_acknowledged),
            "pipes_closed": bool(self._pipes_closed),
            "cleanup_errors": int(self._cleanup_errors),
            "aborted": bool(self._aborted),
        }


class _QueuedChunk:
    __slots__ = ("playback_id", "seq", "data")

    def __init__(self, playback_id: int, seq: int, data: bytes) -> None:
        self.playback_id = playback_id
        self.seq = seq
        self.data = bytearray(data)


class MacOSNativeAudioOutput(AudioOutput):
    """Opt-in macOS AVFoundation offline-rendering AudioOutput.

    Explicit selection only: construct this sink and pass it to
    ``PlaybackEngine``. Missing helper/platform raises
    ``NativeAudioUnavailableError``; runtime helper failures raise
    ``NativeAudioError`` and never fall back to ``DeterministicSilentSink``.
    No audio hardware device is opened.

    Optional ``rendered_observer`` is a synchronous read-only callback that
    receives each validated full rendered chunk; it must not call sink methods
    or re-enter the sink. When it is ``None`` (the default), complete per-chunk
    rendered PCM is not collected at all, preserving the original V06 memory
    behavior (long advances never retain all fill silence in memory).
    """

    def __init__(
        self,
        pcm_format: Optional[PcmFormat] = None,
        *,
        helper_path: Optional[str | os.PathLike[str]] = None,
        max_buffered_bytes: int = DEFAULT_MAX_BUFFERED_BYTES,
        max_pending_chunks: int = DEFAULT_MAX_PENDING_CHUNKS,
        max_render_frames: int = DEFAULT_MAX_RENDER_FRAMES,
        max_advance_ms: int = DEFAULT_MAX_ADVANCE_MS,
        helper_timeout_seconds: float = DEFAULT_HELPER_TIMEOUT_SECONDS,
        waveform_tolerance_lsb: int = DEFAULT_WAVEFORM_TOLERANCE_LSB,
        rendered_observer: Optional[Callable[[NativeRenderedChunk], None]] = None,
    ) -> None:
        if pcm_format is not None and not isinstance(pcm_format, PcmFormat):
            raise TypeError("pcm_format must be a PcmFormat or None")
        self._format = pcm_format or PcmFormat()
        for name, value in (
            ("max_buffered_bytes", max_buffered_bytes),
            ("max_pending_chunks", max_pending_chunks),
            ("max_render_frames", max_render_frames),
            ("max_advance_ms", max_advance_ms),
        ):
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if max_render_frames > 65536:
            raise ValueError("max_render_frames must be <= 65536")
        if not isinstance(waveform_tolerance_lsb, int) or isinstance(
            waveform_tolerance_lsb, bool
        ) or waveform_tolerance_lsb < 0:
            raise ValueError("waveform_tolerance_lsb must be a non-negative integer")
        if not isinstance(helper_timeout_seconds, (int, float)) or isinstance(
            helper_timeout_seconds, bool
        ):
            raise ValueError("helper_timeout_seconds must be positive finite")
        if not math.isfinite(float(helper_timeout_seconds)) or helper_timeout_seconds <= 0:
            raise ValueError("helper_timeout_seconds must be positive finite")
        if rendered_observer is not None and not callable(rendered_observer):
            raise TypeError("rendered_observer must be callable or None")

        self._max_buffered_bytes = max_buffered_bytes
        self._waveform_tolerance_lsb = waveform_tolerance_lsb
        self._rendered_observer = rendered_observer
        self._max_pending_chunks = max_pending_chunks
        self._max_render_frames = max_render_frames
        self._max_advance_ms = max_advance_ms
        helper = Path(helper_path) if helper_path is not None else DEFAULT_HELPER_PATH
        self._queue: Deque[_QueuedChunk] = deque()
        self._queued_bytes = 0
        self._queued_chunks = 0
        self._closed = False
        self._failed_code: Optional[str] = None
        self._paused = False
        self._discarded_bytes_total = 0
        self._rendered_frames_total = 0
        self._native_render_calls = 0
        self._source_frames_total = 0
        self._source_frames_by_playback: Dict[int, int] = {}
        self._source_bytes_by_playback: Dict[int, int] = {}
        self._underrun_silence_frames_total = 0
        self._paused_silence_frames_total = 0
        self._native_non_silent_frames_total = 0
        self._native_peak_max = 0.0
        self._native_rms_square_sum = 0.0
        self._native_max_abs_waveform_error_lsb = 0
        self._native_sample_time_last_before: Optional[int] = None
        self._native_sample_time_last_after: Optional[int] = None
        self._native_sample_time_tick_start: Optional[int] = None
        self._native_sample_time_tick_end: Optional[int] = None
        self._native_sample_time_continuous = True
        self._native_sample_time_mismatch_count = 0

        self._bridge = _NativeRendererBridge(
            helper,
            sample_rate=self._format.sample_rate,
            max_frames=self._max_render_frames,
            timeout_seconds=float(helper_timeout_seconds),
        )
        try:
            self._bridge.start()
        except NativeAudioError:
            self._bridge.abort()
            raise
        self._native_info = self._bridge.info

    # ------------------------------------------------------------------ properties
    @property
    def format(self) -> PcmFormat:
        return self._format

    @property
    def now_ms(self) -> int:
        return (self._rendered_frames_total * 1000) // self._format.sample_rate

    @property
    def render_clock_ms(self) -> int:
        return self.now_ms

    @property
    def rendered_frames_total(self) -> int:
        return self._rendered_frames_total

    @property
    def source_frames_consumed_total(self) -> int:
        return self._source_frames_total

    @property
    def source_frames_by_playback_id(self) -> Dict[int, int]:
        return dict(self._source_frames_by_playback)

    @property
    def underrun_silence_frames_total(self) -> int:
        return self._underrun_silence_frames_total

    @property
    def paused_silence_frames_total(self) -> int:
        return self._paused_silence_frames_total

    @property
    def silence_fill_frames_total(self) -> int:
        return (
            self._underrun_silence_frames_total + self._paused_silence_frames_total
        )

    @property
    def discarded_bytes_total(self) -> int:
        return self._discarded_bytes_total

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def closed(self) -> bool:
        return self._closed

    @property
    def failed_code(self) -> Optional[str]:
        return self._failed_code

    @property
    def native_info(self) -> Dict[str, object]:
        return dict(self._native_info)

    # ------------------------------------------------------------------ helpers
    def _raise_native_error(
        self, code: str, message: Optional[str] = None
    ) -> None:
        raise NativeAudioError(code, message)

    def _ensure_usable(self) -> None:
        if self._closed:
            raise EngineError("audio output is closed")
        if self._failed_code is not None:
            raise NativeAudioError(
                self._failed_code,
                f"native audio backend failed: {self._failed_code}",
            )

    def _fail_native(self, code: str, message: Optional[str] = None) -> NativeAudioError:
        if self._failed_code is None:
            self._failed_code = _safe_helper_code(code, "native_error")
            if self._failed_code == "native_sample_time_mismatch":
                self._native_sample_time_continuous = False
                self._native_sample_time_mismatch_count += 1
        self._bridge.abort()
        return NativeAudioError(
            self._failed_code, message or f"native audio backend failed: {self._failed_code}"
        )

    def _coalesce_front(self) -> None:
        while len(self._queue) > 1:
            first = self._queue[0]
            second = self._queue[1]
            if (
                first.playback_id != second.playback_id
                or first.seq != second.seq
            ):
                break
            first.data.extend(second.data)
            del self._queue[1]
            self._queued_chunks -= 1

    def _emit_rendered_chunks(
        self, chunks: List[NativeRenderedChunk]
    ) -> None:
        observer = self._rendered_observer
        if observer is None:
            return
        try:
            for chunk in chunks:
                observer(chunk)
        except Exception:
            raise self._fail_native(
                "native_render_observer_failed",
                "native rendered chunk observer failed",
            ) from None

    # ------------------------------------------------------------------ AudioOutput API
    def enqueue(self, playback_id: int, seq: int, pcm: bytes) -> None:
        self._ensure_usable()
        if (
            not isinstance(playback_id, int)
            or isinstance(playback_id, bool)
            or not isinstance(seq, int)
            or isinstance(seq, bool)
        ):
            raise ValueError("playback_id and seq must be integers")
        if not isinstance(pcm, (bytes, bytearray, memoryview)):
            raise TypeError("pcm must be bytes-like")
        data = bytes(pcm)
        if not data:
            return
        if self._queued_bytes + len(data) > self._max_buffered_bytes:
            raise NativeAudioLimitError(
                "native_limit_exceeded", "native audio output queue byte limit exceeded"
            )
        if self._queued_chunks + 1 > self._max_pending_chunks:
            raise NativeAudioLimitError(
                "native_limit_exceeded", "native audio output pending chunk limit exceeded"
            )
        self._queue.append(_QueuedChunk(playback_id, seq, data))
        self._queued_bytes += len(data)
        self._queued_chunks += 1

    def advance(self, ms: int) -> List[ConsumedAudio]:
        self._ensure_usable()
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        if ms == 0:
            return []
        if ms > self._max_advance_ms:
            raise NativeAudioLimitError(
                "native_limit_exceeded", "native advance ms limit exceeded"
            )
        fmt = self._format
        requested_frames = fmt.frames_for_ms(ms)
        if requested_frames <= 0:
            return []
        start_clock_ms = self.now_ms
        start_rendered_frames = self._rendered_frames_total
        frame_size = fmt.frame_size
        head: Optional[_QueuedChunk] = None
        source_frames_for_tick = 0
        if not self._paused and self._queue:
            self._coalesce_front()
            head = self._queue[0]
            available_frames = len(head.data) // frame_size
            if available_frames > 0:
                source_frames_for_tick = min(requested_frames, available_frames)
        fill_frames = requested_frames - source_frames_for_tick

        # Render in bounded chunks; build each chunk's source+silence input
        # only for that chunk (never allocate the full advance's silence).
        rendered_source_parts: List[bytes] = []
        source_cursor_bytes = 0
        offset_frames = 0
        local_max_error = 0
        local_non_silent = 0
        local_peak = 0.0
        local_rms_square_sum = 0.0
        local_rendered_frames = 0
        local_native_calls = 0
        local_last_before: Optional[int] = None
        local_last_after: Optional[int] = None
        local_rendered_chunks: Optional[List[NativeRenderedChunk]] = (
            [] if self._rendered_observer is not None else None
        )
        try:
            while offset_frames < requested_frames:
                chunk_frames = min(
                    self._max_render_frames, requested_frames - offset_frames
                )
                source_in_chunk = min(
                    chunk_frames,
                    max(0, source_frames_for_tick - offset_frames),
                )
                if source_in_chunk > 0:
                    if head is None:
                        raise NativeAudioError(
                            "native_protocol_error", "native source queue inconsistency"
                        )
                    start_byte = source_cursor_bytes
                    end_byte = start_byte + source_in_chunk * frame_size
                    source_chunk = bytes(head.data[start_byte:end_byte])
                    source_cursor_bytes = end_byte
                else:
                    source_chunk = b""
                fill_in_chunk = chunk_frames - source_in_chunk
                if fill_in_chunk > 0:
                    chunk_input = source_chunk + (b"\x00\x00" * fill_in_chunk)
                else:
                    chunk_input = source_chunk
                response = self._bridge.render(chunk_frames, chunk_input)
                if (
                    response.get("engine") != NATIVE_ENGINE_NAME
                    or response.get("manualRenderingMode") != NATIVE_MANUAL_RENDERING_MODE
                ):
                    raise NativeAudioError(
                        "native_protocol_error",
                        "native helper render metadata invalid",
                    )
                status = _strict_int(response.get("status"))
                if status != 0:
                    raise NativeAudioError(
                        "native_render_failed", "native manual rendering status not success"
                    )
                rendered_frames = _strict_int(response.get("renderedFrames"))
                if rendered_frames != chunk_frames:
                    raise NativeAudioError(
                        "native_frame_mismatch", "native rendered frame count mismatch"
                    )
                requested_echo = response.get("requestedFrames")
                if requested_echo is not None and _strict_int(requested_echo) != chunk_frames:
                    raise NativeAudioError(
                        "native_frame_mismatch", "native requested frame echo mismatch"
                    )
                rendered_b64 = response.get("pcm")
                if not isinstance(rendered_b64, str):
                    raise NativeAudioError(
                        "native_protocol_error", "native rendered PCM missing"
                    )
                try:
                    rendered_pcm = base64.b64decode(rendered_b64, validate=True)
                except Exception:
                    raise NativeAudioError(
                        "native_protocol_error", "native rendered PCM invalid base64"
                    ) from None
                if len(rendered_pcm) != chunk_frames * frame_size:
                    raise NativeAudioError(
                        "native_frame_mismatch", "native rendered PCM length mismatch"
                    )
                rms = response.get("rms")
                peak = response.get("peak")
                non_silent = _strict_nonneg_int(response.get("nonSilentFrames"))
                if (
                    not isinstance(rms, (int, float))
                    or isinstance(rms, bool)
                    or not math.isfinite(float(rms))
                    or float(rms) < 0
                    or not isinstance(peak, (int, float))
                    or isinstance(peak, bool)
                    or not math.isfinite(float(peak))
                    or float(peak) < 0
                    or non_silent is None
                    or non_silent > chunk_frames
                ):
                    raise NativeAudioError(
                        "native_protocol_error", "native waveform statistics invalid"
                    )
                max_error = _max_abs_pcm_error(chunk_input, rendered_pcm)
                if max_error > self._waveform_tolerance_lsb:
                    raise NativeAudioError(
                        "native_waveform_mismatch",
                        "native rendered PCM does not match submitted PCM",
                    )
                sample_before = _strict_nonneg_int(
                    response.get("sampleTimeBefore")
                )
                sample_after = _strict_nonneg_int(response.get("sampleTimeAfter"))
                if sample_before is None or sample_after is None:
                    raise NativeAudioError(
                        "native_protocol_error",
                        "native manual rendering sample time fields invalid",
                    )
                local_last_before = sample_before
                local_last_after = sample_after
                expected_before = start_rendered_frames + local_rendered_frames
                if (
                    sample_before != expected_before
                    or sample_after - sample_before != chunk_frames
                    or sample_after != expected_before + chunk_frames
                ):
                    self._native_sample_time_last_before = sample_before
                    self._native_sample_time_last_after = sample_after
                    raise NativeAudioError(
                        "native_sample_time_mismatch",
                        "native manual rendering sample time mismatch",
                    )
                if local_rendered_chunks is not None:
                    local_rendered_chunks.append(
                        NativeRenderedChunk(
                            pcm=rendered_pcm,
                            frames=chunk_frames,
                            sample_time_before=sample_before,
                            sample_time_after=sample_after,
                            source_frames=source_in_chunk,
                            playback_id=(
                                head.playback_id
                                if source_in_chunk > 0 and head is not None
                                else None
                            ),
                            seq=(
                                head.seq
                                if source_in_chunk > 0 and head is not None
                                else None
                            ),
                        )
                    )
                if source_in_chunk > 0:
                    rendered_source_parts.append(
                        rendered_pcm[: source_in_chunk * frame_size]
                    )
                local_max_error = max(local_max_error, max_error)
                local_non_silent += non_silent
                local_peak = max(local_peak, float(peak))
                local_rms_square_sum += float(rms) * float(rms) * chunk_frames
                local_rendered_frames += chunk_frames
                local_native_calls += 1
                offset_frames += chunk_frames
        except NativeAudioError as exc:
            raise self._fail_native(exc.code, str(exc)) from None
        except Exception:
            raise self._fail_native(
                "native_render_failed", "native rendering failed"
            ) from None

        # Commit actual rendered frames and validated source consumption only
        # after every chunk in this advance succeeded.
        self._rendered_frames_total += local_rendered_frames
        self._native_render_calls += local_native_calls
        self._native_non_silent_frames_total += local_non_silent
        self._native_peak_max = max(self._native_peak_max, local_peak)
        self._native_rms_square_sum += local_rms_square_sum
        self._native_max_abs_waveform_error_lsb = max(
            self._native_max_abs_waveform_error_lsb, local_max_error
        )
        self._native_sample_time_last_before = local_last_before
        self._native_sample_time_last_after = local_last_after
        self._native_sample_time_tick_start = start_rendered_frames
        self._native_sample_time_tick_end = self._rendered_frames_total
        if local_rendered_chunks is not None:
            self._emit_rendered_chunks(local_rendered_chunks)
        if self._paused:
            self._paused_silence_frames_total += requested_frames
            return []
        self._underrun_silence_frames_total += fill_frames
        if source_frames_for_tick <= 0 or head is None:
            return []
        take_bytes = source_frames_for_tick * frame_size
        if take_bytes >= len(head.data):
            consumed_key = (head.playback_id, head.seq)
            self._queued_bytes -= len(head.data)
            self._queued_chunks -= 1
            self._queue.popleft()
        else:
            consumed_key = (head.playback_id, head.seq)
            del head.data[:take_bytes]
            self._queued_bytes -= take_bytes
        playback_id, seq = consumed_key
        self._source_frames_total += source_frames_for_tick
        self._source_frames_by_playback[playback_id] = (
            self._source_frames_by_playback.get(playback_id, 0)
            + source_frames_for_tick
        )
        self._source_bytes_by_playback[playback_id] = (
            self._source_bytes_by_playback.get(playback_id, 0) + take_bytes
        )
        consumed_pcm = b"".join(rendered_source_parts)
        if len(consumed_pcm) != take_bytes:
            raise self._fail_native(
                "native_frame_mismatch", "native source PCM length mismatch"
            )
        return [
            ConsumedAudio(
                playback_id=playback_id,
                seq=seq,
                pcm=consumed_pcm,
                frames=source_frames_for_tick,
                clock_start_ms=start_clock_ms,
                clock_end_ms=self.now_ms,
            )
        ]

    def flush(self) -> int:
        discarded = self._queued_bytes
        self._queue.clear()
        self._queued_bytes = 0
        self._queued_chunks = 0
        self._discarded_bytes_total += discarded
        return discarded

    def pending_bytes(
        self, playback_id: Optional[int] = None, seq: Optional[int] = None
    ) -> int:
        total = 0
        for item in self._queue:
            if playback_id is not None and item.playback_id != playback_id:
                continue
            if seq is not None and item.seq != seq:
                continue
            total += len(item.data)
        return total

    def pause(self) -> None:
        """Simulate output interruption: render native silence, keep source queued."""
        self._ensure_usable()
        self._paused = True

    def resume(self) -> None:
        self._ensure_usable()
        self._paused = False

    def close(self) -> None:
        if self._closed:
            return
        self.flush()
        self._closed = True
        self._bridge.shutdown()

    # ------------------------------------------------------------------ diagnostics / cleanup
    def native_metrics(self) -> Dict[str, object]:
        sample_rate = self._format.sample_rate
        aggregate_rms = (
            math.sqrt(self._native_rms_square_sum / self._rendered_frames_total)
            if self._rendered_frames_total > 0
            else 0.0
        )
        return {
            "protocol": self._native_info.get("protocol"),
            "engine": self._native_info.get("engine"),
            "manual_rendering_mode": self._native_info.get("manual_rendering_mode"),
            "device_io": self._native_info.get("device_io"),
            "sample_rate": sample_rate,
            "max_render_frames": self._max_render_frames,
            "max_advance_ms": self._max_advance_ms,
            "clock_source": (
                "AVAudioEngine.manualRenderingSampleTime "
                "(offline manual rendering; no hardware clock)"
            ),
            "hardware_clock_connected": False,
            "native_sample_time_before_last": self._native_sample_time_last_before,
            "native_sample_time_after_last": self._native_sample_time_last_after,
            "native_sample_time_tick_start": self._native_sample_time_tick_start,
            "native_sample_time_tick_end": self._native_sample_time_tick_end,
            "native_sample_time_continuous": bool(
                self._native_sample_time_continuous
            ),
            "native_sample_time_mismatch_count": int(
                self._native_sample_time_mismatch_count
            ),
            "native_render_calls": self._native_render_calls,
            "rendered_frames_total": self._rendered_frames_total,
            "source_frames_consumed_total": self._source_frames_total,
            "source_frames_by_playback_id": dict(self._source_frames_by_playback),
            "source_bytes_by_playback_id": dict(self._source_bytes_by_playback),
            "underrun_silence_frames_total": self._underrun_silence_frames_total,
            "paused_silence_frames_total": self._paused_silence_frames_total,
            "silence_fill_frames_total": self.silence_fill_frames_total,
            "render_clock_ms": self.now_ms,
            "source_clock_ms": round(
                self._source_frames_total * 1000.0 / sample_rate, 3
            ),
            "discarded_bytes_total": self._discarded_bytes_total,
            "native_non_silent_frames_total": self._native_non_silent_frames_total,
            "native_peak": round(self._native_peak_max, 6),
            "native_rms": round(aggregate_rms, 6),
            "native_max_abs_waveform_error_lsb": self._native_max_abs_waveform_error_lsb,
            "waveform_tolerance_lsb": self._waveform_tolerance_lsb,
            "paused": bool(self._paused),
            "closed": bool(self._closed),
            "failed": self._failed_code is not None,
            "failed_code": self._failed_code,
            "queued_bytes": self._queued_bytes,
            "queued_chunks": self._queued_chunks,
        }

    def cleanup_metrics(self) -> Dict[str, object]:
        metrics = self._bridge.cleanup_metrics()
        metrics["closed"] = bool(self._closed)
        metrics["queue_empty"] = self._queued_bytes == 0 and not self._queue
        metrics["helper_info"] = dict(self._native_info)
        return metrics

    def __enter__(self) -> "MacOSNativeAudioOutput":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            if not getattr(self, "_closed", True):
                self.close()
        except Exception:
            try:
                bridge = getattr(self, "_bridge", None)
                if bridge is not None:
                    bridge.abort()
            except Exception:
                pass
