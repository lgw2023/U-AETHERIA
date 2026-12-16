#!/usr/bin/env python3
"""V06 macOS native offline audio + silent bidirectional acceptance demo.

Default (no --input-wav): synthetic PCM only; runs native AVFoundation offline
rendering verification, pause/interruption verification, and the synchronous
silent bidirectional V03-input/barge-in scene. No microphone, speaker, hardware
audio device, network, credentials, or dialogue policy are used.

Optional --input-wav <24k mono PCM16LE WAV>: read-only pure offline native
verification of that file (not uploaded, not modified). No bidirectional scene
is run in this mode.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Dict, Optional, Sequence

from native_audio import NativeAudioError
from native_scene import (
    NativeSceneError,
    WavInputError,
    default_synthetic_output_pcm,
    run_bidirectional_silent_scene,
    run_native_pause_resume_verification,
    run_native_pcm_verification,
    run_wav_native_file_verification,
)


def _print_verify(metrics: Dict[str, object]) -> None:
    print(
        "NATIVE_VERIFY"
        f" engine={metrics.get('engine')}"
        f" mode={metrics.get('manual_rendering_mode')}"
        f" device_io=none source={metrics.get('source')}"
        f" sample_rate={metrics.get('sample_rate')}"
        f" input_frames={metrics.get('input_frames')}"
        f" rendered_frames={metrics.get('native_rendered_frames_total')}"
        f" source_frames={metrics.get('source_frames_consumed_total')}"
        f" underrun_fill={metrics.get('underrun_silence_frames_total')}"
        f" paused_fill={metrics.get('paused_silence_frames_total')}"
        f" render_clock_ms={metrics.get('render_clock_ms')}"
        f" source_clock_ms={metrics.get('source_clock_ms')}"
        f" native_sample_time={metrics.get('native_sample_time_before_last')}->{metrics.get('native_sample_time_after_last')}"
        f" sample_time_continuous={metrics.get('native_sample_time_continuous')}"
    )
    print(
        "NATIVE_VERIFY_NATIVE"
        f" native_non_silent_frames={metrics.get('native_non_silent_frames_total')}"
        f" native_peak={metrics.get('native_peak')}"
        f" native_rms={metrics.get('native_rms')}"
        f" max_waveform_error_lsb={metrics.get('native_max_abs_waveform_error_lsb')}"
        f" native_render_calls={metrics.get('native_render_calls')}"
    )
    cleanup = metrics.get("cleanup") if isinstance(metrics.get("cleanup"), dict) else {}
    print(
        "NATIVE_VERIFY_RESULT"
        f" turn_state={metrics.get('turn_state')}"
        f" receipt_consumed_frames={metrics.get('receipt_consumed_frames')}"
        f" receipt_position_ms={metrics.get('receipt_position_ms')}"
        f" max_mouth={metrics.get('max_mouth_openness')}"
        f" final_mouth={metrics.get('final_mouth_openness')}"
        f" cleanup_ok={metrics.get('cleanup_ok')}"
        f" cleanup_errors={cleanup.get('cleanup_errors')}"
        f" helper_exited={cleanup.get('helper_exited')}"
        f" shutdown_acked={cleanup.get('shutdown_acknowledged')}"
    )


def _print_pause(metrics: Dict[str, object]) -> None:
    cleanup = metrics.get("cleanup") if isinstance(metrics.get("cleanup"), dict) else {}
    print(
        "NATIVE_PAUSE_RESUME"
        f" input_frames={metrics.get('input_frames')}"
        f" rendered_frames={metrics.get('native_rendered_frames_total')}"
        f" source_frames={metrics.get('source_frames_consumed_total')}"
        f" paused_fill={metrics.get('paused_silence_frames_total')}"
        f" underrun_fill={metrics.get('underrun_silence_frames_total')}"
        f" render_clock_ms={metrics.get('render_clock_ms')}"
        f" mouth_during_pause={metrics.get('mouth_during_pause')}"
        f" max_mouth={metrics.get('max_mouth_openness')}"
        f" turn_state={metrics.get('turn_state')}"
        f" native_sample_time_after_last={metrics.get('native_sample_time_after_last')}"
        f" cleanup_ok={metrics.get('cleanup_ok')}"
        f" cleanup_errors={cleanup.get('cleanup_errors')}"
    )


def _print_bidirectional(metrics: Dict[str, object]) -> None:
    cleanup = metrics.get("cleanup") if isinstance(metrics.get("cleanup"), dict) else {}
    print(
        "BIDIRECTIONAL_SILENT"
        f" ticks={metrics.get('ticks_total')}"
        f" vad_noise_rejected={metrics.get('vad_counts', {}).get('noise_rejected', 0)}"
        f" speech_start={metrics.get('speech_start_events')}"
        f" speech_end={metrics.get('speech_end_events')}"
        f" barge_interrupted={metrics.get('barge_interrupted_actions')}"
        f" barge_interrupt_count={metrics.get('barge_interrupt_count')}"
        f" first_turn={metrics.get('first_turn_state')}"
        f" second_turn={metrics.get('second_turn_state')}"
    )
    print(
        "BIDIRECTIONAL_MOUTH"
        f" old_max={metrics.get('old_max_mouth_openness')}"
        f" mouth_after_interrupt={metrics.get('mouth_after_interrupt')}"
        f" recovery_max={metrics.get('recovery_max_mouth_openness')}"
        f" final_mouth={metrics.get('final_mouth_openness')}"
        f" late_old_binding={metrics.get('late_old_binding_reason')}"
        f" late_old_transport_dropped={metrics.get('late_old_transport_dropped')}"
        f" scripted_asr_final={metrics.get('scripted_asr_final_count')}"
        f" noise_barge_reasons={metrics.get('barge_ignored_reasons')}"
        f" recovery_barge_reasons={metrics.get('recovery_ignored_reasons')}"
    )
    print(
        "BIDIRECTIONAL_NATIVE"
        f" rendered_frames={metrics.get('native_rendered_frames_total')}"
        f" source_frames={metrics.get('source_frames_consumed_total')}"
        f" source_by_playback={metrics.get('source_frames_by_playback_id')}"
        f" underrun_fill={metrics.get('underrun_silence_frames_total')}"
        f" render_clock_ms={metrics.get('render_clock_ms')}"
        f" discarded_bytes={metrics.get('discarded_bytes_total')}"
        f" native_sample_time_after_last={metrics.get('native_sample_time_after_last')}"
        f" sample_time_continuous={metrics.get('native_sample_time_continuous')}"
        f" hardware_clock_connected={metrics.get('hardware_clock_connected')}"
        f" cleanup_ok={metrics.get('cleanup_ok')}"
        f" cleanup_errors={cleanup.get('cleanup_errors')}"
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V06 macOS native offline audio / silent bidirectional demo"
    )
    parser.add_argument(
        "--native-helper",
        default=None,
        help="explicit compiled helper path (default: spikes/voice/.build_v06/macos_audio_renderer)",
    )
    parser.add_argument(
        "--input-wav",
        default=None,
        help="optional explicit 24 kHz mono PCM16LE WAV for read-only pure offline native verification",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit JSON metrics instead of key=value lines"
    )
    args = parser.parse_args(argv)
    try:
        if args.input_wav is not None:
            metrics = run_wav_native_file_verification(
                args.input_wav, helper_path=args.native_helper
            )
            payload: Dict[str, object] = {"explicit_wav": metrics}
            if args.json:
                print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
            else:
                wav = metrics.get("wav") if isinstance(metrics.get("wav"), dict) else {}
                print(
                    "WAV_SOURCE explicit_wav"
                    f" sample_rate={wav.get('sample_rate')}"
                    f" frames={wav.get('frames')}"
                    f" duration_ms={wav.get('duration_ms')}"
                    f" bytes={wav.get('bytes')}"
                )
                _print_verify(metrics)
                print("V06_OFFLINE_NATIVE_OK")
            return 0

        verify = run_native_pcm_verification(
            default_synthetic_output_pcm(),
            helper_path=args.native_helper,
            source="synthetic",
        )
        pause = run_native_pause_resume_verification(helper_path=args.native_helper)
        bidir = run_bidirectional_silent_scene(helper_path=args.native_helper)
        payload = {"native_verify": verify, "pause_resume": pause, "bidirectional": bidir}
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
        else:
            _print_verify(verify)
            _print_pause(pause)
            _print_bidirectional(bidir)
            print("V06_OFFLINE_NATIVE_OK")
        return 0
    except WavInputError as exc:
        print(f"v06_error=wav_input code={exc.code}", file=sys.stderr)
        return 1
    except NativeSceneError as exc:
        print(f"v06_error=native_scene code={exc.code}", file=sys.stderr)
        return 1
    except NativeAudioError as exc:
        print(f"v06_error=native_audio code={exc.code}", file=sys.stderr)
        return 1
    except Exception:
        print("v06_error=internal", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
