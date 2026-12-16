#!/usr/bin/env python3
"""V08 lip refinement + neutral timeline/fixture CLI (offline, standard library).

Default: synthetic V08 regression suite + canonical pure-Python stream +
optional V06 native AVAudioEngine offline manual-rendering verification.
--input-wav: read one explicit 24 kHz mono PCM16LE WAV once, read-only.
--output-dir: explicit safe artifact directory (SSD1 path supplied by caller);
writes only new lip_timeline.json, lip_fixture.json, lip_metrics.json and
lip_comparison.svg with O_EXCL/lock/no-overwrite protection. Existing evidence
and input WAV are never modified or removed. No browser/character/hardware.

Exit codes: 0 pure-Python/regression gates passed (and native verified if
--require-native); 1 gate/contract failure; 2 usage/input/output error;
3 native unavailable (with --require-native) or native verification failure.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

from lip_scene import (
    LipSceneError,
    build_report_payload,
    compute_stream_metrics,
    default_synthetic_stream_pcm,
    render_lip_comparison_svg,
    run_native_lipsync_stream,
    run_python_lipsync_stream,
    run_synthetic_lip_regression,
    sample_timeline_dict,
    validate_fixture_with_coordinator_js,
)
from lip_timeline import LipTimelineError, validate_avatar_lip_fixture
from native_audio import NativeAudioError, NativeAudioUnavailableError
from native_scene import WavInputError, load_pcm16_wav_24k_readonly
from probe_io import (
    OutputPathError,
    SafeArgumentParser,
    atomic_write_bytes_exclusive,
    atomic_write_json_exclusive,
    prepare_output_dir,
)

EXIT_OK = 0
EXIT_GATE_FAILED = 1
EXIT_INPUT_ERROR = 2
EXIT_NATIVE_ERROR = 3

ARTIFACT_NAMES = (
    "lip_timeline.json",
    "lip_fixture.json",
    "lip_metrics.json",
    "lip_comparison.svg",
)
LOCK_NAME = ".v08_lip.lock"


def _selected_gates(
    selected: Dict[str, object], fps: int, source_kind: str
) -> Dict[str, bool]:
    receipt = selected["turn_receipt"]
    metrics = compute_stream_metrics(selected)
    fixture = selected[f"fixture_{fps}fps"]
    timeline = selected["timeline"]
    processor = selected.get("processor_diagnostics", {})
    duration = float(timeline["duration_ms"])
    try:
        validate_avatar_lip_fixture(fixture)
        fixture_valid = True
    except LipTimelineError:
        fixture_valid = False
    fixture_metric = metrics[f"fixture_{fps}fps"]
    return {
        "turn_completed": selected["turn_state"] == "completed",
        "receipt_consumed_frames": receipt["consumed_frames"] == selected["input_frames"],
        "receipt_consumed_bytes": receipt["consumed_bytes"] == selected["input_bytes"],
        "receipt_received_bytes": receipt["received_bytes"] == selected["input_bytes"],
        "engine_sink_clock_match": selected["engine_now_ms"] == selected["sink_now_ms"],
        "timeline_playback_id_match": timeline["playback_id"] == receipt["playback_id"],
        "fixture_valid": fixture_valid,
        "fixture_fps": fixture.get("fps") == fps,
        "fixture_endpoint_zero": fixture_metric["last_value"] == 0.0
        and abs(fixture_metric["last_minus_duration_ms"]) <= 1e-6,
        "fixture_compact_not_100hz": not fixture_metric["dense_100hz_points"],
        "fixture_breakpoints_zero": fixture_metric["breakpoints_at_zero"],
        "timeline_nonzero_openness": metrics["max_openness"] > 0.1,
        "timeline_raw_energy_present": metrics["raw_max_rms"] > 0.01,
        "timeline_final_zero": metrics["final_openness"] == 0.0
        and sample_timeline_dict(timeline, duration) == 0.0,
        "processor_bounded": int(processor.get("timeline_points", 0))
        <= 8192
        and int(processor.get("max_timeline_points", 0)) == 8192,
        "processor_closed_released": bool(processor.get("closed"))
        and processor.get("current_openness_after_close") == 0.0
        and processor.get("active_after_close") is False,
        "source_kind": source_kind in ("synthetic", "input_wav"),
    }


def _sanitize_native_error(exc: BaseException) -> str:
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code and all(
        ch.islower() or ch.isdigit() or ch == "_" for ch in code
    ):
        return code
    return "native_verification_failed"


def _concise_summary(
    *,
    ok: bool,
    source_kind: str,
    fps: int,
    selected: Dict[str, object],
    selected_metrics: Dict[str, object],
    gates: Dict[str, bool],
    synthetic_regression: Optional[Dict[str, object]],
    native_status: str,
    native_error: Optional[str],
    native_matches_pure: Optional[bool],
    coordinator: Dict[str, object],
    output_dir: Optional[Path],
) -> Dict[str, object]:
    summary: Dict[str, object] = {
        "schema": "v08.lip-cli-summary.v1",
        "version": 1,
        "ok": ok,
        "source_kind": source_kind,
        "fps": fps,
        "selected": {
            "mode": selected["mode"],
            "input_frames": selected["input_frames"],
            "input_bytes": selected["input_bytes"],
            "engine_now_ms": selected["engine_now_ms"],
            "turn_state": selected["turn_state"],
            "consumed_frames": selected["turn_receipt"]["consumed_frames"],
            "consumed_bytes": selected["turn_receipt"]["consumed_bytes"],
            "timeline_points": selected_metrics["timeline_points"],
            "fixture_points": selected_metrics[f"fixture_{fps}fps"]["point_count"],
            "fixture_last_ms": selected_metrics[f"fixture_{fps}fps"]["last_ms"],
            "fixture_last_value": selected_metrics[f"fixture_{fps}fps"]["last_value"],
            "max_openness": selected_metrics["max_openness"],
            "mean_openness": selected_metrics["mean_openness"],
            "raw_max_rms": selected_metrics["raw_max_rms"],
            "final_openness": selected_metrics["final_openness"],
        },
        "selected_gates": gates,
        "selected_gates_passed": all(gates.values()),
        "synthetic_regression": None
        if synthetic_regression is None
        else {
            "passed": synthetic_regression["passed"],
            "gates": synthetic_regression["gates"],
        },
        "native": {
            "status": native_status,
            "verified": native_status == "verified",
            "error": native_error,
            "timeline_matches_pure": native_matches_pure,
        },
        "coordinator": {
            "status": coordinator.get("status"),
            "verified": bool(coordinator.get("verified")),
            "reason": coordinator.get("reason"),
        },
        "artifacts": list(ARTIFACT_NAMES) if output_dir is not None else [],
    }
    return summary


def _write_artifacts(
    output_dir: Path,
    *,
    payload: Dict[str, object],
    fixture: Dict[str, object],
) -> List[str]:
    reservation = prepare_output_dir(
        output_dir,
        protected_names=ARTIFACT_NAMES,
        lock_name=LOCK_NAME,
    )
    try:
        files: List[tuple[str, object, bytes]] = [
            ("lip_timeline.json", "json", payload["timeline"]),
            ("lip_fixture.json", "json", fixture),
            ("lip_metrics.json", "json", payload["metrics"]),
            ("lip_comparison.svg", "svg", payload["svg"]),
        ]
        for name, kind, content in files:
            final_path = reservation.output_dir / name
            if kind == "json":
                identity = atomic_write_json_exclusive(final_path, content)  # type: ignore[arg-type]
            else:
                identity = atomic_write_bytes_exclusive(
                    final_path, str(content).encode("utf-8")
                )
            reservation.track_created(final_path, identity)
        return list(ARTIFACT_NAMES)
    except OutputPathError:
        reservation.cleanup_created_files()
        raise
    finally:
        reservation.release()


def _run(args: argparse.Namespace) -> tuple[int, Dict[str, object]]:
    started = time.monotonic()
    fps = int(args.fps)
    if args.input_wav is not None:
        source_kind = "input_wav"
        try:
            pcm, wav_info = load_pcm16_wav_24k_readonly(args.input_wav)
        except WavInputError as exc:
            return EXIT_INPUT_ERROR, {"error": exc.code}
        turn_id = "v08-input-wav-turn"
        scope_id = "v08-input-wav-scope"
    else:
        source_kind = "synthetic"
        try:
            pcm = default_synthetic_stream_pcm()
        except Exception:
            return EXIT_GATE_FAILED, {"error": "synthetic_stream_failed"}
        wav_info = {
            "sample_rate": 24000,
            "channels": 1,
            "sample_width": 2,
            "encoding": "PCM16LE",
            "frames": len(pcm) // 2,
            "duration_ms": round((len(pcm) // 2) * 1000.0 / 24000.0, 6),
            "bytes": len(pcm),
        }
        turn_id = "v08-synthetic-turn"
        scope_id = "v08-synthetic-scope"

    synthetic_regression: Optional[Dict[str, object]] = None
    if source_kind == "synthetic":
        try:
            synthetic_regression = run_synthetic_lip_regression()
        except Exception:
            return EXIT_GATE_FAILED, {"error": "synthetic_regression_failed"}

    try:
        pure = run_python_lipsync_stream(
            pcm,
            turn_id=turn_id,
            scope_id=scope_id,
            character_id="synthetic-character",
        )
    except LipTimelineError as exc:
        return EXIT_GATE_FAILED, {"error": exc.code}
    except Exception:
        return EXIT_GATE_FAILED, {"error": "pure_python_stream_failed"}

    native_result: Optional[Dict[str, object]] = None
    native_status = "skipped_offline_only" if args.offline_only else "not_run"
    native_error: Optional[str] = None
    if not args.offline_only:
        try:
            native_result = run_native_lipsync_stream(
                pcm,
                helper_path=args.helper_path,
                turn_id=f"{turn_id}-native",
                scope_id=f"{scope_id}-native",
                character_id="synthetic-character",
            )
            native_status = "verified"
        except NativeAudioUnavailableError:
            native_status = "unavailable"
            native_error = "native_unavailable"
        except NativeAudioError as exc:
            native_status = "failed"
            native_error = _sanitize_native_error(exc)
        except LipSceneError as exc:
            native_status = "failed"
            native_error = exc.code
        except LipTimelineError as exc:
            native_status = "failed"
            native_error = exc.code
        except Exception:
            native_status = "failed"
            native_error = "native_verification_failed"

    selected_fixture = pure[f"fixture_{fps}fps"]
    coordinator = validate_fixture_with_coordinator_js(selected_fixture)
    pure_metrics = compute_stream_metrics(pure)
    gates = _selected_gates(pure, fps, source_kind)
    synthetic_passed = (
        True
        if synthetic_regression is None
        else bool(synthetic_regression["passed"])
    )
    native_passed = True
    if native_status == "failed":
        native_passed = False
    if native_status == "verified" and native_result is not None:
        native_metrics = compute_stream_metrics(native_result)
        native_passed = bool(
            native_result["turn_state"] == "completed"
            and native_result["turn_receipt"]["consumed_frames"]
            == len(pcm) // 2
            and native_result["turn_receipt"]["consumed_bytes"] == len(pcm)
            and native_result["native"]["hardware_clock_connected"] is False
            and native_result["native"]["native_sample_time_continuous"] is True
            and native_result["cleanup_ok"]
            and native_metrics["max_openness"] > 0.1
            and native_metrics["final_openness"] == 0.0
        )
    coordinator_passed = (
        coordinator.get("status") == "checked" and bool(coordinator.get("verified"))
    ) or coordinator.get("status") == "unavailable"
    payload = build_report_payload(
        source_kind=source_kind,
        selected=pure,
        pure_metrics=pure_metrics,
        fps=fps,
        synthetic_regression=synthetic_regression,
        native_result=native_result,
        native_status=native_status,
        native_error=native_error,
        coordinator_validation=coordinator,
    )
    native_matches_pure = None
    if native_result is not None:
        native_matches_pure = payload["metrics"]["native"].get(
            "timeline_matches_pure"
        )
        if not native_matches_pure:
            native_passed = False
    payload["metrics"]["selected_stream"]["wav"] = dict(wav_info)
    payload["metrics"]["source_kind"] = source_kind
    payload["metrics"]["duration_ms"] = pure["timeline"]["duration_ms"]
    payload["metrics"]["time_origin"] = pure["timeline"]["time_origin"]
    payload["metrics"]["algorithm"] = pure["timeline"]["algorithm"]
    payload["metrics"]["selected_gates"] = gates
    payload["metrics"]["selected_gates_passed"] = all(gates.values())
    payload["metrics"]["synthetic_regression_passed"] = synthetic_passed
    payload["metrics"]["native_passed"] = native_passed
    payload["metrics"]["coordinator_passed"] = coordinator_passed
    payload["metrics"]["limits"] = list(payload["metrics"]["limits"]) + [
        "timeline retains last 8192 resolution points (bounded); long streams truncate oldest points",
        "cue-only fallback without raw PCM is approximate; engine integration uses raw consumed PCM",
        "fixture timestamps are relative ms from playback start; neutral timeline is absolute clock ms",
        "no browser/real renderer/character asset/hardware audio was exercised",
    ]
    # Include a compact fixture list for both 30/60 fps in metrics for inspection.
    payload["metrics"]["fixture_30fps_summary"] = pure_metrics["fixture_30fps"]
    payload["metrics"]["fixture_60fps_summary"] = pure_metrics["fixture_60fps"]

    ok = all(gates.values()) and synthetic_passed and coordinator_passed
    if native_status == "failed":
        ok = False
    if args.require_native and native_status != "verified":
        ok = False
    output_dir: Optional[Path] = None
    if args.output_dir is not None:
        output_dir = Path(args.output_dir)
        try:
            _write_artifacts(output_dir, payload=payload, fixture=selected_fixture)
        except OutputPathError as exc:
            return EXIT_INPUT_ERROR, {"error": exc.code}
        except Exception:
            return EXIT_INPUT_ERROR, {"error": "output_write_failed"}

    exit_code = EXIT_OK
    if not all(gates.values()) or not synthetic_passed or not coordinator_passed:
        exit_code = EXIT_GATE_FAILED
    if native_status == "failed":
        exit_code = EXIT_NATIVE_ERROR
    if args.require_native and native_status != "verified":
        exit_code = EXIT_NATIVE_ERROR
    if not ok and exit_code == EXIT_OK:
        exit_code = EXIT_GATE_FAILED
    summary = _concise_summary(
        ok=ok and exit_code == EXIT_OK,
        source_kind=source_kind,
        fps=fps,
        selected=pure,
        selected_metrics=pure_metrics,
        gates=gates,
        synthetic_regression=synthetic_regression,
        native_status=native_status,
        native_error=native_error,
        native_matches_pure=native_matches_pure,
        coordinator=coordinator,
        output_dir=output_dir,
    )
    summary["elapsed_ms"] = int(round((time.monotonic() - started) * 1000))
    return exit_code, summary


def build_parser() -> argparse.ArgumentParser:
    parser = SafeArgumentParser(
        description="V08 offline causal lip refinement timeline/fixture CLI"
    )
    parser.add_argument("--input-wav", help="read-only 24 kHz mono PCM16LE WAV")
    parser.add_argument("--output-dir", help="explicit new-artifact output directory")
    parser.add_argument("--fps", type=int, choices=(30, 60), default=30)
    parser.add_argument("--json", action="store_true", dest="json_output")
    parser.add_argument("--offline-only", action="store_true")
    parser.add_argument("--require-native", action="store_true")
    parser.add_argument("--helper-path", help="optional V06 offline helper path")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        code, summary = _run(args)
    except Exception:
        code, summary = EXIT_GATE_FAILED, {"error": "v08_cli_failed"}
    if args.json_output:
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
    else:
        if "error" in summary:
            print(f"V08_LIP_ERROR error={summary['error']}")
        else:
            display_source = "synthetic" if summary["source_kind"] == "synthetic" else "WAV"
            print(
                f"V08_LIP source={display_source} fps={summary['fps']} "
                f"ok={summary['ok']} selected_gates={summary['selected_gates_passed']} "
                f"synthetic={summary['synthetic_regression']['passed'] if summary['synthetic_regression'] else 'not_run'} "
                f"native={summary['native']['status']} native_verified={summary['native']['verified']} "
                f"coordinator={summary['coordinator']['status']}"
            )
            sel = summary["selected"]
            print(
                f"V08_STREAM mode={sel['mode']} frames={sel['input_frames']} "
                f"clock_ms={sel['engine_now_ms']} max_openness={sel['max_openness']} "
                f"mean_openness={sel['mean_openness']} raw_max_rms={sel['raw_max_rms']} "
                f"final_openness={sel['final_openness']}"
            )
            print(
                f"V08_FIXTURE fps={summary['fps']} points={sel['fixture_points']} "
                f"last_ms={sel['fixture_last_ms']} last_value={sel['fixture_last_value']}"
            )
            print(
                f"V08_NATIVE status={summary['native']['status']} "
                f"verified={summary['native']['verified']} "
                f"error={summary['native']['error']} "
                f"timeline_matches_pure={summary['native']['timeline_matches_pure']}"
            )
            print(
                f"V08_COORDINATOR status={summary['coordinator']['status']} "
                f"verified={summary['coordinator']['verified']} "
                f"reason={summary['coordinator']['reason']}"
            )
            if summary["artifacts"]:
                print("V08_OUTPUT files=" + ",".join(summary["artifacts"]))
            if summary["ok"]:
                print("V08_OFFLINE_LIP_OK")
            else:
                print("V08_OFFLINE_LIP_FAILED")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
