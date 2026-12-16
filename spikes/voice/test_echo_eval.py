import hashlib
import math
import os
import struct
import tempfile
import unittest
import wave

from echo_eval import (
    ECHO_ONLY_ROWS,
    SyntheticEchoChannel,
    evaluate_echo_only,
    load_remote_wav_16k_readonly,
    pcm_to_float_samples,
    run_audio_matrix,
    synthetic_colored_speech_pcm,
    synthetic_voice_pcm,
)


class EchoEvalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.remote = synthetic_voice_pcm(
            12800, sample_rate=16000, seed=1, amp=0.35, env_hz=(2.3, 4.7)
        )
        cls.matrix = run_audio_matrix(cls.remote)

    def test_synthetic_streams_are_independent_broadband_not_single_tone(self):
        near = synthetic_voice_pcm(
            12800, sample_rate=16000, seed=9, amp=0.32, env_hz=(3.7, 5.9)
        )
        self.assertNotEqual(self.remote, near)
        remote_samples = pcm_to_float_samples(self.remote)
        near_samples = pcm_to_float_samples(near)
        # both have nonzero energy and are not pure tones: nonzero lag
        # autocorrelation plus low spectral concentration via zero crossings.
        self.assertGreater(sum(v * v for v in remote_samples), 1.0)
        self.assertGreater(sum(v * v for v in near_samples), 1.0)
        # count sign changes; a low single tone (<500 Hz) would have <100
        # crossings over 0.8 s while broadband streams have many.
        for samples in (remote_samples, near_samples):
            crossings = sum(
                1
                for i in range(1, len(samples))
                if (samples[i - 1] >= 0) != (samples[i] >= 0)
            )
            self.assertGreater(crossings, 1000)

    def test_synthetic_echo_channel_is_causal_fractional_gain_and_bounded(self):
        sr = 16000
        ch = SyntheticEchoChannel(
            sample_rate=sr,
            delay_ms=12.5,
            gain=0.5,
            taps=((0.0, 1.0), (5.0, 0.2)),
            noise_amp=0.0,
            seed=1,
        )
        # Impulse at ref[200]; 12.5 ms at 16 kHz = 200 samples delay, so the
        # main tap echoes at output[400], multipath (+5 ms=80 samples) at 480.
        ref = [0.0] * 600
        ref[200] = 1.0
        out = ch.process(ref)
        self.assertTrue(all(v == 0.0 for v in out[:400]))
        self.assertAlmostEqual(out[400], 0.5, places=6)
        self.assertAlmostEqual(out[480], 0.1, places=6)
        self.assertGreater(ch.max_delay_ms, 17.0)
        self.assertLess(ch.max_delay_ms, 18.0)
        with self.assertRaises(ValueError):
            SyntheticEchoChannel(delay_ms=0.0, gain=0.5)
        with self.assertRaises(ValueError):
            SyntheticEchoChannel(delay_ms=0.01, gain=0.5)  # < 1 sample

    def test_echo_only_matrix_suppression_zero_false_trigger_and_baseline(self):
        gates = self.matrix["gates"]
        self.assertTrue(gates["passed"], gates)
        self.assertEqual(len(self.matrix["echo_only"]), len(ECHO_ONLY_ROWS))
        for row in self.matrix["echo_only"]:
            self.assertEqual(row["sample_rate"], 16000)
            self.assertEqual(row["analysis_window"]["samples"], row["total_samples"])
            self.assertEqual(row["total_samples"], 12800)
            self.assertTrue(row["unprocessed_false_barge_trigger"], row["name"])
            self.assertFalse(row["processed_false_barge_trigger"], row["name"])
            self.assertEqual(
                row["vad"]["processed"]["speech_start_count"], 0, row["name"]
            )
            self.assertGreaterEqual(row["erle_db"], 12.0, row["name"])
            if row["typical"]:
                self.assertGreaterEqual(row["erle_db"], 15.0, row["name"])
            self.assertGreater(row["unprocessed_energy"], row["processed_energy"])
        # multiple unknown non-integer delays, gains, noise and multipath rows
        delays = {r["channel"]["delay_ms"] for r in self.matrix["echo_only"]}
        gains = {r["channel"]["gain"] for r in self.matrix["echo_only"]}
        noise = {r["channel"]["noise_amp"] for r in self.matrix["echo_only"]}
        self.assertTrue(all(isinstance(d, float) and d % 1 != 0 for d in delays))
        self.assertGreaterEqual(len(delays), 4)
        self.assertGreaterEqual(len(gains), 4)
        self.assertGreaterEqual(len(noise), 4)
        self.assertTrue(
            any(len(r["channel"]["taps"]) >= 3 for r in self.matrix["echo_only"])
        )

    def test_double_talk_detection_latency_near_end_protection_and_baseline(self):
        self.assertEqual(len(self.matrix["double_talk"]), len(ECHO_ONLY_ROWS))
        for row in self.matrix["double_talk"]:
            self.assertTrue(row["unprocessed_false_trigger_before_near_end"], row["name"])
            self.assertLess(
                row["unprocessed_first_speech_start_ms"],
                row["near_end"]["onset_ms"],
            )
            self.assertTrue(row["processed_detected_near_end"], row["name"])
            self.assertFalse(row["processed_false_trigger_before_near_end"], row["name"])
            self.assertGreaterEqual(row["processed_confirmation_latency_ms"], 0.0)
            self.assertLessEqual(row["processed_confirmation_latency_ms"], 120.0)
            self.assertGreaterEqual(row["near_end_correlation"], 0.85)
            self.assertGreaterEqual(row["processed_to_near_energy_ratio"], 0.75)
            self.assertLessEqual(row["processed_to_near_energy_ratio"], 1.30)
            self.assertGreaterEqual(row["near_end_projection_gain_db"], -1.5)
            self.assertLessEqual(row["near_end_projection_gain_db"], 1.5)
            self.assertEqual(
                row["doubletalk_window"]["samples"],
                row["near_end"]["samples"],
            )
            self.assertGreater(row["processor"]["frozen_blocks"], 0)

    def test_colored_leading_silence_regression_reproducible(self):
        colored = self.matrix["colored_leading_silence"]
        self.assertEqual(colored["name"], "colored_leading_silence_0p9s")
        self.assertEqual(colored["samples"], 14400)
        self.assertEqual(colored["leading_silence_ms"], 180.0)
        self.assertEqual(colored["leading_silence_rms"], 0.0)
        self.assertGreater(colored["active_rms_after_onset"], 0.05)
        # Colored / low-mid concentrated voiced-like stream, not flat noise or
        # a single pure tone (far fewer zero crossings than broadband stream).
        self.assertLess(colored["zero_crossings"], 1000)
        remote = synthetic_colored_speech_pcm()
        self.assertEqual(remote, synthetic_colored_speech_pcm())
        ce = colored["echo_only"]
        cd = colored["double_talk"]
        self.assertTrue(ce["unprocessed_false_barge_trigger"])
        self.assertFalse(ce["processed_false_barge_trigger"])
        self.assertEqual(ce["vad"]["processed"]["speech_start_count"], 0)
        self.assertGreaterEqual(ce["erle_db"], 15.0)
        self.assertTrue(cd["unprocessed_false_trigger_before_near_end"])
        self.assertFalse(cd["processed_false_trigger_before_near_end"])
        self.assertTrue(cd["processed_detected_near_end"])
        self.assertGreaterEqual(cd["processed_confirmation_latency_ms"], 0.0)
        self.assertLessEqual(cd["processed_confirmation_latency_ms"], 120.0)
        self.assertGreaterEqual(cd["near_end_correlation"], 0.85)
        self.assertGreaterEqual(cd["processed_to_near_energy_ratio"], 0.75)
        self.assertLessEqual(cd["processed_to_near_energy_ratio"], 1.30)
        self.assertGreaterEqual(cd["near_end_projection_gain_db"], -1.5)
        self.assertLessEqual(cd["near_end_projection_gain_db"], 1.5)
        self.assertGreater(cd["processor"]["frozen_blocks"], 0)
        with self.assertRaises(ValueError):
            synthetic_colored_speech_pcm(0)
        with self.assertRaises(ValueError):
            synthetic_colored_speech_pcm(100)

    def test_near_end_only_short_noise_and_units_contract(self):
        near = self.matrix["near_end_only"]
        self.assertTrue(near["processed_detected_near_end"])
        self.assertGreaterEqual(near["near_end_energy_retention_ratio"], 0.90)
        self.assertGreaterEqual(near["near_end_correlation"], 0.90)
        self.assertEqual(near["vad"]["processed"]["speech_start_count"], 2)
        self.assertEqual(
            near["vad"]["unprocessed"]["speech_start_count"],
            near["vad"]["processed"]["speech_start_count"],
        )
        self.assertLessEqual(abs(near["first_speech_start_latency_delta_ms"]), 20.0)

        short = self.matrix["short_noise"]
        self.assertEqual(short["unprocessed_speech_start_count"], 0)
        self.assertEqual(short["processed_speech_start_count"], 0)
        self.assertGreaterEqual(short["processed_noise_rejected_count"], 1)
        self.assertEqual(short["burst"]["duration_ms"], 20)

        units = self.matrix["units"]
        for key in (
            "energy",
            "rms",
            "erle_db",
            "latency_ms",
            "correlation",
            "projection_gain_db",
        ):
            self.assertIn(key, units)
        self.assertIn("evaluation-only", self.matrix["algorithm_inputs"])
        row = self.matrix["echo_only"][0]
        expected_erle = 10.0 * math.log10(
            (row["unprocessed_energy"] + 1e-12) / (row["processed_energy"] + 1e-12)
        )
        self.assertAlmostEqual(row["erle_db"], expected_erle, places=1)

    def test_readonly_wav_remote_load_and_hash_unchanged(self):
        frames = 2400  # 100 ms at 24k, multiple of 3 -> 1600 frames at 16k
        pcm24 = synthetic_voice_pcm(
            frames, sample_rate=24000, seed=12, amp=0.3, env_hz=(2.3, 4.7)
        )
        cache_dir = os.path.join(os.path.dirname(__file__), ".build_v06")
        os.makedirs(cache_dir, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache_dir) as tmp:
            path = os.path.join(tmp, "remote_synth.wav")
            with wave.open(path, "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(24000)
                wav.writeframes(pcm24)
            with open(path, "rb") as handle:
                before = hashlib.sha256(handle.read()).hexdigest()
            pcm16, info = load_remote_wav_16k_readonly(path)
            with open(path, "rb") as handle:
                after = hashlib.sha256(handle.read()).hexdigest()
            self.assertEqual(before, after)
            self.assertEqual(len(pcm16), (frames * 2 // 3) * 2)
            self.assertEqual(info["sample_rate"], 24000)
            self.assertEqual(info["resampled_sample_rate"], 16000)
            self.assertEqual(info["resampled_frames"], frames * 2 // 3)
            self.assertNotIn(path, str(info))


if __name__ == "__main__":
    unittest.main()
