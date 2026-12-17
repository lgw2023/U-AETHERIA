import json
import subprocess
import sys
import unittest
from pathlib import Path

from demo_v11_buffered import DEMO_REPORT_SCHEMA, DEMO_SUMMARY_SCHEMA
from native_audio import DEFAULT_HELPER_PATH
from stability_v11 import STABILITY_REPORT_SCHEMA, run_v11_stability


def _walk_keys(value):
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _walk_keys(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk_keys(child)


class StabilityAndBufferedDemoCliTests(unittest.TestCase):
    def test_short_wall_clock_stability_direct_cli_negative_ppm_and_sanitization(self) -> None:
        report = run_v11_stability(seconds=0.25, input_clock_ppm=200)
        self.assertEqual(report["schema"], STABILITY_REPORT_SCHEMA)
        self.assertTrue(report["ok"], report["pass_conditions"])
        self.assertTrue(report["requested_duration_met"])
        self.assertGreaterEqual(report["monotonic_elapsed_s"], 0.25)
        self.assertGreaterEqual(report["processed_output_ticks"], 12)
        self.assertEqual(
            report["processed_output_ms"],
            report["processed_output_ticks"] * 10,
        )
        self.assertGreater(report["input_chunks_pushed"], 0)
        acct = report["buffer"]["input_accounting"]
        frames = report["buffer"]["frames"]
        self.assertTrue(acct["sample_conservation_ok"])
        self.assertTrue(acct["byte_conservation_ok"])
        self.assertTrue(acct["output_sample_partition_ok"])
        self.assertTrue(acct["clock_accounting_ok"])
        self.assertEqual(acct["overflow_rejections"], 0)
        self.assertEqual(acct["dropped_queued_samples_total"], 0)
        self.assertEqual(frames["underrun_frames_total"], 0)
        self.assertGreater(frames["mapped_output_samples_total"], 0)
        self.assertGreater(
            frames["interpolated_output_samples_total"], 0
        )
        self.assertTrue(report["buffer"]["resampler"]["position_identity_ok"])
        self.assertGreater(
            report["buffer"]["resampler"]["correction_scaled"], 0
        )
        self.assertEqual(
            report["buffer"]["resampler"]["correction_direction"],
            "faster_input_consume_more",
        )
        self.assertLessEqual(
            acct["queue_peak_samples"],
            report["buffer"]["max_queue_samples"],
        )
        self.assertIsNotNone(
            report["buffer_level_after_push_samples"]["min"]
        )
        self.assertLessEqual(
            report["buffer_level_after_push_samples"]["min"],
            report["buffer_level_after_push_samples"]["max"],
        )
        playback = report["playback"]
        self.assertGreaterEqual(playback["turns_started"], 1)
        self.assertGreaterEqual(playback["turns_completed"], 1)
        self.assertEqual(playback["turns_unfinished"], 0)
        self.assertFalse(playback["active_playback_at_end"])
        self.assertTrue(playback["lip_final_zero"])
        self.assertIn(
            "complete_playback_receipts", report["pass_conditions"]
        )
        self.assertIn("lip_activity_valid", report["pass_conditions"])
        self.assertTrue(
            report["pass_conditions"]["complete_playback_receipts"]
        )
        self.assertTrue(report["pass_conditions"]["lip_activity_valid"])
        self.assertGreaterEqual(
            playback["turn_receipts_completed_count"],
            playback["turns_started"],
        )
        self.assertEqual(
            playback["turn_receipts_completed_count"],
            playback["turns_started"],
        )
        self.assertEqual(playback["turn_receipts_other_count"], 0)
        last_receipt = playback["last_completed_receipt"]
        self.assertIsInstance(last_receipt, dict)
        self.assertEqual(last_receipt["state"], "completed")
        self.assertTrue(last_receipt["terminal"])
        self.assertGreater(last_receipt["consumed_frames"], 0)
        self.assertGreater(
            playback["turn_receipts_completed_consumed_frames_total"], 0
        )
        self.assertGreater(report["events"]["lip_audio_count"], 0)
        self.assertGreater(report["events"]["lip_max_value"], 0.0)
        self.assertGreaterEqual(
            report["events"]["lip_reset_count"],
            playback["turns_completed"],
        )
        self.assertEqual(
            playback["lip_audio_events"],
            report["events"]["lip_audio_count"],
        )
        self.assertEqual(
            playback["lip_reset_events"],
            report["events"]["lip_reset_count"],
        )
        self.assertEqual(report["events"]["error_count"], 0)
        self.assertEqual(report["events"]["asr_opened_total"], 0)
        self.assertGreater(report["events"]["lip_reset_count"], 0)
        self.assertEqual(report["exceptions"], [])
        self.assertTrue(report["cleanup"]["cleanup_ok"])
        self.assertTrue(report["cleanup"]["session_closed"])
        self.assertTrue(report["cleanup"]["transport_closed"])
        self.assertFalse(report["transport"]["retains_history"])
        self.assertEqual(report["transport"]["active_segments"], 0)
        self.assertLessEqual(
            report["transport"]["max_active_segments_observed"], 1
        )
        self.assertFalse(report["asr_transport"]["retains_history"])
        self.assertEqual(report["asr_transport"]["opened_total"], 0)
        self.assertGreater(report["resource"]["maxrss_kib"], 0)
        self.assertGreaterEqual(report["resource"]["cpu_total_s"], 0)
        self.assertTrue(all(report["pass_conditions"].values()))
        # Sanitized: no raw audio/payload keys or local absolute paths.
        keys = set(_walk_keys(report))
        for forbidden_key in (
            "pcm",
            "pcm_bytes",
            "raw_pcm",
            "helper_path",
            "helper_info",
            "path",
            "credential",
            "credentials",
        ):
            self.assertNotIn(forbidden_key, keys)
        dumped = json.dumps(report, ensure_ascii=False)
        for forbidden in (
            "/Volumes",
            "/Users",
            "macos_audio_renderer",
            "DASHSCOPE",
            "live01",
            "live-final",
        ):
            self.assertNotIn(forbidden, dumped)

        # CLI must run independently and emit a sanitized passing JSON report.
        stability = str(Path(__file__).with_name("stability_v11.py"))
        proc = subprocess.run(
            [
                sys.executable,
                stability,
                "--seconds",
                "0.2",
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_report = json.loads(proc.stdout)
        self.assertEqual(cli_report["schema"], STABILITY_REPORT_SCHEMA)
        self.assertTrue(cli_report["ok"], cli_report["pass_conditions"])
        self.assertGreaterEqual(cli_report["monotonic_elapsed_s"], 0.2)
        self.assertTrue(
            cli_report["cleanup"]["cleanup_ok"]
        )
        self.assertEqual(cli_report["exceptions"], [])
        self.assertTrue(
            cli_report["pass_conditions"][
                "complete_playback_receipts"
            ]
        )
        self.assertTrue(
            cli_report["pass_conditions"]["lip_activity_valid"]
        )
        for forbidden in (
            "/Volumes",
            "/Users",
            "helper_path",
            '"pcm"',
            "DASHSCOPE",
        ):
            self.assertNotIn(forbidden, proc.stdout)

        # Negative skew direction is explicit and corrected over a short run.
        neg = run_v11_stability(seconds=0.15, input_clock_ppm=-200)
        self.assertTrue(neg["ok"], neg["pass_conditions"])
        self.assertEqual(neg["schema"], STABILITY_REPORT_SCHEMA)
        self.assertLess(
            neg["buffer"]["resampler"]["correction_scaled"], 0
        )
        self.assertEqual(
            neg["buffer"]["resampler"]["correction_direction"],
            "slower_input_consume_less",
        )
        self.assertEqual(
            neg["buffer"]["frames"]["underrun_frames_total"], 0
        )
        self.assertTrue(
            neg["buffer"]["input_accounting"]["sample_conservation_ok"]
        )
        self.assertTrue(
            neg["buffer"]["input_accounting"]["byte_conservation_ok"]
        )
        self.assertTrue(neg["cleanup"]["cleanup_ok"])

    def test_v11_demo_cli_pure_missing_native_mutual_exclusion_O_and_native(self) -> None:
        demo = str(Path(__file__).with_name("demo_v11_buffered.py"))
        helper = Path(DEFAULT_HELPER_PATH)
        missing = str(
            Path(__file__).with_name(
                "v11-nonexistent-helper-for-cli-test"
            )
        )
        mutual = subprocess.run(
            [
                sys.executable,
                demo,
                "--offline-only",
                "--require-native",
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(mutual.returncode, 2)
        helper_without_native = subprocess.run(
            [
                sys.executable,
                demo,
                "--helper-path",
                str(helper),
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(helper_without_native.returncode, 2)

        pure = subprocess.run(
            [sys.executable, demo, "--offline-only", "--json"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(pure.returncode, 0, pure.stderr)
        pure_report = json.loads(pure.stdout)
        self.assertEqual(pure_report["schema"], DEMO_REPORT_SCHEMA)
        self.assertTrue(pure_report["ok"])
        self.assertEqual(pure_report["backend"], "python_silent")
        pure_summary = pure_report["summary"]
        self.assertEqual(pure_summary["schema"], DEMO_SUMMARY_SCHEMA)
        self.assertEqual(
            pure_summary["double_talk"]["events"]["barge_interrupt_count"], 1
        )
        self.assertEqual(
            pure_summary["double_talk"]["events"]["first_barge_ms"], 140.0
        )
        self.assertEqual(
            pure_summary["double_talk"]["interrupted_receipt"]["consumed_frames"],
            3360,
        )
        self.assertIn(
            "SYNTH_V11_NEAR_FINAL",
            pure_summary["double_talk"]["events"]["transcript_texts"],
        )
        self.assertEqual(
            pure_summary["recovery"]["receipt"]["state"], "completed"
        )
        self.assertEqual(
            pure_summary["recovery"]["receipt"]["consumed_frames"], 2400
        )
        self.assertEqual(
            pure_summary["recovery"]["events"]["barge_interrupt_count"], 0
        )
        self.assertEqual(pure_summary["lip"]["final_value"], 0.0)
        self.assertEqual(pure_summary["lip"]["final_state"], "reset")
        self.assertGreater(pure_summary["lip"]["max_value"], 0.0)
        self.assertEqual(
            pure_summary["buffer"]["frames"]["rendered_total"], 40
        )
        self.assertEqual(
            pure_summary["buffer"]["frames"]["mapped_output_samples_total"],
            6400,
        )
        self.assertEqual(
            pure_summary["input_chunking"]["odd_tail_bytes_dropped"], 1
        )
        self.assertTrue(
            pure_summary["buffer"]["input_accounting"][
                "sample_conservation_ok"
            ]
        )
        self.assertTrue(
            pure_summary["buffer"]["input_accounting"]["byte_conservation_ok"]
        )
        self.assertEqual(
            pure_summary["v10_render_reference"]["echo"]["processed_frames"],
            40,
        )
        self.assertTrue(
            pure_summary["v10_render_reference"]["clock"]["unified"]
        )
        self.assertTrue(pure_summary["cleanup"]["session_closed"])
        self.assertEqual(
            pure_summary["cleanup"]["close_errors"], 0
        )

        missing_proc = subprocess.run(
            [
                sys.executable,
                demo,
                "--require-native",
                "--helper-path",
                missing,
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(missing_proc.returncode, 3, missing_proc.stderr)
        missing_report = json.loads(missing_proc.stdout)
        self.assertFalse(missing_report["ok"])
        self.assertEqual(
            missing_report["backend"], "v06_native_silent"
        )
        self.assertIsNone(missing_report["summary"])
        self.assertNotIn('"ok": true', missing_proc.stdout.lower())

        optimized = subprocess.run(
            [
                sys.executable,
                "-O",
                demo,
                "--require-native",
                "--helper-path",
                missing,
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(optimized.returncode, 3, optimized.stderr)
        self.assertFalse(json.loads(optimized.stdout)["ok"])

        self.assertTrue(
            helper.exists(),
            "V06 native helper must be built for V11 native demo test",
        )
        native = subprocess.run(
            [
                sys.executable,
                demo,
                "--require-native",
                "--helper-path",
                str(helper),
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(native.returncode, 0, native.stderr)
        native_report = json.loads(native.stdout)
        self.assertTrue(native_report["ok"])
        self.assertEqual(
            native_report["backend"], "v06_native_silent"
        )
        native_summary = native_report["summary"]
        self.assertEqual(
            native_summary["double_talk"]["events"][
                "barge_interrupt_count"
            ],
            1,
        )
        self.assertEqual(
            native_summary["recovery"]["receipt"]["state"], "completed"
        )
        self.assertEqual(native_summary["lip"]["final_value"], 0.0)
        native_cleanup = native_summary["cleanup"]["native_cleanup"]
        self.assertTrue(native_cleanup["helper_started"])
        self.assertTrue(native_cleanup["helper_exited"])
        self.assertEqual(native_cleanup["helper_exit_code"], 0)
        self.assertTrue(native_cleanup["shutdown_acknowledged"])
        self.assertTrue(native_cleanup["pipes_closed"])
        self.assertEqual(native_cleanup["cleanup_errors"], 0)
        self.assertFalse(native_cleanup["aborted"])
        self.assertTrue(native_cleanup["queue_empty"])
        native_metrics = native_summary["cleanup"][
            "native_metrics_after_close"
        ]
        self.assertTrue(native_metrics["native_sample_time_continuous"])
        self.assertEqual(
            native_metrics["native_sample_time_mismatch_count"], 0
        )
        self.assertEqual(
            native_metrics["native_max_abs_waveform_error_lsb"], 0
        )
        self.assertFalse(native_metrics["failed"])
        for raw in (pure.stdout, native.stdout):
            for forbidden in (
                "/Volumes",
                "helper_path",
                "helper_info",
                "macos_audio_renderer",
                '"pcm"',
                "DASHSCOPE",
                "live01",
            ):
                self.assertNotIn(forbidden, raw)

    def test_readme_v11_example_runs_offline_and_closes(self) -> None:
        readme = Path(__file__).with_name("README.md").read_text(
            encoding="utf-8"
        )
        marker = (
            "## 16. V11 不定长缓冲适配、显式时钟偏差与离线连续稳定性"
            "（在 V10 上增量）"
        )
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
        start = section.index("```python")
        start = section.index("\n", start) + 1
        end = section.index("```", start)
        code = section[start:end]
        namespace = {"__name__": "__readme_v11_example__"}
        exec(compile(code, "README.md#v11", "exec"), namespace)
        session = namespace.get("session")
        self.assertIsNotNone(session)
        self.assertTrue(session.closed)
        self.assertEqual(session.diagnostics()["close_errors"], 0)
        self.assertIsInstance(namespace.get("events"), list)


if __name__ == "__main__":
    unittest.main()
