import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from echo_canceller import SAMPLE_RATE
from echo_eval import synthetic_voice_pcm
from echo_scene import EchoSceneError, run_echo_barge_silent_scene
import demo_v07_echo_barge as demo_cli
from native_audio import (
    DEFAULT_HELPER_PATH,
    MacOSNativeAudioOutput,
    NativeAudioError,
    NativeAudioUnavailableError,
)
from native_scene import FMT24
from synthetic import tone_pcm

NATIVE_READY = os.access(DEFAULT_HELPER_PATH, os.X_OK)
SCRIPT_PATH = str(Path(__file__).resolve().parent / "demo_v07_echo_barge.py")
CACHE_DIR = str(Path(__file__).resolve().parent / ".build_v06")


class NativeObserverTests(unittest.TestCase):
    @unittest.skipUnless(NATIVE_READY, "V06 native helper not built")
    def test_rendered_observer_reports_actual_full_chunks_including_fill_and_pause(self):
        chunks = []
        sink = MacOSNativeAudioOutput(FMT24, rendered_observer=chunks.append)
        try:
            # 25 ms source = 600 frames @24k = 2.5 ticks -> 120-frame underrun fill
            pcm = tone_pcm(25, freq_hz=440.0, amplitude=0.3, sample_rate=24000)
            self.assertEqual(len(pcm), 600 * 2)
            sink.enqueue(7, 0, pcm)
            block1 = sink.advance(10)
            self.assertEqual(len(block1), 1)
            self.assertEqual(block1[0].frames, 240)
            self.assertEqual(len(chunks), 1)
            c1 = chunks[0]
            self.assertEqual(c1.frames, 240)
            self.assertEqual(c1.sample_time_before, 0)
            self.assertEqual(c1.sample_time_after, 240)
            self.assertEqual(c1.playback_id, 7)
            self.assertEqual(c1.source_frames, 240)
            self.assertEqual(c1.pcm, pcm[: 240 * 2])

            # Pause tick: observer gets actual rendered full silence, source kept.
            sink.pause()
            self.assertEqual(sink.advance(10), [])
            self.assertEqual(len(chunks), 2)
            c2 = chunks[1]
            self.assertEqual(c2.frames, 240)
            self.assertEqual(c2.sample_time_before, 240)
            self.assertEqual(c2.sample_time_after, 480)
            self.assertEqual(c2.source_frames, 0)
            self.assertIsNone(c2.playback_id)
            self.assertEqual(c2.pcm, b"\x00\x00" * 240)
            self.assertEqual(sink.pending_bytes(), len(pcm) - 240 * 2)
            sink.resume()

            # Second active tick consumes the next 240 source frames.
            block3 = sink.advance(10)
            self.assertEqual(len(block3), 1)
            self.assertEqual(block3[0].frames, 240)
            self.assertEqual(len(chunks), 3)
            c3 = chunks[2]
            self.assertEqual(c3.pcm, pcm[240 * 2 : 480 * 2])
            self.assertEqual(c3.sample_time_before, 480)
            self.assertEqual(c3.sample_time_after, 720)
            self.assertEqual(c3.source_frames, 240)

            # Last tick: remaining 120 source frames + 120 fill frames, full PCM.
            block4 = sink.advance(10)
            self.assertEqual(len(block4), 1)
            self.assertEqual(block4[0].frames, 120)
            self.assertEqual(len(chunks), 4)
            c4 = chunks[3]
            self.assertEqual(c4.frames, 240)
            self.assertEqual(c4.sample_time_before, 720)
            self.assertEqual(c4.sample_time_after, 960)
            self.assertEqual(c4.source_frames, 120)
            self.assertEqual(c4.pcm, pcm[480 * 2 :] + b"\x00\x00" * 120)
            self.assertEqual(sink.rendered_frames_total, 960)
            self.assertEqual(sum(c.frames for c in chunks), 960)
            self.assertTrue(sink.native_metrics()["native_sample_time_continuous"])
            self.assertFalse(sink.native_metrics()["hardware_clock_connected"])
        finally:
            sink.close()
        cleanup = sink.cleanup_metrics()
        self.assertTrue(cleanup["helper_exited"])
        self.assertTrue(cleanup["pipes_closed"])
        self.assertEqual(cleanup["cleanup_errors"], 0)

    @unittest.skipUnless(NATIVE_READY, "V06 native helper not built")
    def test_default_observer_none_does_not_collect_full_rendered_chunks(self):
        # With rendered_observer=None (default V06 path), no per-chunk
        # NativeRenderedChunk/PCM collection may happen even for a long advance
        # that renders many fill-silence chunks.
        pcm = tone_pcm(10, freq_hz=330.0, amplitude=0.25, sample_rate=24000)
        with mock.patch(
            "native_audio.NativeRenderedChunk",
            side_effect=AssertionError("observer None must not collect chunks"),
        ):
            sink = MacOSNativeAudioOutput(FMT24, max_render_frames=240)
            try:
                sink.enqueue(1, 0, pcm)
                blocks = sink.advance(200)  # 4800 frames = 20 chunks, lots of fill
                self.assertEqual(len(blocks), 1)
                self.assertEqual(sink.rendered_frames_total, 4800)
                self.assertTrue(sink.native_metrics()["native_sample_time_continuous"])
            finally:
                sink.close()
        cleanup = sink.cleanup_metrics()
        self.assertTrue(cleanup["helper_exited"])
        self.assertTrue(cleanup["pipes_closed"])
        self.assertEqual(cleanup["cleanup_errors"], 0)

    @unittest.skipUnless(NATIVE_READY, "V06 native helper not built")
    def test_observer_validation_and_callback_failure_cleanup(self):
        with self.assertRaises(TypeError):
            MacOSNativeAudioOutput(FMT24, rendered_observer="not-callable")  # type: ignore[arg-type]

        def bad_observer(chunk):
            raise RuntimeError("secret-observer-detail")

        sink = MacOSNativeAudioOutput(FMT24, rendered_observer=bad_observer)
        pcm = tone_pcm(10, freq_hz=440.0, amplitude=0.2, sample_rate=24000)
        sink.enqueue(1, 0, pcm)
        with self.assertRaises(NativeAudioError) as ctx:
            sink.advance(10)
        self.assertEqual(ctx.exception.code, "native_render_observer_failed")
        self.assertNotIn("secret", str(ctx.exception))
        self.assertEqual(sink.failed_code, "native_render_observer_failed")
        sink.close()
        cleanup = sink.cleanup_metrics()
        self.assertTrue(cleanup["helper_exited"])
        self.assertTrue(cleanup["pipes_closed"])
        self.assertEqual(cleanup["cleanup_errors"], 0)


