#!/usr/bin/env python3
"""V07 offline echo suppression + double-talk barge-in CLI/demo.

Default mode: run the synthetic audio comparison matrix (unprocessed vs
processed, multiple unknown channels/near-end/double-talk) and the V06
native-offline end-to-end silent scene. Explicit --input-wav mode: read one
24 kHz mono PCM16LE WAV once read-only, reuse the existing 24k->16k lowpass
resampler, and run a compact representative echo-only + double-talk matrix
using the file as remote reference (no upload, no hardware, no native needed).

Exit codes: 0 all gates passed; 1 validation/scene gate failure; 2 usage or WAV
input error; 3 native unavailable/runtime failure (never faked as passed).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Dict, List, Optional

from asr_probe import InputWavError
from echo_eval import (
    load_remote_wav_16k_readonly,
    run_audio_matrix,
    synthetic_voice_pcm,
)
from echo_scene import EchoSceneError, run_echo_barge_silent_scene
from native_audio import NativeAudioError, NativeAudioUnavailableError
from native_scene import WavInputError

EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_INPUT_ERROR = 2
EXIT_NATIVE_ERROR = 3


def _compact_matrix_summary(matrix: Dict[str, object]) -> Dict[str, object]:
    echo_rows = matrix.get("echo_only", [])
    dt_rows = matrix.get("double_talk", [])
    near = matrix.get("near_end_only", {})
    short = matrix.get("short_noise", {})
    colored = matrix.get("colored_leading_silence", {})
    ce = colored.get("echo_only", {}) if isinstance(colored, dict) else {}
    cd = colored.get("double_talk", {}) if isinstance(colored, dict) else {}
    return {
        "source": matrix.get("source"),
        "mode": matrix.get("mode"),
        "remote": matrix.get("remote"),
        "gates": matrix.get("gates"),
        "echo_only": [
            {
                "name": r["name"],
                "typical": r["typical"],
                "delay_ms": r["channel"]["delay_ms"],
                "gain": r["channel"]["gain"],
                "noise_amp": r["channel"]["noise_amp"],
                "multipath_taps": len(r["channel"]["taps"]),
                "samples": r["total_samples"],
                "erle_db": r["erle_db"],
                "unprocessed_energy": r["unprocessed_energy"],
                "processed_energy": r["processed_energy"],
                "unprocessed_false_barge_trigger": r["unprocessed_false_barge_trigger"],
                "processed_false_barge_trigger": r["processed_false_barge_trigger"],
                "processed_vad": r["vad"]["processed"],
            }
            for r in echo_rows
        ],
        "double_talk": [
            {
                "name": r["name"],
                "typical": r["typical"],
                "samples": r["total_samples"],
                "window_samples": r["doubletalk_window"]["samples"],
                "unprocessed_first_speech_start_ms": r["unprocessed_first_speech_start_ms"],
                "unprocessed_false_trigger_before_near_end": r[
                    "unprocessed_false_trigger_before_near_end"
                ],
                "processed_first_speech_start_ms": r["processed_first_speech_start_ms"],
                "processed_confirmation_latency_ms": r[
                    "processed_confirmation_latency_ms"
                ],
                "processed_detected_near_end": r["processed_detected_near_end"],
                "processed_false_trigger_before_near_end": r[
                    "processed_false_trigger_before_near_end"
                ],
                "near_end_correlation": r["near_end_correlation"],
                "processed_to_near_energy_ratio": r["processed_to_near_energy_ratio"],
                "near_end_projection_gain_db": r["near_end_projection_gain_db"],
            }
            for r in dt_rows
        ],
        "near_end_only": {
            "samples": near.get("total_samples"),
            "retention_ratio": near.get("near_end_energy_retention_ratio"),
            "correlation": near.get("near_end_correlation"),
            "unprocessed_speech_start_count": near.get("vad", {})
            .get("unprocessed", {})
            .get("speech_start_count"),
            "processed_speech_start_count": near.get("vad", {})
            .get("processed", {})
            .get("speech_start_count"),
            "first_speech_start_latency_delta_ms": near.get(
                "first_speech_start_latency_delta_ms"
            ),
        },
        "short_noise": {
            "unprocessed_speech_start_count": short.get(
                "unprocessed_speech_start_count"
            ),
            "processed_speech_start_count": short.get("processed_speech_start_count"),
            "processed_noise_rejected_count": short.get(
                "processed_noise_rejected_count"
            ),
        },
        "colored_leading_silence": {
            "name": colored.get("name"),
            "samples": colored.get("samples"),
            "leading_silence_ms": colored.get("leading_silence_ms"),
            "leading_silence_rms": colored.get("leading_silence_rms"),
            "zero_crossings": colored.get("zero_crossings"),
            "echo_erle_db": ce.get("erle_db"),
            "echo_unprocessed_false_barge_trigger": ce.get(
                "unprocessed_false_barge_trigger"
            ),
            "echo_processed_false_barge_trigger": ce.get(
                "processed_false_barge_trigger"
            ),
            "double_talk_processed_latency_ms": cd.get(
                "processed_confirmation_latency_ms"
            ),
            "double_talk_near_end_correlation": cd.get("near_end_correlation"),
            "double_talk_processed_to_near_energy_ratio": cd.get(
                "processed_to_near_energy_ratio"
            ),
            "double_talk_near_end_projection_gain_db": cd.get(
                "near_end_projection_gain_db"
            ),
            "double_talk_processed_detected_near_end": cd.get(
                "processed_detected_near_end"
            ),
        },
    }


def _compact_scene_summary(scene: Dict[str, object]) -> Dict[str, object]:
    phases = scene.get("phases", {})
    summary_phases: Dict[str, object] = {}
    for name, phase in phases.items():
        raw = phase.get("raw_vad", {})
        proc = phase.get("processed_vad", {})
        summary_phases[name] = {
            "generation": phase.get("generation"),
            "playback_id": phase.get("playback_id"),
            "turn_state": phase.get("turn_state"),
            "ticks_run": phase.get("ticks_run"),
            "raw_vad": raw,
            "processed_vad": proc,
            "baseline_barge_interrupts": phase.get("baseline_barge_interrupts"),
            "processed_barge_interrupt_count": phase.get("processed_barge_interrupt_count"),
            "processed_confirmation_latency_ms": phase.get(
                "processed_confirmation_latency_ms"
            ),
            "mouth_after_interrupt": phase.get("mouth_after_interrupt"),
            "final_mouth_openness": phase.get("final_mouth_openness"),
            "turn_receipt_consumed_frames": phase.get("receipt_consumed_frames"),
            "late_old_binding_reason": phase.get("late_old_binding_reason"),
            "late_old_transport_dropped_total_delta": phase.get(
                "late_old_transport_dropped_total_delta"
            ),
            "old_echo_tail_crosses_generation": phase.get(
                "old_echo_tail_crosses_generation"
            ),
            "processed_scripted_asr_final_count": phase.get(
                "processed_scripted_asr_final_count"
            ),
            "underrun_fill_frames": phase.get("underrun_fill_frames"),
            "paused_fill_frames": phase.get("paused_fill_frames"),
        }
    return {
        "scene": scene.get("scene"),
        "device_boundary": scene.get("device_boundary"),
        "block_ms": scene.get("block_ms"),
        "reference": scene.get("reference"),
        "processor": {
            k: v
            for k, v in scene.get("processor", {}).items()
            if k != "diagnostics"
        },
        "phases": summary_phases,
        "barge_interrupt_count": scene.get("barge_interrupt_count"),
        "native_rendered_frames_total": scene.get("native_rendered_frames_total"),
        "native_sample_time_after_last": scene.get("native_sample_time_after_last"),
        "native_sample_time_continuous": scene.get("native_sample_time_continuous"),
        "cleanup": scene.get("cleanup"),
        "cleanup_ok": scene.get("cleanup_ok"),
        "gates": scene.get("gates"),
    }


def _print_human(result: Dict[str, object]) -> None:
    matrix = result.get("audio_matrix")
    if isinstance(matrix, dict):
        print(
            f"V07_MATRIX mode={matrix.get('mode')} source={matrix.get('source')} "
            f"gates_passed={matrix.get('gates', {}).get('passed')}"
        )
        for row in matrix.get("echo_only", []):
            print(
                "ECHO_ONLY "
                f"name={row['name']} delay_ms={row['channel']['delay_ms']} "
                f"gain={row['channel']['gain']} samples={row['total_samples']} "
                f"erle_db={row['erle_db']} "
                f"raw_speech_start={row['vad']['unprocessed']['speech_start_count']} "
                f"processed_speech_start={row['vad']['processed']['speech_start_count']}"
            )
        for row in matrix.get("double_talk", []):
            print(
                "DOUBLE_TALK "
                f"name={row['name']} samples={row['total_samples']} "
                f"raw_first_ms={row['unprocessed_first_speech_start_ms']} "
                f"processed_first_ms={row['processed_first_speech_start_ms']} "
                f"latency_ms={row['processed_confirmation_latency_ms']} "
                f"corr={row['near_end_correlation']} "
                f"energy_ratio={row['processed_to_near_energy_ratio']} "
                f"gain_db={row['near_end_projection_gain_db']}"
            )
        near = matrix.get("near_end_only", {})
        print(
            "NEAR_END_ONLY "
            f"retention_ratio={near.get('near_end_energy_retention_ratio')} "
            f"correlation={near.get('near_end_correlation')} "
            f"raw_starts={near.get('vad', {}).get('unprocessed', {}).get('speech_start_count')} "
            f"processed_starts={near.get('vad', {}).get('processed', {}).get('speech_start_count')}"
        )
        short = matrix.get("short_noise", {})
        print(
            "SHORT_NOISE "
            f"raw_starts={short.get('unprocessed_speech_start_count')} "
            f"processed_starts={short.get('processed_speech_start_count')} "
            f"noise_rejected={short.get('processed_noise_rejected_count')}"
        )
        colored = matrix.get("colored_leading_silence", {})
        if colored:
            ce = colored.get("echo_only", {})
            cd = colored.get("double_talk", {})
            print(
                "COLORED_LEADING_SILENCE "
                f"samples={colored.get('samples')} "
                f"lead_ms={colored.get('leading_silence_ms')} "
                f"lead_rms={colored.get('leading_silence_rms')} "
                f"echo_erle_db={ce.get('erle_db')} "
                f"echo_raw_starts={ce.get('vad', {}).get('unprocessed', {}).get('speech_start_count')} "
                f"echo_processed_starts={ce.get('vad', {}).get('processed', {}).get('speech_start_count')} "
                f"dt_latency_ms={cd.get('processed_confirmation_latency_ms')} "
                f"dt_corr={cd.get('near_end_correlation')} "
                f"dt_ratio={cd.get('processed_to_near_energy_ratio')} "
                f"dt_gain_db={cd.get('near_end_projection_gain_db')}"
            )
    scene = result.get("native_scene")
    if isinstance(scene, dict):
        ref = scene.get("reference", {})
        print(
            "V07_NATIVE_SCENE "
            f"gates_passed={scene.get('gates', {}).get('passed')} "
            f"barge_interrupt_count={scene.get('barge_interrupt_count')} "
            f"reference_observed_chunks={ref.get('rendered_chunks_observed')} "
            f"rendered_24k={ref.get('rendered_frames_24k')} "
            f"resampled_16k={ref.get('resampled_frames_16k')} "
            f"cleanup_ok={scene.get('cleanup_ok')}"
        )
        for name, phase in scene.get("phases", {}).items():
            proc = phase.get("processed_vad", {})
            raw = phase.get("raw_vad", {})
            print(
                f"PHASE {name} turn={phase.get('turn_state')} "
                f"raw_starts={raw.get('speech_start_count')} "
                f"raw_first_ms={raw.get('first_speech_start_ms')} "
                f"processed_starts={proc.get('speech_start_count')} "
                f"processed_first_ms={proc.get('first_speech_start_ms')} "
                f"barge={phase.get('processed_barge_interrupt_count')} "
                f"latency_ms={phase.get('processed_confirmation_latency_ms')} "
                f"mouth_after_barge={phase.get('mouth_after_interrupt')} "
                f"final_mouth={phase.get('final_mouth_openness')} "
                f"late_binding={phase.get('late_old_binding_reason')} "
                f"old_tail_crosses={phase.get('old_echo_tail_crosses_generation')}"
            )
    gates = result.get("gates", {})
    print(
        f"V07_OFFLINE_ECHO {'OK' if gates.get('passed') else 'FAILED'} "
        f"failed={gates.get('failed')}"
    )


def _emit_error(
    *,
    as_json: bool,
    error: str,
    code: str,
    exit_code: int,
    mode: str,
) -> int:
    payload = {
        "ok": False,
        "error": error,
        "code": code,
        "mode": mode,
        "exit_code": exit_code,
    }
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    else:
        print(
            f"v07_error=echo_barge code={code} error={error}",
            file=sys.stderr,
        )
    return exit_code


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "V07 offline echo suppression / double-talk barge-in prototype "
            "(synthetic audio + V06 native offline silent scene; no network/hardware)"
        )
    )
    parser.add_argument(
        "--input-wav",
        default=None,
        help=(
            "read-only 24k mono PCM16LE WAV used as remote reference in compact "
            "echo-only + double-talk comparison (no upload; whole file)"
        ),
    )
    parser.add_argument(
        "--native-helper",
        default=None,
        help="optional explicit path to compiled V06 native offline helper",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print concise JSON metrics/errors only",
    )
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return EXIT_INPUT_ERROR if exc.code not in (0, None) else EXIT_OK

    started = time.monotonic()
    if args.input_wav is not None:
        mode = "input_wav_compact_matrix"
        try:
            pcm16, wav_info = load_remote_wav_16k_readonly(args.input_wav)
        except (WavInputError, InputWavError, OSError, ValueError) as exc:
            code = getattr(exc, "code", "wav_input_error")
            return _emit_error(
                as_json=args.json,
                error="wav_input",
                code=str(code),
                exit_code=EXIT_INPUT_ERROR,
                mode=mode,
            )
        if len(pcm16) < 4 * 320:
            return _emit_error(
                as_json=args.json,
                error="wav_input",
                code="wav_too_short",
                exit_code=EXIT_INPUT_ERROR,
                mode=mode,
            )
        matrix = run_audio_matrix(
            pcm16,
            mode=mode,
            source="explicit_wav",
            compact=True,
            remote_info=wav_info,
        )
        gates = matrix.get("gates", {})
        result: Dict[str, object] = {
            "ok": bool(gates.get("passed")),
            "schema": "v07-cli-1",
            "mode": mode,
            "audio_matrix": matrix,
            "native_scene": None,
            "native_scene_note": (
                "not run in --input-wav compact audio matrix mode; default synthetic "
                "mode runs the V06 native offline end-to-end silent scene"
            ),
            "gates": gates,
            "runtime_seconds": round(time.monotonic() - started, 3),
        }
        if args.json:
            compact = {
                "ok": result["ok"],
                "schema": result["schema"],
                "mode": mode,
                "audio_matrix": _compact_matrix_summary(matrix),
                "native_scene": None,
                "native_scene_note": result["native_scene_note"],
                "gates": gates,
                "runtime_seconds": result["runtime_seconds"],
            }
            print(json.dumps(compact, ensure_ascii=False, sort_keys=True))
        else:
            _print_human(result)
        return EXIT_OK if result["ok"] else EXIT_GATE_FAILED

    mode = "synthetic_matrix_and_native_scene"
    remote = synthetic_voice_pcm(
        12800, sample_rate=16000, seed=1, amp=0.35, env_hz=(2.3, 4.7)
    )
    matrix = run_audio_matrix(remote, mode="full_synthetic_matrix", source="synthetic")
    if not matrix.get("gates", {}).get("passed"):
        result = {
            "ok": False,
            "schema": "v07-cli-1",
            "mode": mode,
            "audio_matrix": matrix,
            "native_scene": None,
            "gates": matrix.get("gates"),
            "runtime_seconds": round(time.monotonic() - started, 3),
        }
        if args.json:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "schema": result["schema"],
                        "mode": mode,
                        "audio_matrix": _compact_matrix_summary(matrix),
                        "native_scene": None,
                        "gates": result["gates"],
                        "runtime_seconds": result["runtime_seconds"],
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                )
            )
        else:
            _print_human(result)
        return EXIT_GATE_FAILED

    try:
        scene = run_echo_barge_silent_scene(helper_path=args.native_helper)
    except NativeAudioUnavailableError as exc:
        return _emit_error(
            as_json=args.json,
            error="native_unavailable",
            code=getattr(exc, "code", "native_unavailable"),
            exit_code=EXIT_NATIVE_ERROR,
            mode=mode,
        )
    except NativeAudioError as exc:
        return _emit_error(
            as_json=args.json,
            error="native_audio",
            code=getattr(exc, "code", "native_error"),
            exit_code=EXIT_NATIVE_ERROR,
            mode=mode,
        )
    except EchoSceneError as exc:
        return _emit_error(
            as_json=args.json,
            error="scene_failed",
            code=getattr(exc, "code", "scene_failed"),
            exit_code=EXIT_GATE_FAILED,
            mode=mode,
        )
    scene_gates = scene.get("gates", {})
    failed: List[str] = list(matrix.get("gates", {}).get("failed", []))
    failed.extend(scene_gates.get("failed", []))
    ok = bool(matrix.get("gates", {}).get("passed")) and bool(
        scene_gates.get("passed")
    )
    gates = {"passed": ok, "failed": failed}
    result = {
        "ok": ok,
        "schema": "v07-cli-1",
        "mode": mode,
        "audio_matrix": matrix,
        "native_scene": scene,
        "gates": gates,
        "runtime_seconds": round(time.monotonic() - started, 3),
    }
    if args.json:
        compact = {
            "ok": ok,
            "schema": result["schema"],
            "mode": mode,
            "audio_matrix": _compact_matrix_summary(matrix),
            "native_scene": _compact_scene_summary(scene),
            "gates": gates,
            "runtime_seconds": result["runtime_seconds"],
        }
        print(json.dumps(compact, ensure_ascii=False, sort_keys=True))
    else:
        _print_human(result)
    return EXIT_OK if ok else EXIT_GATE_FAILED


if __name__ == "__main__":
    raise SystemExit(main())
