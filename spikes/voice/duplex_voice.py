"""V10 strict 10 ms synchronous duplex runtime on top of V09 VoiceSession.

The runtime closes the offline loop:

    actual playback render (24 kHz PCM16LE)
        -> V04 24k->16k resample (internal echo reference)
        -> caller-supplied 10 ms near-end/mixed PCM (16 kHz PCM16LE)
        -> V09 VoiceSession / V07 echo suppression
        -> VAD / ASR / explicit barge-in binding / lip / receipts

Only ``step(mic_pcm)`` drives the playback/input clock in the V10 runtime.
The echo reference is never accepted from the caller and never read from a
future TTS queue: each step captures the complete 24 kHz rendered block from
the owned sink's actual render observer (including underrun/partial-tail/pause
silence fill), resamples that block to one 16 kHz 10 ms frame, and only then
feeds the matching input frame.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Callable, Dict, List, Optional, Union

from asr_probe import resample_24k_to_16k
from lip_scene import PausableDeterministicSilentSink
from native_audio import (
    MacOSNativeAudioOutput,
    NativeRenderedChunk,
)
from voice_engine import AudioOutput, ConsumedAudio, PcmFormat
from voice_session import (
    StreamingAsrTransport,
    VoiceSession,
    VoiceSessionError,
    VoiceSessionEvent,
    PlaybackTransport,
)


V10_TICK_MS = 10
V10_OUTPUT_FORMAT = PcmFormat(sample_rate=24000)
V10_INPUT_FORMAT = PcmFormat(sample_rate=16000)
V10_OUTPUT_TICK_FRAMES = V10_OUTPUT_FORMAT.frames_for_ms(V10_TICK_MS)  # 240
V10_OUTPUT_TICK_BYTES = V10_OUTPUT_TICK_FRAMES * V10_OUTPUT_FORMAT.frame_size  # 480
V10_INPUT_TICK_FRAMES = V10_INPUT_FORMAT.frames_for_ms(V10_TICK_MS)  # 160
V10_INPUT_TICK_BYTES = V10_INPUT_TICK_FRAMES * V10_INPUT_FORMAT.frame_size  # 320
V10_DUPLEX_DIAGNOSTICS_SCHEMA = "v10.duplex-voice.diagnostics.v1"
V10_MAX_ADVANCE_MS = 60_000

_MAX_RENDER_BLOCKS_PER_STEP = 16


@dataclass(frozen=True)
class RenderedReferenceBlock:
    """One actual rendered output block observed from the sink."""

    pcm: bytes
    frames: int
    source_frames: int
    sample_time_before: Optional[int]
    sample_time_after: Optional[int]
    playback_id: Optional[int]
    seq: Optional[int]
    paused: bool


class RenderedSilentSink(PausableDeterministicSilentSink):
    """Pure-Python full-tick rendered sink with a V10 render observer.

    V08's pausable silent sink drives actual source consumption for receipts,
    lip, underrun and pause accounting. V10 adds the missing full rendered
    tick observation: source consumed in this tick first, then zero fill for
    partial tails/underrun/pause, matching V06's rendered_observer contract.
    """

    def __init__(
        self,
        pcm_format: PcmFormat,
        rendered_observer: Callable[[RenderedReferenceBlock], None],
    ) -> None:
        if not isinstance(pcm_format, PcmFormat) or pcm_format.sample_rate != 24000:
            raise ValueError("V10 rendered sink requires 24 kHz PCM16LE")
        if not callable(rendered_observer):
            raise TypeError("rendered_observer must be callable")
        super().__init__(pcm_format)
        self._v10_observer = rendered_observer
        self.rendered_blocks_emitted = 0

    @property
    def closed(self) -> bool:
        return bool(self._closed)

    def advance(self, ms: int) -> List[ConsumedAudio]:
        if self._closed:
            raise RuntimeError("audio output is closed")
        if not isinstance(ms, int) or isinstance(ms, bool) or ms < 0:
            raise ValueError("ms must be a non-negative integer")
        tick_frames = self._format.frames_for_ms(ms)
        before_total = self.rendered_frames_total
        blocks = super().advance(ms)
        after_total = self.rendered_frames_total
        if after_total - before_total != tick_frames:
            raise RuntimeError("rendered sink clock mismatch")
        if tick_frames == 0:
            return blocks
        consumed_frames = 0
        consumed_parts: List[bytes] = []
        for block in blocks:
            consumed_frames += block.frames
            consumed_parts.append(block.pcm)
        consumed_pcm = b"".join(consumed_parts)
        if (
            consumed_frames > tick_frames
            or len(consumed_pcm) != consumed_frames * self._format.frame_size
        ):
            raise RuntimeError("rendered sink source frame mismatch")
        fill_frames = tick_frames - consumed_frames
        rendered_pcm = consumed_pcm + (
            b"\x00\x00" * fill_frames
        )
        if len(rendered_pcm) != tick_frames * self._format.frame_size:
            raise RuntimeError("rendered sink rendered length mismatch")
        playback_id = blocks[0].playback_id if len(blocks) == 1 else None
        seq = blocks[0].seq if len(blocks) == 1 else None
        block = RenderedReferenceBlock(
            pcm=rendered_pcm,
            frames=tick_frames,
            source_frames=consumed_frames,
            sample_time_before=before_total,
            sample_time_after=after_total,
            playback_id=playback_id,
            seq=seq,
            paused=bool(self._paused),
        )
        self.rendered_blocks_emitted += 1
        self._v10_observer(block)
        return blocks


def _bytes_like_nbytes(value: object) -> Optional[int]:
    if not isinstance(value, (bytes, bytearray, memoryview)):
        return None
    if isinstance(value, memoryview):
        return value.nbytes
    try:
        return len(value)
    except Exception:
        return None


class DuplexVoiceSession(VoiceSession):
    """Opt-in V09 VoiceSession with strict 10 ms synchronous duplex stepping.

    Parameters
    ----------
    render_backend:
        ``"python"`` uses the pure-Python rendered silent sink; ``"native"``
        uses V06 ``MacOSNativeAudioOutput`` offline manual rendering with the
        helper at ``helper_path``. Both own a synchronous rendered observer.
    echo_enabled:
        Explicit V07 opt-in. When True each step processes the microphone
        frame against that step's actual resampled rendered reference. When
        False the same reference is still captured/resampled/accounted, but
        the microphone frame is bypassed to VAD/ASR as an unsuppressed control.

    Additional keyword arguments are forwarded to :class:`VoiceSession` with
    V10-owned/reserved settings fixed: sink, echo_processor, output_format
    (24 kHz), input_format (16 kHz) and block_ms (10 ms) cannot be overridden.
    """

    def __init__(
        self,
        *,
        asr_transport: StreamingAsrTransport,
        tts_transport: PlaybackTransport,
        render_backend: str = "python",
        helper_path: Optional[Union[str, os.PathLike[str]]] = None,
        echo_enabled: bool = False,
        rendered_pcm_observer: Optional[
            Callable[[Dict[str, object]], None]
        ] = None,
        **kwargs: object,
    ) -> None:
        if render_backend not in ("python", "native"):
            raise ValueError("render_backend must be 'python' or 'native'")
        if helper_path is not None and render_backend != "native":
            raise ValueError("helper_path requires render_backend='native'")
        if rendered_pcm_observer is not None and not callable(
            rendered_pcm_observer
        ):
            raise TypeError(
                "rendered_pcm_observer must be callable or None"
            )
        for reserved in ("sink", "echo_processor"):
            if reserved in kwargs:
                raise ValueError(
                    "V10 owns rendered sink and echo processing; do not pass %s"
                    % reserved
                )
        if "block_ms" in kwargs and kwargs["block_ms"] != V10_TICK_MS:
            raise ValueError("V10 strict duplex requires block_ms=10")
        if (
            "output_format" in kwargs
            and kwargs["output_format"] != V10_OUTPUT_FORMAT
        ):
            raise ValueError("V10 strict duplex requires 24 kHz output")
        if (
            "input_format" in kwargs
            and kwargs["input_format"] != V10_INPUT_FORMAT
        ):
            raise ValueError("V10 strict duplex requires 16 kHz input")
        if "max_input_chunk_bytes" in kwargs:
            limit = kwargs["max_input_chunk_bytes"]
            if (
                not isinstance(limit, int)
                or isinstance(limit, bool)
                or limit < V10_INPUT_TICK_BYTES
            ):
                raise ValueError(
                    "max_input_chunk_bytes must be an integer >= 320 for V10"
                )
        kwargs.pop("block_ms", None)
        kwargs.pop("output_format", None)
        kwargs.pop("input_format", None)

        self._duplex_render_backend = (
            "python_silent" if render_backend == "python" else "v06_native_silent"
        )
        self._rendered_blocks: List[RenderedReferenceBlock] = []
        self._capturing_step = False
        self._capture_frames = 0
        self._capture_error: Optional[str] = None
        self._unexpected_render_callbacks = 0
        self._rendered_blocks_total = 0
        self._steps_completed = 0
        self._drain_ticks_completed = 0
        self._rendered_24k_frames_total = 0
        self._reference_16k_frames_total = 0
        self._rendered_source_frames_total = 0
        self._rendered_silence_frames_total = 0
        self._expected_render_sample_time = 0
        self._paused_ticks = 0
        self._duplex_echo_applied_frames = 0
        self._duplex_echo_bypass_frames = 0
        self._duplex_rejected_steps = 0
        self._duplex_failed = False
        self._duplex_failure_code: Optional[str] = None
        self._duplex_failure_reason: Optional[str] = None
        self._last_step: Optional[Dict[str, object]] = None
        self._last_drain_tick: Optional[Dict[str, object]] = None
        self._rendered_pcm_observer = rendered_pcm_observer
        self._rendered_pcm_observer_errors = 0

        sink: AudioOutput
        if render_backend == "python":
            sink = RenderedSilentSink(
                V10_OUTPUT_FORMAT, self._on_pure_rendered
            )
        else:
            sink = MacOSNativeAudioOutput(
                V10_OUTPUT_FORMAT,
                helper_path=helper_path,
                rendered_observer=self._on_native_rendered,
            )
        self._rendered_sink = sink
        try:
            super().__init__(
                asr_transport=asr_transport,
                tts_transport=tts_transport,
                sink=sink,
                output_format=V10_OUTPUT_FORMAT,
                input_format=V10_INPUT_FORMAT,
                block_ms=V10_TICK_MS,
                echo_enabled=echo_enabled,
                **kwargs,
            )
        except Exception:
            try:
                sink.close()
            except Exception:
                pass
            raise

    # ------------------------------------------------------------------ render capture
    def _capture_rendered_block(self, block: RenderedReferenceBlock) -> None:
        if not self._capturing_step:
            self._unexpected_render_callbacks += 1
            return
        if self._capture_error is not None:
            return
        if (
            not isinstance(block.frames, int)
            or isinstance(block.frames, bool)
            or block.frames <= 0
            or len(block.pcm) != block.frames * 2
        ):
            self._capture_error = "duplex_render_block_invalid"
            return
        if (
            len(self._rendered_blocks) >= _MAX_RENDER_BLOCKS_PER_STEP
            or self._capture_frames + block.frames > V10_OUTPUT_TICK_FRAMES
        ):
            self._capture_error = "duplex_render_frame_overflow"
            return
        self._rendered_blocks.append(block)
        self._capture_frames += block.frames

    def _on_pure_rendered(self, block: RenderedReferenceBlock) -> None:
        self._capture_rendered_block(block)

    def _on_native_rendered(self, chunk: NativeRenderedChunk) -> None:
        if (
            not isinstance(chunk.frames, int)
            or isinstance(chunk.frames, bool)
            or chunk.frames <= 0
            or len(chunk.pcm) != chunk.frames * 2
        ):
            if self._capturing_step:
                self._capture_error = "duplex_render_block_invalid"
            else:
                self._unexpected_render_callbacks += 1
            return
        paused = bool(getattr(self._rendered_sink, "paused", False))
        block = RenderedReferenceBlock(
            pcm=chunk.pcm,
            frames=chunk.frames,
            source_frames=chunk.source_frames,
            sample_time_before=chunk.sample_time_before,
            sample_time_after=chunk.sample_time_after,
            playback_id=chunk.playback_id,
            seq=chunk.seq,
            paused=paused,
        )
        self._capture_rendered_block(block)

    # ------------------------------------------------------------------ failure helpers
    def _mark_duplex_failed(self, code: str, reason: str) -> None:
        """Fail closed: record stable error, terminate work, release resources."""

        if self._duplex_failed and self._duplex_failure_code is not None:
            raise VoiceSessionError(self._duplex_failure_code)
        self._duplex_failed = True
        self._duplex_failure_code = code
        self._duplex_failure_reason = reason
        self._emit_error(code, reason=reason)
        # close() cancels active playback/turns, resets lip, cancels/closes
        # ASR/VAD pipeline, echo/lip/barge-in and releases sink/helper
        # resources. It does not advance ASR clocks or accept normal finals.
        try:
            self.close()
        except Exception:
            pass
        raise VoiceSessionError(code)

    def _check_mutable(self) -> None:
        if self._duplex_failed and self._duplex_failure_code is not None:
            raise VoiceSessionError(self._duplex_failure_code)
        super()._check_mutable()

    def _echo_unavailable_reason(self) -> str:
        if self.echo_processor is None:
            return "echo_processor_missing"
        if self._echo_error:
            return "echo_processing_or_generation_error"
        try:
            if self.echo_processor.closed:
                return "echo_processor_closed"
            if not bool(self.echo_processor.enabled):
                return "echo_processor_disabled"
        except Exception:
            return "echo_state_unreadable"
        return "echo_not_usable"

    def _render_and_validate_tick(
        self,
    ) -> tuple[
        List[RenderedReferenceBlock],
        int,
        int,
        bool,
        int,
        bytes,
    ]:
        """Render one strict 10 ms tick and validate actual rendered blocks."""

        self._rendered_blocks = []
        self._capture_frames = 0
        self._capture_error = None
        render_exc: Optional[BaseException] = None
        self._capturing_step = True
        try:
            self._engine.advance(V10_TICK_MS)
        except Exception as exc:  # defensive: V02 normally converts sink errors
            render_exc = exc
        finally:
            self._capturing_step = False
        blocks = list(self._rendered_blocks)
        self._rendered_blocks.clear()
        capture_error = self._capture_error
        self._capture_error = None
        if render_exc is not None:
            self._mark_duplex_failed(
                "duplex_render_failed", "engine_render_exception"
            )
        if capture_error is not None:
            self._mark_duplex_failed(capture_error, "render_capture_failed")
        if not blocks:
            self._mark_duplex_failed(
                "duplex_render_failed", "missing_rendered_block"
            )

        rendered_parts: List[bytes] = []
        rendered_frames = 0
        source_frames = 0
        paused = False
        expected_sample_time = self._expected_render_sample_time
        for block in blocks:
            if (
                not isinstance(block.source_frames, int)
                or isinstance(block.source_frames, bool)
                or block.source_frames < 0
                or block.source_frames > block.frames
            ):
                self._mark_duplex_failed(
                    "duplex_render_failed", "invalid_source_frames"
                )
            before = block.sample_time_before
            after = block.sample_time_after
            if (
                not isinstance(before, int)
                or isinstance(before, bool)
                or before < 0
                or not isinstance(after, int)
                or isinstance(after, bool)
                or after < 0
            ):
                self._mark_duplex_failed(
                    "duplex_render_clock_invalid",
                    "sample_time_missing_or_invalid",
                )
            if after != before + block.frames:
                self._mark_duplex_failed(
                    "duplex_render_clock_invalid",
                    "sample_time_delta_mismatch",
                )
            if before != expected_sample_time:
                self._mark_duplex_failed(
                    "duplex_render_clock_invalid",
                    "sample_time_discontinuous",
                )
            expected_sample_time += block.frames
            rendered_parts.append(block.pcm)
            rendered_frames += block.frames
            source_frames += block.source_frames
            paused = paused or bool(block.paused)
        if rendered_frames != V10_OUTPUT_TICK_FRAMES:
            self._mark_duplex_failed(
                "duplex_render_failed", "rendered_tick_frame_mismatch"
            )
        if source_frames > V10_OUTPUT_TICK_FRAMES:
            self._mark_duplex_failed(
                "duplex_render_failed", "source_frames_exceed_tick"
            )
        if (
            expected_sample_time
            != self._expected_render_sample_time + V10_OUTPUT_TICK_FRAMES
        ):
            self._mark_duplex_failed(
                "duplex_render_clock_invalid",
                "sample_time_tick_total_mismatch",
            )
        rendered24 = b"".join(rendered_parts)
        if len(rendered24) != V10_OUTPUT_TICK_BYTES:
            self._mark_duplex_failed(
                "duplex_render_failed", "rendered_tick_byte_mismatch"
            )
        return (
            blocks,
            rendered_frames,
            source_frames,
            paused,
            expected_sample_time,
            rendered24,
        )

    # ------------------------------------------------------------------ V10 strict step
    def step(self, mic_pcm: object) -> List[VoiceSessionEvent]:
        """Advance exactly 10 ms: render first, then process one matched frame.

        ``mic_pcm`` must be exactly one 16 kHz mono PCM16LE 10 ms frame
        (160 samples / 320 bytes), representing the caller's near-end or
        microphone-mixed input for this tick. No reference argument exists:
        the reference is only the current step's actual rendered output.
        """

        self._check_mutable()
        if self._input_finished:
            self._duplex_rejected_steps += 1
            self._emit_error("input_finished", reason="duplex_step_rejected")
            raise VoiceSessionError("input_finished")
        if not self._voice_enabled:
            self._duplex_rejected_steps += 1
            self._emit_error("voice_disabled", reason="duplex_step_rejected")
            raise VoiceSessionError("voice_disabled")

        raw_nbytes = _bytes_like_nbytes(mic_pcm)
        if raw_nbytes is None:
            self._duplex_rejected_steps += 1
            self._emit_error(
                "duplex_input_frame_invalid", reason="bytes_like_required"
            )
            raise TypeError("mic_pcm must be bytes-like")
        if raw_nbytes != V10_INPUT_TICK_BYTES:
            self._duplex_rejected_steps += 1
            self._emit_error(
                "duplex_input_frame_size",
                reason=(
                    "frame_too_large"
                    if raw_nbytes > V10_INPUT_TICK_BYTES
                    else "frame_size_mismatch"
                ),
            )
            raise VoiceSessionError("duplex_input_frame_size")
        mic_data = bytes(mic_pcm)
        if len(mic_data) != V10_INPUT_TICK_BYTES:
            self._duplex_rejected_steps += 1
            self._emit_error(
                "duplex_input_frame_size", reason="frame_size_mismatch"
            )
            raise VoiceSessionError("duplex_input_frame_size")

        if self._capturing_step or self._rendered_blocks or self._unexpected_render_callbacks:
            self._duplex_rejected_steps += 1
            self._mark_duplex_failed(
                "duplex_unexpected_render", "rendered_block_outside_step"
            )
        if self._echo_enabled and not self._echo_usable():
            self._duplex_rejected_steps += 1
            self._mark_duplex_failed(
                "duplex_echo_unavailable", self._echo_unavailable_reason()
            )

        expected_clock_ms = (
            self._steps_completed + self._drain_ticks_completed
        ) * V10_TICK_MS
        if (
            self._engine.now_ms != expected_clock_ms
            or self._pipeline.asr.now_ms != expected_clock_ms
        ):
            self._mark_duplex_failed(
                "duplex_clock_desync", "clock_is_not_strict_step_clock"
            )

        collected, own_collected = self._start_collect()
        try:
            (
                blocks,
                rendered_frames,
                source_frames,
                paused,
                expected_sample_time,
                rendered24,
            ) = self._render_and_validate_tick()

            try:
                reference16 = resample_24k_to_16k(rendered24)
            except Exception:
                self._mark_duplex_failed(
                    "duplex_reference_resample_failed", "resample_exception"
                )
            if len(reference16) != V10_INPUT_TICK_BYTES:
                self._mark_duplex_failed(
                    "duplex_reference_resample_failed",
                    "reference_tick_byte_mismatch",
                )

            # Process echo against the current rendered reference before
            # advancing ASR clock, so an echo failure never advances ASR or
            # triggers an unrelated final/timeout result.
            echo_applied = False
            echo_mode: Optional[str] = None
            if self._echo_enabled:
                if not self._echo_usable():
                    self._mark_duplex_failed(
                        "duplex_echo_unavailable",
                        self._echo_unavailable_reason(),
                    )
                processor = self.echo_processor
                if processor is None:
                    self._mark_duplex_failed(
                        "duplex_echo_unavailable", "echo_processor_missing"
                    )
                try:
                    echo_result = processor.process_frame(
                        mic_data,
                        reference16,
                        reference_present=True,
                        generation=self._echo_generation,
                    )
                    accepted = bool(echo_result.accepted)
                    result_pcm = echo_result.pcm
                    result_mode = echo_result.mode
                except Exception:
                    self._mark_duplex_failed(
                        "duplex_echo_failed", "echo_processor_exception"
                    )
                if (
                    not accepted
                    or not isinstance(result_pcm, (bytes, bytearray, memoryview))
                    or len(result_pcm) != V10_INPUT_TICK_BYTES
                ):
                    self._mark_duplex_failed(
                        "duplex_echo_rejected", "echo_frame_not_accepted"
                    )
                processed_mic = bytes(result_pcm)
                echo_applied = True
                echo_mode = str(result_mode)
            else:
                processed_mic = mic_data

            try:
                self._pipeline.advance(V10_TICK_MS)
            except Exception:
                self._mark_duplex_failed(
                    "duplex_pipeline_failed", "pipeline_clock_advance_failed"
                )
            if (
                self._engine.now_ms != expected_clock_ms + V10_TICK_MS
                or self._pipeline.asr.now_ms != expected_clock_ms + V10_TICK_MS
            ):
                self._mark_duplex_failed(
                    "duplex_clock_desync", "post_render_clock_mismatch"
                )

            try:
                self._pipeline.feed(processed_mic)
                self._pipeline.poll_asr()
            except Exception:
                self._mark_duplex_failed(
                    "duplex_input_feed_failed", "pipeline_feed_failed"
                )

            self._steps_completed += 1
            if echo_applied:
                self._echo_frames_processed += 1
                self._echo_modes[echo_mode] = (
                    self._echo_modes.get(echo_mode, 0) + 1
                )
                self._duplex_echo_applied_frames += 1
            else:
                self._duplex_echo_bypass_frames += 1
            self._rendered_24k_frames_total += rendered_frames
            self._reference_16k_frames_total += len(reference16) // 2
            self._rendered_source_frames_total += source_frames
            self._rendered_silence_frames_total += rendered_frames - source_frames
            self._rendered_blocks_total += len(blocks)
            self._expected_render_sample_time = expected_sample_time
            if paused:
                self._paused_ticks += 1
            self._last_step = {
                "step_index": self._steps_completed,
                "clock_ms": (
                    self._steps_completed + self._drain_ticks_completed
                )
                * V10_TICK_MS,
                "rendered_frames_24k": rendered_frames,
                "reference_frames_16k": len(reference16) // 2,
                "source_frames_24k": source_frames,
                "silence_fill_frames_24k": rendered_frames - source_frames,
                "paused": paused,
                "echo_applied": echo_applied,
                "echo_mode": echo_mode,
                "render_blocks": len(blocks),
            }
            total_ticks = self._steps_completed + self._drain_ticks_completed
            if (
                self._engine.now_ms != total_ticks * V10_TICK_MS
                or self._pipeline.asr.now_ms != total_ticks * V10_TICK_MS
            ):
                self._mark_duplex_failed(
                    "duplex_clock_desync", "post_step_clock_mismatch"
                )
            self._emit_rendered_pcm(
                kind="step",
                pcm=rendered24,
                rendered_frames=rendered_frames,
                source_frames=source_frames,
                paused=paused,
                expected_sample_time=expected_sample_time,
                blocks=blocks,
                total_ticks=total_ticks,
                reference_16k_frames=len(reference16) // 2,
            )
            return collected
        finally:
            self._finish_collect(own_collected)

    # ------------------------------------------------------------------ output-only drain
    def drain(self, ms: int) -> List[VoiceSessionEvent]:
        """Advance output/ASR only after ``finish_input()`` (no new input/ref).

        Renders remaining playback ticks and advances the unified clock/ASR
        timers without accepting microphone input, resampling/queuing a new
        reference, or feeding VAD/ASR. New output-only text turns may be
        submitted and drained. Input ``step`` stays closed after
        ``finish_input()``.
        """

        self._check_mutable()
        if not self._input_finished:
            self._duplex_rejected_steps += 1
            self._emit_error(
                "duplex_drain_input_open",
                reason="finish_input_required",
            )
            raise VoiceSessionError("duplex_drain_input_open")
        if (
            not isinstance(ms, int)
            or isinstance(ms, bool)
            or ms <= 0
            or ms % V10_TICK_MS != 0
        ):
            raise ValueError("drain ms must be a positive multiple of 10")
        if ms > V10_MAX_ADVANCE_MS:
            self._emit_error(
                "clock_advance_limit", reason="duplex_drain_limit"
            )
            raise VoiceSessionError("clock_advance_limit")

        collected, own_collected = self._start_collect()
        try:
            for _ in range(ms // V10_TICK_MS):
                expected_clock_ms = (
                    self._steps_completed + self._drain_ticks_completed
                ) * V10_TICK_MS
                if (
                    self._capturing_step
                    or self._rendered_blocks
                    or self._unexpected_render_callbacks
                ):
                    self._mark_duplex_failed(
                        "duplex_unexpected_render",
                        "rendered_block_outside_step_or_drain",
                    )
                if (
                    self._engine.now_ms != expected_clock_ms
                    or self._pipeline.asr.now_ms != expected_clock_ms
                ):
                    self._mark_duplex_failed(
                        "duplex_clock_desync",
                        "drain_clock_is_not_strict_step_clock",
                    )
                (
                    blocks,
                    rendered_frames,
                    source_frames,
                    paused,
                    expected_sample_time,
                    rendered24,
                ) = self._render_and_validate_tick()
                try:
                    self._pipeline.advance(V10_TICK_MS)
                except Exception:
                    self._mark_duplex_failed(
                        "duplex_pipeline_failed",
                        "drain_clock_advance_failed",
                    )
                if (
                    self._engine.now_ms != expected_clock_ms + V10_TICK_MS
                    or self._pipeline.asr.now_ms
                    != expected_clock_ms + V10_TICK_MS
                ):
                    self._mark_duplex_failed(
                        "duplex_clock_desync",
                        "post_drain_render_clock_mismatch",
                    )
                self._drain_ticks_completed += 1
                self._rendered_24k_frames_total += rendered_frames
                self._rendered_source_frames_total += source_frames
                self._rendered_silence_frames_total += (
                    rendered_frames - source_frames
                )
                self._rendered_blocks_total += len(blocks)
                self._expected_render_sample_time = expected_sample_time
                if paused:
                    self._paused_ticks += 1
                total_ticks = (
                    self._steps_completed + self._drain_ticks_completed
                )
                self._last_drain_tick = {
                    "drain_tick_index": self._drain_ticks_completed,
                    "clock_ms": total_ticks * V10_TICK_MS,
                    "rendered_frames_24k": rendered_frames,
                    "reference_frames_16k": 0,
                    "source_frames_24k": source_frames,
                    "silence_fill_frames_24k": rendered_frames - source_frames,
                    "paused": paused,
                    "echo_applied": False,
                    "echo_mode": None,
                    "render_blocks": len(blocks),
                }
                if (
                    self._engine.now_ms != total_ticks * V10_TICK_MS
                    or self._pipeline.asr.now_ms
                    != total_ticks * V10_TICK_MS
                ):
                    self._mark_duplex_failed(
                        "duplex_clock_desync",
                        "post_drain_tick_clock_mismatch",
                    )
                self._emit_rendered_pcm(
                    kind="drain",
                    pcm=rendered24,
                    rendered_frames=rendered_frames,
                    source_frames=source_frames,
                    paused=paused,
                    expected_sample_time=expected_sample_time,
                    blocks=blocks,
                    total_ticks=total_ticks,
                    reference_16k_frames=0,
                )
            return collected
        finally:
            self._finish_collect(own_collected)

    # ------------------------------------------------------------------ output pause
    def pause_output(self) -> None:
        """Pause the owned render sink; paused ticks render full silence."""

        self._check_mutable()
        pause = getattr(self._rendered_sink, "pause", None)
        if not callable(pause):
            raise VoiceSessionError("duplex_pause_unavailable")
        pause()

    def resume_output(self) -> None:
        """Resume the owned render sink."""

        self._check_mutable()
        resume = getattr(self._rendered_sink, "resume", None)
        if not callable(resume):
            raise VoiceSessionError("duplex_pause_unavailable")
        resume()

    # ------------------------------------------------------------------ mutual exclusion
    def _reject_manual_drive(self, operation: str) -> None:
        self._check_mutable()
        self._emit_error("duplex_mode_active", reason=operation)
        raise VoiceSessionError("duplex_mode_active")

    def advance(self, ms: int) -> List[VoiceSessionEvent]:
        self._reject_manual_drive("advance")

    def poll(self) -> List[VoiceSessionEvent]:
        self._reject_manual_drive("poll")

    def feed_input_pcm(self, pcm: object, **kwargs: object) -> List[VoiceSessionEvent]:
        self._reject_manual_drive("feed_input_pcm")

    def push_reference_pcm(self, pcm: object) -> int:
        self._reject_manual_drive("push_reference_pcm")

    # ------------------------------------------------------------------ diagnostics
    def set_rendered_pcm_observer(
        self,
        observer: Optional[Callable[[Dict[str, object]], None]],
    ) -> None:
        """Install/clear the opt-in actual rendered PCM observer.

        The callback receives one immutable rendered 24 kHz mono PCM16LE
        10 ms frame (480 bytes, including silence fill) plus aligned render
        metadata after each validated step/drain tick. It is read-only and
        must not re-enter the session; exceptions are isolated/counted.
        No PCM is retained by the session or exposed in diagnostics.
        """

        if observer is not None and not callable(observer):
            raise TypeError(
                "rendered_pcm_observer must be callable or None"
            )
        self._rendered_pcm_observer = observer

    def _emit_rendered_pcm(
        self,
        *,
        kind: str,
        pcm: bytes,
        rendered_frames: int,
        source_frames: int,
        paused: bool,
        expected_sample_time: int,
        blocks: object,
        total_ticks: int,
        reference_16k_frames: int,
    ) -> None:
        # Default fast path: no observer means no metadata dict allocation,
        # no playback-id calculation and no extra lip-state read per tick.
        observer = self._rendered_pcm_observer
        if observer is None:
            return
        block_list = blocks if isinstance(blocks, list) else list(blocks)  # type: ignore[arg-type]
        try:
            metadata = {
                "pcm": pcm,
                "frames": rendered_frames,
                "sample_rate": 24000,
                "channels": 1,
                "sample_width_bytes": 2,
                "encoding": "s16le",
                "source_frames": source_frames,
                "silence_fill_frames": rendered_frames - source_frames,
                "sample_time_before": (
                    expected_sample_time - rendered_frames
                ),
                "sample_time_after": expected_sample_time,
                "paused": paused,
                "clock_ms": total_ticks * V10_TICK_MS,
                "lip_value": round(float(self.current_mouth), 6),
                "render_backend": self._duplex_render_backend,
                "render_blocks": len(block_list),
                "playback_id": (
                    block_list[0].playback_id
                    if len(block_list) == 1
                    else None
                ),
                "kind": kind,
                "reference_16k_frames": reference_16k_frames,
            }
            observer(metadata)
        except Exception:
            self._rendered_pcm_observer_errors += 1

    @property
    def render_backend(self) -> str:
        return self._duplex_render_backend

    @property
    def duplex_failed(self) -> bool:
        return self._duplex_failed

    def _sink_diagnostics(self) -> Dict[str, object]:
        if self._duplex_render_backend == "python_silent":
            sink = self._rendered_sink
            return {
                "rendered_frames_total": getattr(
                    sink, "rendered_frames_total", None
                ),
                "source_frames_consumed_total": getattr(
                    sink, "source_frames_consumed_total", None
                ),
                "underrun_silence_frames_total": getattr(
                    sink, "underrun_silence_frames_total", None
                ),
                "paused_silence_frames_total": getattr(
                    sink, "paused_silence_frames_total", None
                ),
                "rendered_blocks_emitted": getattr(
                    sink, "rendered_blocks_emitted", 0
                ),
                "paused": bool(getattr(sink, "paused", False)),
                "closed": bool(getattr(sink, "closed", False)),
            }
        sink = self._rendered_sink
        metrics: Dict[str, object] = {}
        try:
            raw = sink.native_metrics()  # type: ignore[attr-defined]
            for key in (
                "rendered_frames_total",
                "source_frames_consumed_total",
                "source_frames_by_playback_id",
                "underrun_silence_frames_total",
                "paused_silence_frames_total",
                "silence_fill_frames_total",
                "render_clock_ms",
                "source_clock_ms",
                "native_sample_time_continuous",
                "native_sample_time_mismatch_count",
                "native_max_abs_waveform_error_lsb",
                "waveform_tolerance_lsb",
                "native_render_calls",
                "failed",
                "failed_code",
                "closed",
                "paused",
                "queued_bytes",
                "queued_chunks",
            ):
                if key in raw:
                    metrics[key] = raw[key]
        except Exception:
            metrics["native_metrics_error"] = "diagnostics_unavailable"
        try:
            cleanup = sink.cleanup_metrics()  # type: ignore[attr-defined]
            metrics["cleanup"] = {
                key: cleanup.get(key)
                for key in (
                    "helper_started",
                    "helper_exited",
                    "helper_exit_code",
                    "shutdown_acknowledged",
                    "pipes_closed",
                    "cleanup_errors",
                    "aborted",
                    "closed",
                    "queue_empty",
                )
                if key in cleanup
            }
        except Exception:
            metrics["cleanup"] = {"error": "cleanup_metrics_unavailable"}
        return metrics

    def duplex_diagnostics(self) -> Dict[str, object]:
        """Return only bounded engineering counters/metrics (no raw audio)."""

        try:
            paused_now = bool(getattr(self._rendered_sink, "paused", False))
        except Exception:
            paused_now = False
        total_ticks = self._steps_completed + self._drain_ticks_completed
        try:
            asr_diag = self._pipeline.asr.diagnostics()
            pending_asr_active = len(asr_diag.active_generations)
            pending_asr_queued = int(asr_diag.pending_utterances)
        except Exception:
            pending_asr_active = None
            pending_asr_queued = None
        try:
            active_pending = self.active_playback_handle is not None
        except Exception:
            active_pending = False
        return {
            "schema": V10_DUPLEX_DIAGNOSTICS_SCHEMA,
            "enabled": True,
            "mode": "strict_10ms_sync",
            "render_backend": self._duplex_render_backend,
            "tick_ms": V10_TICK_MS,
            "input_tick_frames_16k": V10_INPUT_TICK_FRAMES,
            "input_tick_bytes_16k": V10_INPUT_TICK_BYTES,
            "output_tick_frames_24k": V10_OUTPUT_TICK_FRAMES,
            "output_tick_bytes_24k": V10_OUTPUT_TICK_BYTES,
            "reference_tick_frames_16k": V10_INPUT_TICK_FRAMES,
            "steps_completed": self._steps_completed,
            "drain_ticks_completed": self._drain_ticks_completed,
            "total_ticks_completed": total_ticks,
            "max_input_chunk_bytes": self._max_input_chunk_bytes,
            "rendered_24k_frames_total": self._rendered_24k_frames_total,
            "reference_16k_frames_total": self._reference_16k_frames_total,
            "rendered_source_frames_total": self._rendered_source_frames_total,
            "rendered_silence_frames_total": (
                self._rendered_silence_frames_total
            ),
            "rendered_blocks_total": self._rendered_blocks_total,
            "paused_ticks": self._paused_ticks,
            "output_paused": paused_now,
            "unexpected_render_callbacks": self._unexpected_render_callbacks,
            "rendered_pcm_observer_errors": self._rendered_pcm_observer_errors,
            "rejected_steps": self._duplex_rejected_steps,
            "failed": self._duplex_failed,
            "failure_code": self._duplex_failure_code,
            "failure_reason": self._duplex_failure_reason,
            "terminated": bool(self._duplex_failed and self._closed),
            "closed": self._closed,
            "clock": {
                "engine_now_ms": self._engine.now_ms,
                "asr_now_ms": self._pipeline.asr.now_ms,
                "steps_clock_ms": total_ticks * V10_TICK_MS,
                "input_steps_clock_ms": (
                    self._steps_completed * V10_TICK_MS
                ),
                "drain_ticks_clock_ms": (
                    self._drain_ticks_completed * V10_TICK_MS
                ),
                "unified": bool(
                    self._engine.now_ms
                    == self._pipeline.asr.now_ms
                    == total_ticks * V10_TICK_MS
                ),
                "rendered_24k_clock_ms": (
                    self._rendered_24k_frames_total / 24.0
                ),
                "reference_16k_clock_ms": (
                    self._reference_16k_frames_total / 16.0
                ),
                "expected_render_sample_time": self._expected_render_sample_time,
            },
            "echo": {
                "requested_enabled": bool(self._echo_enabled),
                "effective_enabled": bool(self._echo_usable()),
                "generation": self._echo_generation,
                "processed_frames": self._duplex_echo_applied_frames,
                "bypass_frames": self._duplex_echo_bypass_frames,
                "modes": dict(self._echo_modes),
                "echo_frames_processed": self._echo_frames_processed,
                "echo_error": self._echo_error,
            },
            "drain": {
                "input_finished": bool(self._input_finished),
                "drain_ticks_completed": self._drain_ticks_completed,
                "pending_active_playback": active_pending,
                "pending_asr_active": pending_asr_active,
                "pending_asr_queued": pending_asr_queued,
            },
            "last_step": (
                dict(self._last_step) if self._last_step is not None else None
            ),
            "last_drain_tick": (
                dict(self._last_drain_tick)
                if self._last_drain_tick is not None
                else None
            ),
            "sink": self._sink_diagnostics(),
        }

    def diagnostics(self) -> Dict[str, object]:
        result = super().diagnostics()
        result["duplex"] = self.duplex_diagnostics()
        return result


__all__ = [
    "V10_TICK_MS",
    "V10_OUTPUT_FORMAT",
    "V10_INPUT_FORMAT",
    "V10_OUTPUT_TICK_FRAMES",
    "V10_OUTPUT_TICK_BYTES",
    "V10_INPUT_TICK_FRAMES",
    "V10_INPUT_TICK_BYTES",
    "V10_DUPLEX_DIAGNOSTICS_SCHEMA",
    "V10_MAX_ADVANCE_MS",
    "RenderedReferenceBlock",
    "RenderedSilentSink",
    "DuplexVoiceSession",
]