class EchoSceneTests(unittest.TestCase):
    @unittest.skipUnless(NATIVE_READY, "V06 native helper not built")
    def test_native_silent_scene_echo_only_doubletalk_recovery_and_near_only(self):
        metrics = run_echo_barge_silent_scene()
        self.assertTrue(metrics["gates"]["passed"], metrics["gates"])
        self.assertEqual(metrics["gates"]["failed"], [])
        self.assertTrue(metrics["cleanup_ok"])
        self.assertEqual(metrics["cleanup"]["cleanup_errors"], 0)
        self.assertTrue(metrics["cleanup"]["helper_exited"])
        self.assertTrue(metrics["cleanup"]["pipes_closed"])
        self.assertTrue(metrics["cleanup"]["processor"]["closed"])
        self.assertFalse(metrics["cleanup"]["processor"]["buffers_allocated"])
        self.assertIn("no hardware", metrics["device_boundary"])
        self.assertIn("no real-device AEC", metrics["device_boundary"])
        self.assertIn("not speech-recognition accuracy", metrics["scripted_asr_note"])

        ref = metrics["reference"]
        self.assertTrue(ref["never_unplayed_queue"])
        self.assertIn("rendered_observer", ref["source"])
        self.assertEqual(ref["rendered_chunks_observed"], 170)
        self.assertEqual(ref["rendered_frames_24k"], 40800)
        self.assertEqual(ref["resampled_frames_16k"], 27200)
        self.assertEqual(ref["resampled_ticks_16k"], 170)
        self.assertEqual(ref["native_sample_time_after_last"], 40800)
        self.assertTrue(ref["native_sample_time_continuous"])
        self.assertFalse(ref["hardware_clock_connected"])
        self.assertEqual(metrics["barge_interrupt_count"], 2)
        self.assertEqual(len(metrics["barge_interrupt_playbacks"]), 2)

        phases = metrics["phases"]
        a = phases["phase_a_echo_only"]
        self.assertEqual(a["turn_state"], "completed")
        self.assertEqual(a["raw_vad"]["speech_start_count"], 2)
        self.assertEqual(a["processed_vad"]["speech_start_count"], 0)
        self.assertGreaterEqual(a["processed_vad"]["noise_rejected_count"], 1)
        self.assertGreaterEqual(a["baseline_barge_interrupts"], 1)
        self.assertEqual(a["processed_barge_interrupt_count"], 0)
        self.assertEqual(a["processed_scripted_asr_final_count"], 0)
        self.assertEqual(a["ticks_run"], 61)
        self.assertEqual(a["underrun_fill_frames"], 120)
        self.assertEqual(a["paused_fill_frames"], 480)
        self.assertEqual(a["source_frames_consumed"], 14040)
        self.assertEqual(a["paused_ticks"], 2)
        self.assertEqual(a["mouth_during_pause"], 0.0)
        self.assertGreater(a["max_mouth_openness"], 0.0)
        self.assertEqual(a["final_mouth_openness"], 0.0)

        b = phases["phase_b_double_talk"]
        self.assertEqual(b["turn_state"], "interrupted")
        self.assertEqual(b["near_end"]["frames"], 4800)
        self.assertLess(b["raw_vad"]["first_speech_start_ms"], 300.0)
        self.assertGreaterEqual(b["processed_vad"]["first_speech_start_ms"], 300.0)
        self.assertEqual(b["processed_confirmation_latency_ms"], 40.0)
        self.assertEqual(b["processed_barge_interrupt_count"], 1)
        self.assertGreaterEqual(b["baseline_barge_interrupts"], 1)
        self.assertEqual(b["mouth_after_interrupt"], 0.0)
        self.assertEqual(b["final_mouth_openness"], 0.0)
        self.assertEqual(b["queue_pending_bytes_after_interrupt"], 0)
        self.assertGreater(b["discarded_bytes_total_after_interrupt"], 0)
        self.assertLess(b["first_playback_frames_consumed"], 14400)
        self.assertTrue(
            any(
                o["action"] == "ignored" and o["reason"] == "already_triggered"
                for o in b["processed_barge_outcomes"]
            )
        )

        c = phases["phase_c_recovery"]
        self.assertEqual(c["turn_state"], "completed")
        self.assertEqual(c["receipt_consumed_frames"], 8400)
        self.assertEqual(c["processed_vad"]["speech_start_count"], 0)
        self.assertGreater(c["raw_vad"]["speech_start_count"], 0)
        self.assertEqual(c["processed_barge_interrupt_count"], 0)
        self.assertEqual(c["late_old_binding_action"], "ignored")
        self.assertEqual(c["late_old_binding_reason"], "stale_binding")
        self.assertEqual(c["late_old_transport_dropped_total_delta"], 3)
        self.assertTrue(c["old_echo_tail_crosses_generation"])
        self.assertGreater(c["old_echo_tail_span_ms"], 10.0)
        self.assertGreater(c["max_mouth_openness"], 0.0)
        self.assertEqual(c["final_mouth_openness"], 0.0)

        d = phases["phase_d_near_end_only"]
        self.assertEqual(d["turn_state"], "interrupted")
        self.assertEqual(d["processed_barge_interrupt_count"], 1)
        self.assertGreaterEqual(d["raw_vad"]["speech_start_count"], 1)
        self.assertGreaterEqual(d["processed_vad"]["speech_start_count"], 1)
        self.assertGreaterEqual(d["processed_vad"]["first_speech_start_ms"], 100.0)
        self.assertEqual(d["processed_confirmation_latency_ms"], 40.0)
        self.assertEqual(d["mouth_after_interrupt"], 0.0)
        self.assertEqual(d["final_mouth_openness"], 0.0)
        self.assertGreaterEqual(d["processed_scripted_asr_final_count"], 1)
        self.assertEqual(d["queue_pending_bytes_after_interrupt"], 0)
        self.assertLess(d["first_playback_frames_consumed"], 9600)

        # Total source/render accounting across all phases.
        self.assertEqual(
            metrics["native_rendered_frames_total"],
            metrics["source_frames_consumed_total"]
            + metrics["underrun_silence_frames_total"]
            + metrics["paused_silence_frames_total"],
        )

    def test_native_unavailable_is_explicit_no_fake_scene(self):
        cache_dir = Path(CACHE_DIR)
        cache_dir.mkdir(parents=True, exist_ok=True)
        missing = cache_dir / "missing_helper_for_v07"
        with self.assertRaises(NativeAudioUnavailableError):
            run_echo_barge_silent_scene(helper_path=str(missing))

    def test_cli_missing_helper_returns_three_and_marks_native_unavailable(self):
        fake_matrix = {
            "mode": "full_synthetic_matrix",
            "source": "synthetic",
            "gates": {"passed": True, "failed": []},
            "echo_only": [],
            "double_talk": [],
            "near_end_only": {},
            "short_noise": {},
        }
        out = io.StringIO()
        cache_dir = Path(CACHE_DIR)
        cache_dir.mkdir(parents=True, exist_ok=True)
        missing = str(cache_dir / "missing_helper_for_v07_cli")
        with mock.patch.object(demo_cli, "run_audio_matrix", return_value=fake_matrix):
            with contextlib.redirect_stdout(out):
                code = demo_cli.main(
                    ["--json", "--native-helper", missing]
                )
        self.assertEqual(code, 3)
        payload = json.loads(out.getvalue())
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"], "native_unavailable")
        self.assertEqual(payload["exit_code"], 3)


