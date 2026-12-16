"""V07 silent end-to-end echo/barge-in scene using V06 native rendering.

The microphone echo is synthesized causally from the actual full rendered
reference captured through V06's rendered_observer (including underrun and
pause silence), never from unplayed transport/queue audio. The echo processor
receives only microphone frames and rendered-reference frames. V03 input VAD,
explicitly bound BargeInController, V06 native offline output and scripted ASR
are reused unchanged. No hardware device, microphone, speaker or network is
opened; this is not a real-device AEC or ASR accuracy test.
"""

from __future__ import annotations

import os
import struct
from typing import Dict, List, Optional, Tuple

from asr_probe import resample_24k_to_16k
from audio_input import VadConfig, VadEvent
from barge_in import BargeInController, BargeInBinding, BargeInResult
from echo_canceller import (
    FRAME_BYTES,
    FRAME_FRAMES,
    SAMPLE_RATE,
    DuplexEchoSuppressor,
    EchoFrameResult,
)
from echo_eval import (
    FMT16,
    V07_VAD_CONFIG,
    SyntheticEchoChannel,
    float_samples_to_pcm,
    pcm_to_float_samples,
    silence_pcm16,
    synthetic_voice_pcm,
)
from native_audio import (
    MacOSNativeAudioOutput,
    NativeAudioUnavailableError,
    NativeRenderedChunk,
)
from native_scene import (
    FMT16 as V06_FMT16,
    FMT24,
    _native_cleanup_ok,
    _safe_cleanup,
)
from simulated_transport import SimulatedTransport
from streaming_asr import (
    AsrConfig,
    AsrResult,
    AsrScript,
    ScriptedAsrTransport,
    VoiceInputPipeline,
)
from voice_engine import PlaybackEngine, SegmentSpec, TurnReceipt

SCENE_BLOCK_MS = 10
OUTPUT_TICK_FRAMES = FMT24.frames_for_ms(SCENE_BLOCK_MS)  # 240
INPUT_TICK_FRAMES = FMT16.frames_for_ms(SCENE_BLOCK_MS)  # 160
INPUT_TICK_BYTES = INPUT_TICK_FRAMES * 2
SCRIPTED_ASR_PLACEHOLDER = "SYNTHETIC_V07_PLUMBING_ONLY"


class EchoSceneError(RuntimeError):
    def __init__(self, code: str, message: Optional[str] = None) -> None:
        self.code = code
        super().__init__(message or f"V07 scene failed: {code}")


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise EchoSceneError(code)


class _InterruptRecorder:
    """Dry-run barge target proving unprocessed baseline false triggers."""

    def __init__(self) -> None:
        self.calls: List[Tuple[Optional[int], Optional[str]]] = []

    def interrupt(
        self,
        reason: str = "barge",
        *,
        playback_id: Optional[int] = None,
        turn_id: Optional[str] = None,
    ) -> bool:
        self.calls.append((playback_id, reason))
        return True


def _make_pipeline(input_generation: int) -> VoiceInputPipeline:
    transport = ScriptedAsrTransport(
        [AsrScript(final=SCRIPTED_ASR_PLACEHOLDER)], auto_emit=True
    )
    return VoiceInputPipeline(
        V06_FMT16,
        frame_ms=20,
        vad_config=V07_VAD_CONFIG,
        asr_transport=transport,
        asr_config=AsrConfig(final_timeout_ms=None),
        turn_id="v07-echo-turn",
        input_generation=input_generation,
    )


def _late_old_speech_start(input_generation: int, utterance_id: int = 1) -> VadEvent:
    return VadEvent(
        type="speech_start",
        utterance_id=utterance_id,
        input_generation=input_generation,
        sample_rate=16000,
        start_sample=0,
        end_sample=320,
        start_ms=0.0,
        end_ms=20.0,
    )


def _place_pcm(total_frames: int, pcm: bytes, start_ms: float) -> bytes:
    total_bytes = total_frames * 2
    out = bytearray(total_bytes)
    start_sample = int(round(start_ms * SAMPLE_RATE / 1000.0))
    start_byte = start_sample * 2
    end_byte = min(total_bytes, start_byte + len(pcm))
    if start_byte < total_bytes and end_byte > start_byte:
        out[start_byte:end_byte] = pcm[: end_byte - start_byte]
    return bytes(out)


def _tick_slice(pcm: bytes, tick: int) -> bytes:
    return pcm[tick * INPUT_TICK_BYTES : (tick + 1) * INPUT_TICK_BYTES]


def _summary_events(events: List[VadEvent]) -> Dict[str, object]:
    starts = [e for e in events if e.type == "speech_start"]
    ends = [e for e in events if e.type == "speech_end"]
    rejected = [e for e in events if e.type == "noise_rejected"]
    return {
        "speech_start_count": len(starts),
        "speech_end_count": len(ends),
        "noise_rejected_count": len(rejected),
        "first_speech_start_ms": round(starts[0].end_ms, 3) if starts else None,
        "speech_start_times_ms": [round(e.end_ms, 3) for e in starts],
        "noise_rejected_reasons": [e.reason for e in rejected],
    }


def _receipts_for(engine: PlaybackEngine, playback_id: int) -> List[TurnReceipt]:
    return [r for r in engine.turn_receipts if r.playback_id == playback_id]


def _one_receipt(engine: PlaybackEngine, playback_id: int) -> TurnReceipt:
    receipts = _receipts_for(engine, playback_id)
    _require(len(receipts) == 1, "turn_receipt_not_unique")
    return receipts[0]


def run_echo_barge_silent_scene(
    *,
    helper_path: Optional[str | os.PathLike[str]] = None,
    block_ms: int = SCENE_BLOCK_MS,
) -> Dict[str, object]:
    """Run echo-only, double-talk barge, recovery and near-end-only phases."""

    if block_ms != 10:
        raise ValueError("V07 scene requires block_ms=10")
    tick_frames_output = FMT24.frames_for_ms(block_ms)
    tick_frames_input = FMT16.frames_for_ms(block_ms)
    if tick_frames_output != OUTPUT_TICK_FRAMES or tick_frames_input != INPUT_TICK_FRAMES:
        raise ValueError("unexpected tick frame alignment")

    # Synthetic remote payloads (24 kHz, used only as transport/playback source).
    remote_a_frames = 14040  # 585 ms = 58.5 ticks -> 120-frame underrun fill
    remote_b_frames = 60 * OUTPUT_TICK_FRAMES  # 600 ms, interrupted
    remote_c_frames = 35 * OUTPUT_TICK_FRAMES  # 350 ms, recovery completion
    remote_d_frames = 40 * OUTPUT_TICK_FRAMES  # 400 ms silent remote
    remote_a = synthetic_voice_pcm(
        remote_a_frames, sample_rate=24000, seed=1, amp=0.35, env_hz=(2.3, 4.7)
    )
    remote_b = synthetic_voice_pcm(
        remote_b_frames, sample_rate=24000, seed=2, amp=0.35, env_hz=(2.1, 4.1)
    )
    remote_c = synthetic_voice_pcm(
        remote_c_frames, sample_rate=24000, seed=3, amp=0.35, env_hz=(2.6, 4.9)
    )
    remote_d = b"\x00\x00" * remote_d_frames
    payloads = {
        "V07_A_ECHO_ONLY": remote_a,
        "V07_B_DOUBLE_TALK": remote_b,
        "V07_C_RECOVERY": remote_c,
        "V07_D_NEAR_ONLY_SILENT": remote_d,
    }

    # Phase near-end/transient streams (16 kHz); evaluation-only synthetic input.
    # The channel is the same physical room across playback generations so old
    # rendered reference tails cross naturally into the next generation.
    channel = SyntheticEchoChannel(
        sample_rate=SAMPLE_RATE,
        delay_ms=11.3,
        gain=0.45,
        taps=((0.0, 1.0), (6.7, 0.12)),
        noise_amp=0.003,
        seed=2,
    )
    _require(channel.max_delay_ms > block_ms, "old_tail_span_not_crossing")

    # Phase A: 61 ticks max (59 non-paused + 2 paused) with a 20 ms transient.
    phase_a_ticks = 61
    phase_a_frames = phase_a_ticks * INPUT_TICK_FRAMES
    transient = synthetic_voice_pcm(320, sample_rate=SAMPLE_RATE, seed=21, amp=0.8)
    transient_full = _place_pcm(phase_a_frames, transient, 240.0)

    # Phase B: 600 ms double-talk stream; near-end active 300..600 ms.
    phase_b_total_ticks = 60
    phase_b_frames = phase_b_total_ticks * INPUT_TICK_FRAMES
    near_b_raw = synthetic_voice_pcm(
        300 * SAMPLE_RATE // 1000,
        sample_rate=SAMPLE_RATE,
        seed=9,
        amp=0.32,
        env_hz=(3.7, 5.9),
    )
    near_b_full = _place_pcm(phase_b_frames, near_b_raw, 300.0)
    near_b_onset_ms = 300.0
    near_b_duration_ms = 300.0

    # Phase C: 350 ms recovery playback, no near-end.
    phase_c_total_ticks = 35
    # Phase D: 400 ms silent playback with near-end active 100..340 ms.
    phase_d_total_ticks = 40
    phase_d_frames = phase_d_total_ticks * INPUT_TICK_FRAMES
    near_d_raw = synthetic_voice_pcm(
        240 * SAMPLE_RATE // 1000,
        sample_rate=SAMPLE_RATE,
        seed=10,
        amp=0.32,
        env_hz=(3.5, 5.3),
    )
    near_d_full = _place_pcm(phase_d_frames, near_d_raw, 100.0)
    near_d_onset_ms = 100.0
    near_d_duration_ms = 240.0

    observed_chunks: List[Tuple[int, NativeRenderedChunk]] = []
    tick_chunks: List[NativeRenderedChunk] = []
    current_phase_tag = {"tag": "init"}

    def observer(chunk: NativeRenderedChunk) -> None:
        if current_phase_tag["tag"] == "tick":
            tick_chunks.append(chunk)
        observed_chunks.append((0, chunk))

    sink = MacOSNativeAudioOutput(FMT24, helper_path=helper_path, rendered_observer=observer)
    engine: Optional[PlaybackEngine] = None
    controller: Optional[BargeInController] = None
    processor: Optional[DuplexEchoSuppressor] = None
    pipelines: List[VoiceInputPipeline] = []
    baselines: List[BargeInController] = []
    metrics: Dict[str, object] = {}
    try:
        transport = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, out_fmt: payloads[segment.text],
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink,
            block_ms=block_ms,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        controller = BargeInController(engine, enabled=True, reason="v07_barge_in")
        processor = DuplexEchoSuppressor(enabled=True)

        raw_results: List[AsrResult] = []
        proc_results: List[AsrResult] = []
        total_reference_frames_16k = 0
        total_reference_frames_24k = 0
        expected_sample_time = 0
        reference_observer_chunks = 0
        processor_accepted_frames = 0
        phases: Dict[str, object] = {}

        def prepare_phase(
            *,
            generation: int,
            phase_key: str,
            payload_key: str,
            remote_pcm: bytes,
            phase_total_ticks: int,
            near_full: bytes = b"",
            transient_pcm: bytes = b"",
            pause_ticks: Tuple[int, ...] = (),
            late_old_binding: Optional[Tuple[BargeInBinding, int]] = None,
            late_old_transport: Optional[Tuple[int, bytes]] = None,
        ) -> Dict[str, object]:
            nonlocal total_reference_frames_16k, total_reference_frames_24k
            nonlocal expected_sample_time, reference_observer_chunks
            nonlocal processor_accepted_frames
            assert engine is not None and controller is not None and processor is not None
            _require(
                len(remote_pcm) % (OUTPUT_TICK_FRAMES * 2) == 0
                or phase_key == "phase_a_echo_only",
                "phase_pcm_align",
            )
            if phase_key == "phase_a_echo_only":
                _require((len(remote_pcm) // 2) % 3 == 0, "phase_a_resample_align")
            # New playback generation; processor clears echo state and rejects
            # stale-generation frames while preserving monotonic global clock.
            processor.begin_generation(generation, preserve_echo_path=True)
            handle = engine.start_turn(
                "v07-echo-turn",
                [SegmentSpec(0, payload_key, f"v07-{payload_key.lower()}")],
            )
            delivered = transport.deliver_all()
            _require(delivered > 0, "transport_no_events")
            binding = controller.arm(
                input_generation=generation, playback_id=handle.playback_id
            )
            raw_pipeline = _make_pipeline(generation)
            proc_pipeline = _make_pipeline(generation)
            pipelines.extend([raw_pipeline, proc_pipeline])
            stub = _InterruptRecorder()
            baseline_controller = BargeInController(
                stub, enabled=True, reason="v07_baseline"
            )
            baseline_binding = baseline_controller.arm(
                input_generation=generation, playback_id=handle.playback_id
            )
            baselines.append(baseline_controller)
            late_binding_action: Optional[str] = None
            late_binding_reason: Optional[str] = None
            late_transport_delta: Optional[int] = None
            if late_old_binding is not None:
                old_binding, old_gen = late_old_binding
                late_result = controller.on_vad_event(
                    old_binding, _late_old_speech_start(old_gen, utterance_id=77)
                )
                late_binding_action = late_result.action
                late_binding_reason = late_result.reason
                _require(
                    late_result.action == "ignored"
                    and late_result.reason == "stale_binding",
                    "late_old_binding_not_stale_ignored",
                )
            if late_old_transport is not None:
                old_pid, old_pcm = late_old_transport
                pending_before_late = sink.pending_bytes()
                dropped_before_late = engine.diagnostics().dropped_events
                transport.emit_chunk(old_pid, 0, old_pcm[:480])
                transport.emit_end(old_pid, 0)
                transport.emit_error(old_pid, "late_old_error", "late old")
                _require(engine.active_handle == handle, "late_transport_affected_new")
                _require(
                    sink.pending_bytes() == pending_before_late,
                    "late_transport_pending_changed",
                )
                late_transport_delta = (
                    engine.diagnostics().dropped_events - dropped_before_late
                )
                _require(
                    late_transport_delta == 3,
                    "late_transport_drop_count_mismatch",
                )
            raw_events: List[VadEvent] = []
            proc_events: List[VadEvent] = []
            proc_outcomes: List[BargeInResult] = []
            baseline_outcomes: List[BargeInResult] = []
            paused_ticks_seen = 0
            mouth_during_pause = 0.0
            max_mouth = 0.0
            mouth_after_interrupt: Optional[float] = None
            phase_interrupted = False
            ticks_run = 0

            def feed_tick_inputs(
                tick_index: int,
                *,
                paused: bool = False,
            ) -> Tuple[List[VadEvent], List[VadEvent], EchoFrameResult]:
                nonlocal total_reference_frames_16k, total_reference_frames_24k
                nonlocal expected_sample_time, reference_observer_chunks
                nonlocal processor_accepted_frames
                nonlocal paused_ticks_seen, mouth_during_pause, max_mouth
                nonlocal mouth_after_interrupt, phase_interrupted
                assert engine is not None and controller is not None and processor is not None
                nonlocal current_phase_tag
                tick_chunks.clear()
                before_chunks = len(observed_chunks)
                current_phase_tag["tag"] = "tick"
                if paused:
                    sink.pause()
                engine.advance(block_ms)
                if paused:
                    sink.resume()
                current_phase_tag["tag"] = "between"
                chunks = [chunk for _, chunk in observed_chunks[before_chunks:]]
                _require(len(chunks) > 0, "rendered_observer_no_chunk")
                concat = b"".join(c.pcm for c in chunks)
                frames24 = len(concat) // 2
                _require(frames24 == tick_frames_output, "rendered_tick_frames_mismatch")
                for chunk in chunks:
                    _require(
                        chunk.sample_time_before == expected_sample_time
                        and chunk.sample_time_after
                        == chunk.sample_time_before + chunk.frames,
                        "rendered_sample_time_discontinuity",
                    )
                    expected_sample_time = chunk.sample_time_after
                reference_observer_chunks += len(chunks)
                total_reference_frames_24k += frames24
                ref16 = resample_24k_to_16k(concat)
                _require(len(ref16) == INPUT_TICK_BYTES, "rendered_resampled_frames_mismatch")
                total_reference_frames_16k += INPUT_TICK_FRAMES
                echo_samples = channel.process(pcm_to_float_samples(ref16))
                near_bytes = _tick_slice(near_full, tick_index) if near_full else b""
                near_samples = (
                    pcm_to_float_samples(near_bytes) if near_bytes else [0.0] * INPUT_TICK_FRAMES
                )
                transient_bytes = (
                    _tick_slice(transient_pcm, tick_index) if transient_pcm else b""
                )
                transient_samples = (
                    pcm_to_float_samples(transient_bytes)
                    if transient_bytes
                    else [0.0] * INPUT_TICK_FRAMES
                )
                mic_floats = [
                    echo_samples[i] + near_samples[i] + transient_samples[i]
                    for i in range(INPUT_TICK_FRAMES)
                ]
                mic_pcm = float_samples_to_pcm(mic_floats)
                frame_result = processor.process_frame(
                    mic_pcm, ref16, generation=generation
                )
                _require(frame_result.accepted, "processor_rejected_active_frame")
                processed_pcm = frame_result.pcm
                processor_accepted_frames += INPUT_TICK_FRAMES
                raw_new = raw_pipeline.feed(mic_pcm)
                proc_new = proc_pipeline.feed(processed_pcm)
                raw_events.extend(raw_new)
                proc_events.extend(proc_new)
                raw_results.extend(raw_pipeline.poll_asr())
                proc_results.extend(proc_pipeline.poll_asr())
                for release in raw_new:
                    outcome = baseline_controller.on_vad_event(baseline_binding, release)
                    baseline_outcomes.append(outcome)
                for release in proc_new:
                    outcome = controller.on_vad_event(binding, release)
                    proc_outcomes.append(outcome)
                    if outcome.action == "interrupted":
                        phase_interrupted = True
                        mouth_after_interrupt = engine.current_mouth
                if paused:
                    paused_ticks_seen += 1
                    mouth_during_pause = max(mouth_during_pause, engine.current_mouth)
                if engine.active_handle is not None:
                    max_mouth = max(max_mouth, engine.current_mouth)
                return raw_new, proc_new, frame_result

            max_ticks = phase_total_ticks
            for tick_index in range(phase_total_ticks):
                one_paused = tick_index in pause_ticks
                raw_new, proc_new, frame_result = feed_tick_inputs(
                    tick_index, paused=one_paused
                )
                ticks_run += 1
                if phase_interrupted:
                    # Verify a repeated speech_start on the consumed binding is
                    # ignored and cannot interrupt the new/old generation again.
                    repeat = controller.on_vad_event(
                        binding, _late_old_speech_start(generation, utterance_id=99)
                    )
                    proc_outcomes.append(repeat)
                    if phase_key == "phase_b_double_talk":
                        # Stop immediately after barge so the interrupted remote's
                        # acoustic tail crosses into the next generation.
                        break
                if engine.active_handle is None and phase_key not in ("phase_b_double_talk", "phase_d_near_end_only"):
                    if tick_index >= phase_total_ticks - 1 or not one_paused:
                        # Phase A/C complete naturally; break once active is gone.
                        break
            # Finish pipelines and poll ASR plumbing (text is not accuracy).
            finish_raw = raw_pipeline.finish_input()
            finish_proc = proc_pipeline.finish_input()
            raw_events.extend(finish_raw)
            proc_events.extend(finish_proc)
            raw_results.extend(raw_pipeline.poll_asr())
            proc_results.extend(proc_pipeline.poll_asr())
            receipt = _one_receipt(engine, handle.playback_id)
            phase_metrics: Dict[str, object] = {
                "generation": generation,
                "playback_id": handle.playback_id,
                "input_generation": generation,
                "ticks_run": ticks_run,
                "phase_planned_ticks": max_ticks,
                "raw_vad": _summary_events(raw_events),
                "processed_vad": _summary_events(proc_events),
                "baseline_barge_interrupts": sum(
                    1 for o in baseline_outcomes if o.action == "interrupted"
                ),
                "baseline_barge_outcomes": [
                    {"action": o.action, "reason": o.reason} for o in baseline_outcomes
                ],
                "processed_barge_outcomes": [
                    {"action": o.action, "reason": o.reason} for o in proc_outcomes
                ],
                "processed_barge_interrupt_count": sum(
                    1 for o in proc_outcomes if o.action == "interrupted"
                ),
                "mouth_after_interrupt": mouth_after_interrupt,
                "max_mouth_openness": round(max_mouth, 6),
                "final_mouth_openness": engine.current_mouth,
                "turn_state": receipt.state,
                "receipt_consumed_frames": receipt.consumed_frames,
                "receipt_consumed_bytes": receipt.consumed_bytes,
                "binding_triggered": controller.binding_triggered,
                "late_old_binding_action": late_binding_action,
                "late_old_binding_reason": late_binding_reason,
                "late_old_transport_events_emitted": 3 if late_old_transport is not None else 0,
                "late_old_transport_dropped_total_delta": late_transport_delta,
                "scripted_asr_raw_result_count": len(raw_results),
                "scripted_asr_processed_result_count": len(proc_results),
                "processor_diagnostics": processor.diagnostics(),
                "paused_ticks": paused_ticks_seen,
                "mouth_during_pause": mouth_during_pause,
            }
            if phase_key == "phase_a_echo_only":
                phase_metrics["remote_frames_24k"] = remote_a_frames
                phase_metrics["underrun_fill_frames_expected"] = 120
                phase_metrics["paused_fill_frames_expected"] = 2 * tick_frames_output
                phase_metrics["processed_scripted_asr_final_count"] = sum(
                    1 for r in proc_results if r.terminal and r.state == "completed" and r.is_final
                )
                phase_metrics["baseline_scripted_asr_final_count"] = sum(
                    1 for r in raw_results if r.terminal and r.state == "completed" and r.is_final
                )
                phase_metrics["transient"] = {
                    "start_ms": 240.0,
                    "duration_ms": 20.0,
                    "frames": 320,
                    "amp": 0.8,
                }
                phase_metrics["paused_ticks_planned"] = list(pause_ticks)
                phase_metrics["reference_frames_24k_phase"] = ticks_run * tick_frames_output
            if phase_key == "phase_b_double_talk":
                phase_metrics["near_end"] = {
                    "onset_ms": near_b_onset_ms,
                    "duration_ms": near_b_duration_ms,
                    "frames": len(near_b_raw) // 2,
                    "seed": 9,
                }
                phase_metrics["reference_frames_24k_phase"] = ticks_run * tick_frames_output
            if phase_key == "phase_c_recovery":
                phase_metrics["remote_frames_24k"] = remote_c_frames
                phase_metrics["reference_frames_24k_phase"] = ticks_run * tick_frames_output
            if phase_key == "phase_d_near_end_only":
                phase_metrics["near_end"] = {
                    "onset_ms": near_d_onset_ms,
                    "duration_ms": near_d_duration_ms,
                    "frames": len(near_d_raw) // 2,
                    "seed": 10,
                }
                phase_metrics["processed_scripted_asr_final_count"] = sum(
                    1 for r in proc_results if r.terminal and r.state == "completed" and r.is_final
                )
                phase_metrics["remote_frames_24k"] = remote_d_frames
                phase_metrics["reference_frames_24k_phase"] = ticks_run * tick_frames_output
            return {
                "handle": handle,
                "binding": binding,
                "receipt": receipt,
                "raw_pipeline": raw_pipeline,
                "proc_pipeline": proc_pipeline,
                "metrics": phase_metrics,
                "raw_events": raw_events,
                "proc_events": proc_events,
                "raw_results": raw_results,
                "proc_results": proc_results,
                "baseline_controller": baseline_controller,
                "phase_interrupted": phase_interrupted,
            }

        # ---------------------------------------------------------------- Phase A
        phase_a = prepare_phase(
            generation=1,
            phase_key="phase_a_echo_only",
            payload_key="V07_A_ECHO_ONLY",
            remote_pcm=remote_a,
            phase_total_ticks=phase_a_ticks,
            transient_pcm=transient_full,
            pause_ticks=(15, 16),
        )
        phases["phase_a_echo_only"] = phase_a["metrics"]
        # Add phase-A native fill accounting metrics after all phases (global).
        phase_a_handle = phase_a["handle"]
        phase_a_binding = phase_a["binding"]
        phase_a_receipt = _one_receipt(engine, phase_a_handle.playback_id)
        _require(phase_a_receipt.state == "completed", "phase_a_not_completed")
        _require(
            sink.source_frames_by_playback_id.get(phase_a_handle.playback_id)
            == remote_a_frames,
            "phase_a_source_frames_mismatch",
        )
        _require(
            phase_a["metrics"]["processed_vad"]["speech_start_count"] == 0,
            "phase_a_processed_false_speech",
        )
        _require(
            phase_a["metrics"]["raw_vad"]["speech_start_count"] > 0,
            "phase_a_baseline_no_false_trigger",
        )
        _require(
            phase_a["metrics"]["baseline_barge_interrupts"] >= 1,
            "phase_a_baseline_barge_not_triggered",
        )
        _require(
            phase_a["metrics"]["processed_barge_interrupt_count"] == 0,
            "phase_a_processed_barge_triggered",
        )
        _require(
            phase_a["metrics"]["processed_scripted_asr_final_count"] == 0,
            "phase_a_false_asr_commit",
        )
        _require(
            phase_a["metrics"]["paused_ticks"] == 2
            and phase_a["metrics"]["mouth_during_pause"] == 0.0,
            "phase_a_pause_mouth_not_zero",
        )
        _require(
            phase_a["metrics"]["max_mouth_openness"] > 0.0
            and phase_a["metrics"]["final_mouth_openness"] == 0.0,
            "phase_a_mouth_lifecycle",
        )
        _require(
            engine.lipsync_timeline
            and engine.lipsync_timeline[-1].kind == "reset"
            and engine.lipsync_timeline[-1].openness == 0.0,
            "phase_a_reset_cue_missing",
        )
        # Record actual pause/underrun totals for phase A snapshot.
        phase_a["metrics"]["underrun_fill_frames"] = sink.underrun_silence_frames_total
        phase_a["metrics"]["paused_fill_frames"] = sink.paused_silence_frames_total
        phase_a["metrics"]["rendered_frames_24k"] = sink.rendered_frames_total
        phase_a["metrics"]["remote_frames_24k"] = remote_a_frames
        phase_a["metrics"]["source_frames_consumed"] = sink.source_frames_consumed_total

        # ---------------------------------------------------------------- Phase B
        phase_b = prepare_phase(
            generation=2,
            phase_key="phase_b_double_talk",
            payload_key="V07_B_DOUBLE_TALK",
            remote_pcm=remote_b,
            phase_total_ticks=phase_b_total_ticks,
            near_full=near_b_full,
        )
        phases["phase_b_double_talk"] = phase_b["metrics"]
        phase_b_handle = phase_b["handle"]
        phase_b_binding = phase_b["binding"]
        phase_b_receipt = _one_receipt(engine, phase_b_handle.playback_id)
        _require(phase_b_receipt.state == "interrupted", "phase_b_not_interrupted")
        _require(
            phase_b["metrics"]["processed_barge_interrupt_count"] == 1,
            "phase_b_barge_interrupt_count",
        )
        _require(
            phase_b["metrics"]["baseline_barge_interrupts"] >= 1,
            "phase_b_baseline_false_barge_missing",
        )
        _require(
            phase_b["metrics"]["raw_vad"]["first_speech_start_ms"] is not None
            and float(phase_b["metrics"]["raw_vad"]["first_speech_start_ms"])
            < near_b_onset_ms,
            "phase_b_baseline_not_early_false_trigger",
        )
        processed_first_b = phase_b["metrics"]["processed_vad"]["first_speech_start_ms"]
        _require(
            processed_first_b is not None
            and float(processed_first_b) >= near_b_onset_ms
            and float(processed_first_b) - near_b_onset_ms <= 120.0,
            "phase_b_near_end_detection_or_latency",
        )
        phase_b["metrics"]["processed_confirmation_latency_ms"] = round(
            float(processed_first_b) - near_b_onset_ms, 3
        )
        _require(
            phase_b["metrics"]["processed_vad"]["speech_start_count"] >= 1,
            "phase_b_near_end_not_detected",
        )
        _require(
            phase_b["metrics"]["mouth_after_interrupt"] == 0.0,
            "phase_b_mouth_not_zero_after_interrupt",
        )
        _require(
            phase_b["metrics"]["final_mouth_openness"] == 0.0,
            "phase_b_final_mouth",
        )
        _require(
            engine.lipsync_timeline
            and engine.lipsync_timeline[-1].kind == "reset"
            and engine.lipsync_timeline[-1].openness == 0.0,
            "phase_b_reset_cue_missing",
        )
        _require(
            sink.pending_bytes() == 0,
            "phase_b_queue_not_flushed",
        )
        _require(sink.discarded_bytes_total > 0, "phase_b_no_discarded_bytes")
        phase_b["metrics"]["queue_pending_bytes_after_interrupt"] = sink.pending_bytes()
        phase_b["metrics"]["discarded_bytes_total_after_interrupt"] = (
            sink.discarded_bytes_total
        )
        phase_b["metrics"]["first_playback_frames_consumed"] = (
            sink.source_frames_by_playback_id.get(phase_b_handle.playback_id, 0)
        )
        _require(
            phase_b["metrics"]["first_playback_frames_consumed"]
            < remote_b_frames,
            "phase_b_interrupt_consumed_all",
        )
        # Ensure repeated confirmation did not re-interrupt (one-shot).
        _require(
            phase_b["metrics"]["processed_barge_interrupt_count"] == 1,
            "phase_b_double_interrupt",
        )

        # ---------------------------------------------------------------- Phase C
        phase_c = prepare_phase(
            generation=3,
            phase_key="phase_c_recovery",
            payload_key="V07_C_RECOVERY",
            remote_pcm=remote_c,
            phase_total_ticks=phase_c_total_ticks + 5,
            late_old_binding=(phase_b_binding, 2),
            late_old_transport=(phase_b_handle.playback_id, remote_b),
        )
        phases["phase_c_recovery"] = phase_c["metrics"]
        phase_c_handle = phase_c["handle"]
        phase_c_receipt = _one_receipt(engine, phase_c_handle.playback_id)
        _require(phase_c_receipt.state == "completed", "phase_c_not_completed")
        _require(
            phase_c_receipt.consumed_frames == remote_c_frames,
            "phase_c_consumed_frames_mismatch",
        )
        _require(
            phase_c["metrics"]["processed_vad"]["speech_start_count"] == 0,
            "phase_c_processed_false_speech",
        )
        _require(
            phase_c["metrics"]["raw_vad"]["speech_start_count"] > 0,
            "phase_c_baseline_no_echo_trigger",
        )
        _require(
            phase_c["metrics"]["processed_barge_interrupt_count"] == 0,
            "phase_c_recovery_interrupted",
        )
        _require(
            phase_c["metrics"]["max_mouth_openness"] > 0.0
            and phase_c["metrics"]["final_mouth_openness"] == 0.0,
            "phase_c_mouth_lifecycle",
        )
        _require(
            sink.source_frames_by_playback_id.get(phase_c_handle.playback_id)
            == remote_c_frames,
            "phase_c_sink_source_frames_mismatch",
        )
        _require(
            sink.source_frames_by_playback_id.get(phase_b_handle.playback_id)
            == phase_b["metrics"]["first_playback_frames_consumed"],
            "old_generation_source_changed",
        )
        phase_c["metrics"]["old_echo_tail_span_ms"] = round(
            channel.max_delay_ms, 3
        )
        phase_c["metrics"]["old_echo_tail_crosses_generation"] = bool(
            channel.max_delay_ms > block_ms
        )
        _require(
            phase_c["metrics"]["old_echo_tail_crosses_generation"],
            "old_echo_tail_span_not_crossing",
        )
        _require(
            phase_c["metrics"]["late_old_transport_dropped_total_delta"] == 3,
            "phase_c_late_transport_drop_count",
        )

        # ---------------------------------------------------------------- Phase D
        phase_d = prepare_phase(
            generation=4,
            phase_key="phase_d_near_end_only",
            payload_key="V07_D_NEAR_ONLY_SILENT",
            remote_pcm=remote_d,
            phase_total_ticks=phase_d_total_ticks,
            near_full=near_d_full,
        )
        phases["phase_d_near_end_only"] = phase_d["metrics"]
        phase_d_handle = phase_d["handle"]
        phase_d_receipt = _one_receipt(engine, phase_d_handle.playback_id)
        _require(phase_d_receipt.state == "interrupted", "phase_d_not_interrupted")
        _require(
            phase_d["metrics"]["processed_barge_interrupt_count"] == 1,
            "phase_d_barge_interrupt_count",
        )
        processed_first_d = phase_d["metrics"]["processed_vad"]["first_speech_start_ms"]
        _require(
            processed_first_d is not None
            and float(processed_first_d) >= near_d_onset_ms
            and float(processed_first_d) - near_d_onset_ms <= 120.0,
            "phase_d_near_end_detection_or_latency",
        )
        phase_d["metrics"]["processed_confirmation_latency_ms"] = round(
            float(processed_first_d) - near_d_onset_ms, 3
        )
        _require(
            phase_d["metrics"]["raw_vad"]["speech_start_count"] >= 1,
            "phase_d_baseline_near_end_not_detected",
        )
        _require(
            phase_d["metrics"]["mouth_after_interrupt"] == 0.0
            and phase_d["metrics"]["final_mouth_openness"] == 0.0,
            "phase_d_mouth_not_reset",
        )
        _require(
            phase_d["metrics"]["processed_scripted_asr_final_count"] >= 1,
            "phase_d_scripted_asr_final_missing",
        )
        _require(
            engine.lipsync_timeline
            and engine.lipsync_timeline[-1].kind == "reset"
            and engine.lipsync_timeline[-1].openness == 0.0,
            "phase_d_reset_cue_missing",
        )
        _require(sink.pending_bytes() == 0, "phase_d_queue_not_flushed")
        _require(sink.discarded_bytes_total > 0, "phase_d_no_discarded")
        phase_d["metrics"]["queue_pending_bytes_after_interrupt"] = sink.pending_bytes()
        phase_d["metrics"]["discarded_bytes_total_total_after"] = (
            sink.discarded_bytes_total
        )
        phase_d["metrics"]["first_playback_frames_consumed"] = (
            sink.source_frames_by_playback_id.get(phase_d_handle.playback_id, 0)
        )
        _require(
            phase_d["metrics"]["first_playback_frames_consumed"] < remote_d_frames,
            "phase_d_consumed_all",
        )

        # Phase A fill metrics need snapshot; recompute from per-phase expected
        # totals stored right after phase A.
        phase_a_metrics = phases["phase_a_echo_only"]
        _require(
            phase_a_metrics["underrun_fill_frames"] == 120,
            "phase_a_underrun_fill_mismatch",
        )
        _require(
            phase_a_metrics["paused_fill_frames"] == 2 * OUTPUT_TICK_FRAMES,
            "phase_a_paused_fill_mismatch",
        )
        _require(
            phase_a_metrics["rendered_frames_24k"]
            == phase_a_metrics["source_frames_consumed"]
            + phase_a_metrics["underrun_fill_frames"]
            + phase_a_metrics["paused_fill_frames"],
            "phase_a_render_accounting",
        )
        # Verify actual observer/reference alignment and processor clock.
        _require(
            total_reference_frames_16k == processor_accepted_frames,
            "processor_reference_clock_mismatch",
        )
        _require(
            total_reference_frames_24k == sink.rendered_frames_total,
            "observer_render_frames_mismatch",
        )
        _require(
            total_reference_frames_16k * 3 == total_reference_frames_24k * 2,
            "resampled_reference_ratio_mismatch",
        )
        _require(
            observed_chunks and len(observed_chunks) >= reference_observer_chunks,
            "reference_observer_empty",
        )
        native = sink.native_metrics()
        _require(
            native.get("engine") == "AVAudioEngine"
            and native.get("manual_rendering_mode") == "offline",
            "native_metadata_mismatch",
        )
        _require(
            native.get("native_sample_time_continuous") is True
            and native.get("hardware_clock_connected") is False,
            "native_clock_flags",
        )
        _require(
            native.get("native_sample_time_after_last") == sink.rendered_frames_total,
            "native_sample_time_total_mismatch",
        )
        processor_diag = processor.diagnostics()
        metrics = {
            "scene": "v07_echo_barge_silent",
            "device_boundary": (
                "AVAudioEngine offline manual rendering only; no hardware device, "
                "microphone, speaker or network; synthetic echo channel and near-end; "
                "no real-device AEC, no real speech/ASR accuracy claim"
            ),
            "block_ms": block_ms,
            "output_sample_rate": 24000,
            "input_sample_rate": 16000,
            "processor": {
                "enabled": processor.enabled,
                "frame_ms": 10,
                "frame_frames": FRAME_FRAMES,
                "filter_taps": processor_diag.get("filter_taps"),
                "max_supported_echo_path_ms": processor_diag.get(
                    "max_supported_echo_path_ms"
                ),
                "algorithm": "overlap-save FFT block NLMS + double-talk freeze; 10 ms frame-causal",
                "generation_clock_frames": processor_diag.get("generation_frame_clock_frames"),
                "frame_clock_frames": processor_diag.get("frame_clock_frames"),
                "reset_count": processor_diag.get("reset_count"),
                "undo_count": processor_diag.get("undo_count"),
                "missing_reference_frames": processor_diag.get("missing_reference_frames"),
                "stale_inputs_rejected": processor_diag.get("stale_inputs_rejected"),
                "converged": processor_diag.get("converged"),
                "diagnostics": processor_diag,
            },
            "reference": {
                "source": "V06 rendered_observer actual native-rendered chunks (source + underrun + pause silence)",
                "never_unplayed_queue": True,
                "rendered_chunks_observed": reference_observer_chunks,
                "rendered_frames_24k": total_reference_frames_24k,
                "resampled_frames_16k": total_reference_frames_16k,
                "resampled_ticks_16k": total_reference_frames_16k // INPUT_TICK_FRAMES,
                "native_sample_time_after_last": native.get(
                    "native_sample_time_after_last"
                ),
                "native_sample_time_continuous": native.get(
                    "native_sample_time_continuous"
                ),
                "hardware_clock_connected": False,
            },
            "phases": phases,
            "barge_interrupt_count": sum(
                1 for r in engine.turn_receipts if r.state == "interrupted"
            ),
            "barge_interrupt_playbacks": [
                r.playback_id for r in engine.turn_receipts if r.state == "interrupted"
            ],
            "scripted_asr_note": (
                "ScriptedAsrTransport only verifies pipeline wiring (open/final "
                "routing); its placeholder text is not speech-recognition accuracy evidence"
            ),
            "native_rendered_frames_total": sink.rendered_frames_total,
            "source_frames_consumed_total": sink.source_frames_consumed_total,
            "source_frames_by_playback_id": dict(sink.source_frames_by_playback_id),
            "underrun_silence_frames_total": sink.underrun_silence_frames_total,
            "paused_silence_frames_total": sink.paused_silence_frames_total,
            "discarded_bytes_total": sink.discarded_bytes_total,
            "native_non_silent_frames_total": native.get(
                "native_non_silent_frames_total"
            ),
            "native_max_abs_waveform_error_lsb": native.get(
                "native_max_abs_waveform_error_lsb"
            ),
            "native_sample_time_before_last": native.get(
                "native_sample_time_before_last"
            ),
            "native_sample_time_after_last": native.get(
                "native_sample_time_after_last"
            ),
            "native_sample_time_continuous": native.get(
                "native_sample_time_continuous"
            ),
            "clock_source": native.get("clock_source"),
        }
    finally:
        for baseline in baselines:
            try:
                baseline.close()
            except Exception:
                pass
        for pipeline in pipelines:
            try:
                pipeline.close()
            except Exception:
                pass
        if controller is not None:
            controller.close()
        if processor is not None:
            processor.close()
        if engine is not None:
            engine.close()
        else:
            sink.close()

    cleanup = sink.cleanup_metrics()
    try:
        cleanup_ok = bool(_native_cleanup_ok(cleanup))
    except Exception:
        cleanup_ok = False
    if processor is not None:
        processor_cleanup = {
            "closed": bool(processor.closed),
            "buffers_allocated": bool(processor.buffers_allocated),
        }
    else:
        processor_cleanup = {"closed": False, "buffers_allocated": False}
    metrics["cleanup"] = {
        **_safe_cleanup(cleanup),
        "processor": processor_cleanup,
    }
    metrics["cleanup_ok"] = cleanup_ok
    metrics["gates"] = _scene_gates(metrics, cleanup_ok)
    return metrics


def _scene_gates(metrics: Dict[str, object], cleanup_ok: bool) -> Dict[str, object]:
    failed: List[str] = []
    phases = metrics.get("phases", {})
    assert isinstance(phases, dict)
    a = phases.get("phase_a_echo_only", {})
    b = phases.get("phase_b_double_talk", {})
    c = phases.get("phase_c_recovery", {})
    d = phases.get("phase_d_near_end_only", {})
    for label, phase in (("phase_a", a), ("phase_b", b), ("phase_c", c), ("phase_d", d)):
        if not isinstance(phase, dict):
            failed.append(f"{label}_missing")
    if cleanup_ok is not True:
        failed.append("native_cleanup_failed")
    if isinstance(a, dict):
        if a.get("turn_state") != "completed":
            failed.append("phase_a_not_completed")
        if a.get("processed_vad", {}).get("speech_start_count") != 0:
            failed.append("phase_a_processed_false_speech")
        if a.get("processed_vad", {}).get("noise_rejected_count", 0) < 1:
            failed.append("phase_a_short_noise_not_rejected")
        if not a.get("raw_vad", {}).get("speech_start_count"):
            failed.append("phase_a_baseline_false_missing")
        if a.get("baseline_barge_interrupts", 0) < 1:
            failed.append("phase_a_baseline_barge_missing")
        if a.get("processed_scripted_asr_final_count") != 0:
            failed.append("phase_a_false_asr_commit")
        if a.get("paused_fill_frames") != 480 or a.get("underrun_fill_frames") != 120:
            failed.append("phase_a_fill_accounting")
    if isinstance(b, dict):
        if b.get("turn_state") != "interrupted":
            failed.append("phase_b_not_interrupted")
        if b.get("processed_barge_interrupt_count") != 1:
            failed.append("phase_b_barge_count")
        if not b.get("raw_vad", {}).get("speech_start_count"):
            failed.append("phase_b_baseline_false_missing")
        raw_first = b.get("raw_vad", {}).get("first_speech_start_ms")
        if raw_first is None or float(raw_first) >= 300.0:
            failed.append("phase_b_baseline_not_early")
        if b.get("processed_vad", {}).get("speech_start_count", 0) < 1:
            failed.append("phase_b_near_end_not_detected")
        latency = b.get("processed_confirmation_latency_ms")
        if latency is None or not (0.0 <= float(latency) <= 120.0):
            failed.append("phase_b_latency_out_of_range")
        if b.get("mouth_after_interrupt") != 0.0:
            failed.append("phase_b_mouth_not_zero")
    if isinstance(c, dict):
        if c.get("turn_state") != "completed":
            failed.append("phase_c_not_completed")
        if c.get("processed_vad", {}).get("speech_start_count") != 0:
            failed.append("phase_c_processed_false_speech")
        if c.get("processed_barge_interrupt_count") != 0:
            failed.append("phase_c_recovery_interrupted")
        if c.get("late_old_binding_reason") != "stale_binding":
            failed.append("phase_c_late_binding_not_ignored")
        if not c.get("old_echo_tail_crosses_generation"):
            failed.append("phase_c_old_tail_not_crossing")
    if isinstance(d, dict):
        if d.get("turn_state") != "interrupted":
            failed.append("phase_d_not_interrupted")
        if d.get("processed_barge_interrupt_count") != 1:
            failed.append("phase_d_barge_count")
        if d.get("processed_vad", {}).get("speech_start_count", 0) < 1:
            failed.append("phase_d_near_end_not_detected")
        latency_d = d.get("processed_confirmation_latency_ms")
        if latency_d is None or not (0.0 <= float(latency_d) <= 120.0):
            failed.append("phase_d_latency_out_of_range")
        if d.get("processed_scripted_asr_final_count", 0) < 1:
            failed.append("phase_d_scripted_asr_missing")
    if metrics.get("barge_interrupt_count") != 2:
        failed.append("total_barge_interrupt_count")
    return {"passed": not failed, "failed": failed}


__all__ = [
    "SCENE_BLOCK_MS",
    "EchoSceneError",
    "run_echo_barge_silent_scene",
]