class V07CliTests(unittest.TestCase):
    @unittest.skipUnless(NATIVE_READY, "V06 native helper not built")
    def test_cli_synthetic_json_success_concise_metrics(self):
        proc = subprocess.run(
            [sys.executable, SCRIPT_PATH, "--json"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["ok"])
        self.assertTrue(data["gates"]["passed"])
        self.assertEqual(data["schema"], "v07-cli-1")
        self.assertEqual(data["mode"], "synthetic_matrix_and_native_scene")
        self.assertIn("audio_matrix", data)
        self.assertIn("native_scene", data)
        self.assertEqual(len(data["audio_matrix"]["echo_only"]), 5)
        self.assertEqual(len(data["audio_matrix"]["double_talk"]), 5)
        self.assertTrue(data["audio_matrix"]["near_end_only"]["processed_speech_start_count"] >= 1)
        self.assertEqual(data["audio_matrix"]["short_noise"]["processed_speech_start_count"], 0)
        colored = data["audio_matrix"]["colored_leading_silence"]
        self.assertEqual(colored["leading_silence_rms"], 0.0)
        self.assertTrue(colored["echo_unprocessed_false_barge_trigger"])
        self.assertFalse(colored["echo_processed_false_barge_trigger"])
        self.assertGreaterEqual(colored["echo_erle_db"], 15.0)
        self.assertTrue(colored["double_talk_processed_detected_near_end"])
        phases = data["native_scene"]["phases"]
        self.assertEqual(set(phases), {
            "phase_a_echo_only",
            "phase_b_double_talk",
            "phase_c_recovery",
            "phase_d_near_end_only",
        })
        self.assertEqual(data["native_scene"]["barge_interrupt_count"], 2)
        self.assertTrue(data["native_scene"]["cleanup_ok"])
        # Concise JSON must not include raw audio payloads or private paths.
        serialized = proc.stdout
        self.assertNotIn("V07_A_ECHO_ONLY", serialized)
        self.assertNotIn(str(Path.home()), serialized)

    def test_cli_input_wav_readonly_compact_and_invalid_wav_codes(self):
        cache_dir = Path(CACHE_DIR)
        cache_dir.mkdir(parents=True, exist_ok=True)
        frames = 19200  # 800 ms at 24k, divisible by 3 for exact resample
        pcm24 = synthetic_voice_pcm(
            frames, sample_rate=24000, seed=31, amp=0.35, env_hz=(2.3, 4.7)
        )
        with tempfile.TemporaryDirectory(dir=str(cache_dir)) as tmp:
            wav_path = os.path.join(tmp, "synthetic_remote_24k.wav")
            with wave.open(wav_path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(24000)
                wav.writeframes(pcm24)
            with open(wav_path, "rb") as handle:
                before = hashlib.sha256(handle.read()).hexdigest()
            proc = subprocess.run(
                [sys.executable, SCRIPT_PATH, "--input-wav", wav_path, "--json"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            with open(wav_path, "rb") as handle:
                after = hashlib.sha256(handle.read()).hexdigest()
            self.assertEqual(before, after)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["ok"])
            self.assertEqual(data["mode"], "input_wav_compact_matrix")
            self.assertIsNone(data["native_scene"])
            self.assertIn("not run", data["native_scene_note"])
            matrix = data["audio_matrix"]
            self.assertEqual(matrix["source"], "explicit_wav")
            self.assertEqual(matrix["remote"]["wav"]["sample_rate"], 24000)
            self.assertEqual(matrix["remote"]["wav"]["resampled_sample_rate"], 16000)
            self.assertEqual(matrix["remote"]["wav"]["resampled_frames"], 12800)
            self.assertIn(
                "existing_asr_probe_resample_24k_to_16k",
                matrix["remote"]["wav"]["resampler"],
            )
            self.assertEqual(len(matrix["echo_only"]), 1)
            self.assertEqual(len(matrix["double_talk"]), 1)
            self.assertTrue(matrix["gates"]["passed"])

            bad_path = os.path.join(tmp, "bad.wav")
            with open(bad_path, "wb") as handle:
                handle.write(b"not a wave file")
            bad_proc = subprocess.run(
                [sys.executable, SCRIPT_PATH, "--input-wav", bad_path, "--json"],
                capture_output=True,
                text=True,
                timeout=20,
            )
            self.assertEqual(bad_proc.returncode, 2)
            bad = json.loads(bad_proc.stdout)
            self.assertFalse(bad["ok"])
            self.assertEqual(bad["error"], "wav_input")
            self.assertEqual(bad["exit_code"], 2)
            self.assertNotIn("bad.wav", bad_proc.stdout)


    @unittest.skipUnless(
        all(
            os.access(
                str(
                    Path(__file__).resolve().parent
                    / ".build_v06"
                    / "v07-checked-wav"
                    / name
                ),
                os.R_OK,
            )
            for name in ("live01.wav", "live-final.wav")
        ),
        "optional gitignored V07 checked WAV development materials not present",
    )
    def test_optional_checked_wav_materials_pass_input_wav_cli(self):
        # Gitignored development regression fixtures (fixed synthetic-text
        # V04 Momo copies), not independent generalization proof. Read-only.
        wav_dir = (
            Path(__file__).resolve().parent / ".build_v06" / "v07-checked-wav"
        )
        for name in ("live01.wav", "live-final.wav"):
            path = wav_dir / name
            with open(path, "rb") as handle:
                before = hashlib.sha256(handle.read()).hexdigest()
            proc = subprocess.run(
                [
                    sys.executable,
                    SCRIPT_PATH,
                    "--input-wav",
                    str(path),
                    "--json",
                ],
                capture_output=True,
                text=True,
                timeout=60,
            )
            with open(path, "rb") as handle:
                after = hashlib.sha256(handle.read()).hexdigest()
            self.assertEqual(before, after, name)
            self.assertEqual(proc.returncode, 0, name + " " + proc.stderr)
            data = json.loads(proc.stdout)
            self.assertTrue(data["ok"], name)
            self.assertTrue(data["gates"]["passed"], name)
            self.assertEqual(data["mode"], "input_wav_compact_matrix")
            self.assertIsNone(data["native_scene"])
            matrix = data["audio_matrix"]
            self.assertTrue(matrix["gates"]["passed"], name)
            echo = matrix["echo_only"][0]
            self.assertFalse(echo["processed_false_barge_trigger"], name)
            self.assertEqual(echo["processed_vad"]["speech_start_count"], 0, name)
            self.assertGreaterEqual(echo["erle_db"], 15.0, name)
            dt = matrix["double_talk"][0]
            self.assertTrue(dt["processed_detected_near_end"], name)
            self.assertFalse(dt["processed_false_trigger_before_near_end"], name)
            latency = dt["processed_confirmation_latency_ms"]
            self.assertIsNotNone(latency, name)
            self.assertGreaterEqual(latency, 0.0, name)
            self.assertLessEqual(latency, 120.0, name)
            self.assertGreaterEqual(dt["near_end_correlation"], 0.85, name)
            self.assertGreaterEqual(dt["processed_to_near_energy_ratio"], 0.75, name)
            self.assertLessEqual(dt["processed_to_near_energy_ratio"], 1.30, name)
            self.assertGreaterEqual(dt["near_end_projection_gain_db"], -1.5, name)
            self.assertLessEqual(dt["near_end_projection_gain_db"], 1.5, name)
            self.assertNotIn(str(path), proc.stdout)


if __name__ == "__main__":
    unittest.main()
