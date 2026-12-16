import contextlib
import hashlib
import inspect
import io
import json
import math
import os
import struct
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
import wave

import asr_probe
from dashscope_asr import (
    DASHSCOPE_ASR_LANGUAGE,
    DASHSCOPE_ASR_MODEL,
    DASHSCOPE_ASR_REALTIME_URL,
    DASHSCOPE_ASR_SAMPLE_RATE,
    DASHSCOPE_ASR_SERVICE,
)
from synthetic import tone_pcm
import ws_client
from ws_client import (
    WebSocketClosedError,
    WebSocketConnectionError,
    WebSocketHandshakeError,
)

_HERE = Path(__file__).resolve().parent


def _wav_bytes(
    pcm: bytes,
    *,
    rate: int = 24000,
    channels: int = 1,
    width: int = 2,
) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(width)
        wav_file.setframerate(rate)
        wav_file.writeframes(pcm)
    return buffer.getvalue()


def _short_wav_bytes(duration_ms: int = 120) -> bytes:
    pcm = tone_pcm(duration_ms, freq_hz=440.0, amplitude=0.35, sample_rate=24000)
    return _wav_bytes(pcm)


def _load_report(out_dir: Path):
    return json.loads((out_dir / asr_probe.PROBE_REPORT_NAME).read_text(encoding="utf-8"))


def _assert_no_probe_secrets(test: unittest.TestCase, text: str) -> None:
    for forbidden in (
        asr_probe._OFFLINE_CREDENTIAL,
        asr_probe._OFFLINE_SENTINEL_ID,
        asr_probe._OFFLINE_SENTINEL_MESSAGE,
        asr_probe._OFFLINE_SENTINEL_CODE,
    ):
        test.assertNotIn(forbidden, text)


def _rms_normalized(pcm: bytes) -> float:
    if not pcm:
        return 0.0
    frames = len(pcm) // 2
    samples = struct.unpack("<%dh" % frames, pcm[: frames * 2])
    return math.sqrt(sum(v * v for v in samples) / frames) / 32768.0


class _GuardEnviron:
    def get(self, key, default=None):
        if key == "DASHSCOPE_API_KEY":
            raise AssertionError("credential environment read in offline mode")
        return default

    def __getitem__(self, key):
        if key == "DASHSCOPE_API_KEY":
            raise AssertionError("credential environment read in offline mode")
        raise KeyError(key)

    def __contains__(self, key):
        if key == "DASHSCOPE_API_KEY":
            raise AssertionError("credential environment read in offline mode")
        return False

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0


class ProbeTestCase(unittest.TestCase):
    def _out_dir(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix=".asr_probe_test_", dir=str(_HERE))
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def _run(self, scenario="normal", *, timeout_seconds=5.0, poll_interval_seconds=0.001, input_wav=None):
        out = self._out_dir()
        report = asr_probe.run_offline_probe(
            out,
            input_wav=input_wav,
            scenario=scenario,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )
        return out, report

    def _wav_file(self, data: bytes) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix=".asr_wav_test_", dir=str(_HERE))
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "input.wav"
        path.write_bytes(data)
        return path


class OfflineAsrNormalTests(ProbeTestCase):
    def test_offline_normal_builtin_success_report_timing_protocol_text_cleanup(self):
        out, report = self._run("normal", timeout_seconds=5.0)
        self.assertTrue(report["success"])
        self.assertTrue(report["link_success"])
        self.assertIsNone(report["failure"])
        self.assertTrue(report["report_written"])
        self.assertEqual(report["schema"], "u-aetheria-v05-asr-probe/v1")
        self.assertEqual(report["mode"], "offline")
        self.assertEqual(report["offline_scenario"], "normal")
        self.assertTrue(report["validation"]["link_passed"])
        self.assertTrue(report["validation"]["text_match"])
        self.assertEqual(report["validation"]["errors"], [])
        self.assertEqual(report["validation"]["warnings"], [])
        self.assertTrue(report["text_match"])
        self.assertEqual(
            sorted(p.name for p in out.iterdir()), [asr_probe.PROBE_REPORT_NAME]
        )
        self.assertEqual(_load_report(out), report)
        serialized = json.dumps(report, ensure_ascii=False)
        _assert_no_probe_secrets(self, serialized)
        self.assertNotIn(str(out), serialized)

        config = report["config"]
        self.assertEqual(config["service"], DASHSCOPE_ASR_SERVICE)
        self.assertEqual(config["model"], DASHSCOPE_ASR_MODEL)
        self.assertEqual(config["endpoint"], DASHSCOPE_ASR_REALTIME_URL)
        self.assertEqual(config["sample_rate"], 16000)
        self.assertEqual(config["language"], "zh")
        self.assertEqual(config["input_audio_format"], "pcm")
        self.assertIsNone(config["turn_detection"])
        self.assertEqual(config["mode"], "manual")
        self.assertEqual(config["automatic_retries"], 0)
        self.assertTrue(config["single_active_recognition"])
        self.assertEqual(config["max_active_recognitions"], 1)
        self.assertEqual(config["max_pending_utterances"], 0)
        self.assertFalse(config["credential_value_recorded"])
        self.assertEqual(config["credential_source"], "offline_synthetic")
        self.assertFalse(config["reference_text_provided_to_asr"])
        self.assertEqual(config["resampler"]["input_sample_rate"], 24000)
        self.assertEqual(config["resampler"]["output_sample_rate"], 16000)
        self.assertEqual(config["resampler"]["lowpass_cutoff_hz"], asr_probe.LOWPASS_CUTOFF_HZ)
        self.assertEqual(config["resampler"]["taps_per_side"], asr_probe.RESAMPLER_TAPS_PER_SIDE)

        inp = report["input"]
        self.assertEqual(inp["source"], "builtin_synthetic")
        self.assertIsNone(inp["approved_known_sample"])
        self.assertFalse(inp["allowlist_required"])
        self.assertEqual(inp["wav"]["sample_rate"], 24000)
        self.assertEqual(inp["wav"]["frames"], 5760)
        self.assertEqual(inp["wav"]["duration_ms"], 240.0)
        self.assertEqual(inp["wav"]["bytes"], 11520)
        self.assertEqual(inp["converted"]["sample_rate"], 16000)
        self.assertEqual(inp["converted"]["frames"], 3840)
        self.assertEqual(inp["converted"]["duration_ms"], 240.0)
        self.assertEqual(inp["converted"]["bytes"], 7680)
        self.assertTrue(inp["converted"]["length_matches"])
        self.assertEqual(inp["converted"]["expected_frames"], 3840)

        flow = report["flow"]
        self.assertTrue(flow["open_called"])
        self.assertEqual(flow["planned_chunks"], 6)
        self.assertEqual(flow["chunks_sent"], 6)
        self.assertTrue(flow["all_chunks_sent"])
        self.assertTrue(flow["commit_called"])
        self.assertTrue(flow["end_audio_returned"])
        self.assertGreater(flow["poll_calls_during_send"], 0)
        self.assertEqual(flow["automatic_retries"], 0)

        timing = report["timing"]
        self.assertIn("monotonic", timing["wall_clock"])
        for key in (
            "connection_establishment_ms",
            "open_call_total_ms",
            "first_chunk_submit_wall_ms",
            "last_chunk_submit_wall_ms",
            "commit_call_wall_ms",
            "first_partial_server_event_wall_ms",
            "first_partial_local_dispatch_wall_ms",
            "completed_server_event_wall_ms",
            "session_finished_server_event_wall_ms",
            "final_result_local_dispatch_wall_ms",
            "last_chunk_submit_to_completed_server_event_ms",
            "last_chunk_submit_to_final_dispatch_ms",
            "commit_call_to_final_dispatch_ms",
            "session_finished_event_to_final_dispatch_ms",
            "wall_total_ms",
        ):
            self.assertIsNotNone(timing[key], key)
            self.assertGreaterEqual(timing[key], 0.0, key)
        self.assertGreaterEqual(timing["first_partial_dispatch_delay_ms"], 0.0)
        self.assertGreaterEqual(timing["send_pacing_span_ms"], 190.0)
        self.assertGreaterEqual(timing["wall_total_ms"], 190.0)
        self.assertGreaterEqual(
            timing["final_result_local_dispatch_wall_ms"],
            timing["session_finished_server_event_wall_ms"],
        )
        self.assertGreaterEqual(
            timing["final_result_local_dispatch_wall_ms"],
            timing["completed_server_event_wall_ms"],
        )
        self.assertGreaterEqual(
            timing["last_chunk_submit_wall_ms"], timing["first_chunk_submit_wall_ms"]
        )
        self.assertIn("not server-side timestamps", timing["metric_definitions"]["note"])
        self.assertIn(
            "first server transcription.text",
            timing["metric_definitions"]["first_partial_server_event_wall_ms"],
        )

        protocol = report["protocol"]
        for state in (
            "websocket_connected",
            "session_created",
            "session_updated",
            "commit_sent",
            "session_finish_sent",
            "session_finished",
            "websocket_closed",
        ):
            self.assertTrue(protocol["handshake"][state], state)
        self.assertEqual(
            protocol["client_event_order"],
            ["session.update"]
            + ["input_audio_buffer.append"] * 6
            + ["input_audio_buffer.commit", "session.finish"],
        )
        self.assertEqual(
            protocol["client_event_counts"],
            {
                "session.update": 1,
                "input_audio_buffer.append": 6,
                "input_audio_buffer.commit": 1,
                "session.finish": 1,
            },
        )
        self.assertEqual(
            protocol["server_event_order"],
            [
                "session.created",
                "session.updated",
                "input_audio_buffer.committed",
                "conversation.item.created",
                "conversation.item.input_audio_transcription.text",
                "conversation.item.input_audio_transcription.text",
                "conversation.item.input_audio_transcription.text",
                "conversation.item.input_audio_transcription.completed",
                "session.finished",
            ],
        )
        self.assertEqual(
            protocol["server_event_counts"],
            {
                "session.created": 1,
                "session.updated": 1,
                "input_audio_buffer.committed": 1,
                "conversation.item.created": 1,
                "conversation.item.input_audio_transcription.text": 3,
                "conversation.item.input_audio_transcription.completed": 1,
                "session.finished": 1,
            },
        )
        facts = protocol["server_event_facts_first_seen"]
        self.assertTrue(facts["session.updated"]["enums"]["session_model_matches_fixed"])
        self.assertTrue(facts["session.updated"]["enums"]["session_input_format_is_pcm"])
        self.assertTrue(facts["session.updated"]["enums"]["session_sample_rate_matches"])
        self.assertTrue(facts["session.updated"]["enums"]["session_turn_detection_is_null"])
        self.assertTrue(facts["session.updated"]["enums"]["session_language_is_zh"])
        self.assertTrue(
            facts["conversation.item.input_audio_transcription.text"]["fields"]["text_present"]
        )
        self.assertTrue(
            facts["conversation.item.input_audio_transcription.text"]["fields"]["stash_present"]
        )
        self.assertTrue(
            facts["conversation.item.input_audio_transcription.completed"]["enums"]["transcript_nonempty"]
        )
        self.assertIsNone(protocol["abort_code"])
        self.assertIsNone(protocol["cancel_code"])
        protocol_text = json.dumps(protocol, ensure_ascii=False)
        self.assertNotIn("你好", protocol_text)
        self.assertNotIn("阳光", protocol_text)
        _assert_no_probe_secrets(self, protocol_text)

        transport = report["audio_transport"]
        self.assertEqual(transport["chunk_ms"], 40)
        self.assertEqual(transport["planned_chunks"], 6)
        self.assertEqual(transport["sent_chunks"], 6)
        self.assertEqual(transport["planned_frames"], 3840)
        self.assertEqual(transport["sent_frames"], 3840)
        self.assertEqual(transport["sent_bytes"], 7680)
        self.assertEqual(transport["transport_send_audio_calls"], 6)
        self.assertEqual(transport["transport_send_audio_bytes"], 7680)
        self.assertGreater(transport["poll_calls_during_send"], 0)
        self.assertTrue(transport["bytes_match"])

        results = report["results"]
        self.assertEqual(results["partial_count"], 3)
        self.assertEqual(results["completed_final_count"], 1)
        self.assertEqual(results["failed_result_count"], 0)
        self.assertEqual(results["terminal_result_count"], 1)
        self.assertEqual(results["terminal_states"], ["completed"])
        self.assertTrue(results["unique_terminal"])
        terminal = results["terminal_results"][0]
        self.assertEqual(
            set(terminal),
            {
                "state",
                "terminal",
                "is_final",
                "reason",
                "error_code",
                "start_sample",
                "end_sample",
                "start_ms",
                "end_ms",
            },
        )
        self.assertEqual(terminal["state"], "completed")
        self.assertTrue(terminal["terminal"])
        self.assertTrue(terminal["is_final"])
        self.assertIsNone(terminal["error_code"])
        self.assertEqual((terminal["start_sample"], terminal["end_sample"]), (0, 3840))
        self.assertEqual((terminal["start_ms"], terminal["end_ms"]), (0.0, 240.0))
        diagnostics = results["diagnostics"]
        self.assertTrue(diagnostics["closed"])
        self.assertEqual(diagnostics["pending_utterances"], 0)
        self.assertEqual(diagnostics["active_generation_count"], 0)
        self.assertEqual(diagnostics["callback_errors"], 0)
        self.assertEqual(diagnostics["dropped_events"], 0)
        self.assertEqual(diagnostics["terminal_results"], 1)

        comparison = report["text_comparison"]
        self.assertEqual(comparison["reference_text"], asr_probe.REFERENCE_TEXT)
        self.assertEqual(comparison["final_transcript"], asr_probe.REFERENCE_TEXT)
        self.assertEqual(comparison["normalized_reference"], "你好今天阳光很好我们出发吧")
        self.assertEqual(comparison["normalized_final"], "你好今天阳光很好我们出发吧")
        self.assertEqual(comparison["edit_distance"], 0)
        self.assertEqual(comparison["reference_length"], 13)
        self.assertEqual(comparison["cer"], 0.0)
        self.assertTrue(comparison["exact_match"])
        self.assertTrue(comparison["comparable"])
        self.assertIn("NFKC", comparison["normalization"])

        self.assertEqual(
            report["cleanup"],
            {
                "session_closed": True,
                "transport_close_called": True,
                "websocket_closed": True,
                "cleanup_errors": 0,
            },
        )

    def test_default_cli_offline_never_reads_credential_env_or_network(self):
        out = self._out_dir()
        stdout = io.StringIO()
        with mock.patch.object(asr_probe.os, "environ", _GuardEnviron()), mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network used in offline mode"),
        ) as connect:
            with contextlib.redirect_stdout(stdout):
                code = asr_probe.main(
                    ["--output-dir", str(out), "--timeout-seconds", "5"]
                )
        self.assertEqual(code, 0)
        self.assertEqual(connect.call_count, 0)
        text = stdout.getvalue()
        self.assertIn("mode=offline scenario=normal success=true text_match=True cer=0.0", text)
        self.assertIn("report=asr_probe_report.json validation=passed errors=none", text)
        self.assertNotIn(str(out), text)
        _assert_no_probe_secrets(self, text)
        report = _load_report(out)
        self.assertTrue(report["success"])
        self.assertEqual(report["mode"], "offline")
        _assert_no_probe_secrets(self, json.dumps(report, ensure_ascii=False))

    def test_text_mismatch_is_link_success_but_text_match_false_and_normalization(self):
        out, report = self._run("text_mismatch", timeout_seconds=5.0)
        self.assertTrue(report["success"])
        self.assertTrue(report["link_success"])
        self.assertIsNone(report["failure"])
        self.assertTrue(report["validation"]["link_passed"])
        self.assertFalse(report["validation"]["text_match"])
        self.assertEqual(report["validation"]["errors"], [])
        self.assertIn("transcript_mismatch", report["validation"]["warnings"])
        self.assertFalse(report["text_match"])
        comparison = report["text_comparison"]
        self.assertEqual(comparison["final_transcript"], "你好，今天阳光很好")
        self.assertEqual(comparison["normalized_final"], "你好今天阳光很好")
        self.assertEqual(comparison["normalized_reference"], "你好今天阳光很好我们出发吧")
        self.assertEqual(comparison["edit_distance"], 5)
        self.assertEqual(comparison["cer"], round(5 / 13, 6))
        self.assertFalse(comparison["exact_match"])
        self.assertFalse(comparison["transcript_redacted"])
        self.assertIsNone(comparison["redaction_reason"])

        out_cli = self._out_dir()
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = asr_probe.main(
                [
                    "--offline",
                    "--scenario",
                    "text_mismatch",
                    "--output-dir",
                    str(out_cli),
                    "--timeout-seconds",
                    "5",
                ]
            )
        self.assertEqual(code, 0)
        text = stdout.getvalue()
        self.assertIn("success=true text_match=False cer=0.384615", text)
        self.assertIn("validation=passed", text)

    def test_normalize_text_and_edit_distance_cer_units(self):
        self.assertEqual(
            asr_probe.normalize_text(" 你好，今天阳光很好。我们出发吧！\n\t"),
            "你好今天阳光很好我们出发吧",
        )
        self.assertEqual(asr_probe.normalize_text("ＡＢＣ１２３，。！？、；：（）"), "abc123")
        self.assertEqual(asr_probe.normalize_text(""), "")
        exact = asr_probe.compare_transcript(" 你好，今天阳光很好。我们出发吧！ ", asr_probe.REFERENCE_TEXT)
        self.assertTrue(exact["exact_match"])
        self.assertEqual((exact["edit_distance"], exact["cer"]), (0, 0.0))
        one = asr_probe.compare_transcript("你好，今天阳光很好。我们出发", asr_probe.REFERENCE_TEXT)
        self.assertEqual(one["edit_distance"], 1)
        self.assertEqual(one["cer"], round(1 / 13, 6))
        self.assertFalse(one["exact_match"])
        empty = asr_probe.compare_transcript("   ", asr_probe.REFERENCE_TEXT)
        self.assertEqual(empty["normalized_final"], "")
        self.assertEqual(empty["edit_distance"], 13)
        self.assertEqual(empty["cer"], 1.0)
        self.assertEqual(asr_probe.char_edit_distance("kitten", "sitting"), 3)
        self.assertEqual(asr_probe.char_edit_distance("", "abc"), 3)
        self.assertEqual(asr_probe.char_edit_distance("abc", ""), 3)


class AudioConversionTests(ProbeTestCase):
    def test_resampler_length_duration_lowpass_and_bounds(self):
        low_pcm = tone_pcm(240, freq_hz=1000.0, amplitude=0.5, sample_rate=24000)
        self.assertEqual(len(low_pcm), 5760 * 2)
        low_out = asr_probe.resample_24k_to_16k(low_pcm)
        self.assertEqual(len(low_out), 3840 * 2)
        in_rms = _rms_normalized(low_pcm)
        out_rms = _rms_normalized(low_out)
        ratio = out_rms / in_rms
        self.assertGreater(ratio, 0.95)
        self.assertLess(ratio, 1.05)
        out_samples = struct.unpack("<%dh" % (len(low_out) // 2), low_out)
        self.assertLessEqual(max(abs(v) for v in out_samples), 32767)

        high_pcm = tone_pcm(240, freq_hz=10000.0, amplitude=0.5, sample_rate=24000)
        high_out = asr_probe.resample_24k_to_16k(high_pcm)
        high_in_rms = _rms_normalized(high_pcm)
        high_out_rms = _rms_normalized(high_out)
        self.assertGreater(high_in_rms, 0.25)
        self.assertLess(high_out_rms, high_in_rms * 0.05)

        # Not a multiple of 3 input frames must be rejected, not silently padded.
        bad_pcm = tone_pcm(10, freq_hz=440.0, sample_rate=24000) + b"\x00\x00"
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.resample_24k_to_16k(bad_pcm)
        self.assertEqual(ctx.exception.code, "input_length_invalid")
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.resample_24k_to_16k(b"\x01")
        self.assertEqual(ctx.exception.code, "input_length_invalid")
        with self.assertRaises(asr_probe.InputWavError):
            asr_probe.resample_24k_to_16k(b"")
        with self.assertRaises(TypeError):
            asr_probe.resample_24k_to_16k("not-bytes")
        for cutoff in (0.0, -1.0, 8000.0, 9000.0, float("nan")):
            with self.assertRaises(ValueError):
                asr_probe.resample_24k_to_16k(low_pcm, cutoff_hz=cutoff)
        for taps in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                asr_probe.resample_24k_to_16k(low_pcm, taps_per_side=taps)

    def test_wav_decode_validation_and_input_bounded_read_once(self):
        valid_wav = _short_wav_bytes(120)
        pcm24, info = asr_probe.decode_wav_24k_bytes(valid_wav)
        self.assertEqual(info["sample_rate"], 24000)
        self.assertEqual(info["frames"], 2880)
        self.assertEqual(info["duration_ms"], 120.0)
        self.assertEqual(len(pcm24), 2880 * 2)
        loaded = asr_probe.load_input_wav(None, mode="offline")
        self.assertEqual(loaded.source, "builtin_synthetic")
        self.assertIsNone(loaded.approved_known_sample)
        self.assertEqual(loaded.input_info["frames"], 5760)
        self.assertEqual(loaded.converted_info["frames"], 3840)

        # Bad WAV inputs rejected with fixed safe codes.
        bad_cases = {
            "input_wav_invalid": b"not a wav",
            "input_format_invalid": _wav_bytes(pcm24, rate=16000),
        }
        for expected, data in bad_cases.items():
            with self.subTest(code=expected):
                with self.assertRaises(asr_probe.InputWavError) as ctx:
                    asr_probe.decode_wav_24k_bytes(data)
                self.assertEqual(ctx.exception.code, expected)
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.decode_wav_24k_bytes(
                _wav_bytes(tone_pcm(10, sample_rate=24000), channels=2)
            )
        self.assertEqual(ctx.exception.code, "input_format_invalid")
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.decode_wav_24k_bytes(
                _wav_bytes(tone_pcm(10, sample_rate=24000), width=1)
            )
        self.assertEqual(ctx.exception.code, "input_format_invalid")
        # Length not multiple of 3 frames.
        two_zero = b"\x00\x00"
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.decode_wav_24k_bytes(
                _wav_bytes(tone_pcm(10, sample_rate=24000) + two_zero)
            )
        self.assertEqual(ctx.exception.code, "input_length_invalid")
        # Truncated data payload.
        truncated = valid_wav[: len(valid_wav) // 2]
        with self.assertRaises(asr_probe.InputWavError):
            asr_probe.decode_wav_24k_bytes(truncated)
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.decode_wav_24k_bytes(b"")
        self.assertEqual(ctx.exception.code, "input_wav_invalid")

        # Bounded single read helper.
        path = self._wav_file(b"x" * 20)
        with mock.patch.object(
            asr_probe, "read_bounded_input_bytes", wraps=asr_probe.read_bounded_input_bytes
        ):
            pass
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.read_bounded_input_bytes(path, max_bytes=10)
        self.assertEqual(ctx.exception.code, "input_too_large")
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.read_bounded_input_bytes(self._wav_file(b""))
        self.assertEqual(ctx.exception.code, "input_wav_invalid")
        with self.assertRaises(asr_probe.InputWavError) as ctx:
            asr_probe.read_bounded_input_bytes(path.parent / "missing.wav")
        self.assertEqual(ctx.exception.code, "input_unreadable")

        # Prove load_input_wav live reads the file once (max_bytes+1 request)
        # and decodes WAV from the exact same bytes.
        read_calls = []

        class CountingFile:
            def __init__(self, data):
                self.data = data
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
            def read(self, size=-1):
                read_calls.append(size)
                return self.data[:size]

        with mock.patch(
            "builtins.open", return_value=CountingFile(valid_wav)
        ) as mocked_open, mock.patch.object(
            asr_probe, "_verify_live_input_bytes", return_value=None
        ) as verify:
            loaded = asr_probe.load_input_wav(
                "synthetic-only-path",
                mode="live",
                max_bytes=len(valid_wav) + 10,
            )
        self.assertEqual(mocked_open.call_count, 1)
        self.assertEqual(read_calls, [len(valid_wav) + 11])
        self.assertEqual(verify.call_count, 1)
        self.assertEqual(verify.call_args.args[0], valid_wav)
        self.assertEqual(loaded.source, "explicit_wav")
        self.assertTrue(loaded.approved_known_sample)
        self.assertEqual(loaded.converted_info["frames"], 1920)

    def test_offline_explicit_wav_converted_bytes_uploaded_and_invalid_rejected_before_builder(self):
        wav_bytes = _short_wav_bytes(120)
        path = self._wav_file(wav_bytes)
        out = self._out_dir()
        created = []
        base_ws = asr_probe._OfflineAsrWebSocket

        class SpyWebSocket(base_ws):
            def __init__(self, scenario):
                super().__init__(scenario)
                created.append(self)

        with mock.patch.object(asr_probe, "_OfflineAsrWebSocket", SpyWebSocket):
            report = asr_probe.run_offline_probe(
                out,
                input_wav=path,
                scenario="normal",
                timeout_seconds=5.0,
                poll_interval_seconds=0.001,
            )
        self.assertTrue(report["success"])
        self.assertTrue(report["text_match"])
        self.assertEqual(report["input"]["source"], "explicit_wav")
        self.assertIsNone(report["input"]["approved_known_sample"])
        self.assertFalse(report["input"]["allowlist_required"])
        self.assertEqual(report["input"]["wav"]["frames"], 2880)
        self.assertEqual(report["input"]["wav"]["duration_ms"], 120.0)
        self.assertEqual(report["input"]["converted"]["frames"], 1920)
        self.assertEqual(report["input"]["converted"]["bytes"], 3840)
        self.assertEqual(len(created), 1)
        ws = created[0]
        expected_pcm16 = asr_probe.resample_24k_to_16k(
            asr_probe.decode_wav_24k_bytes(wav_bytes)[0]
        )
        self.assertEqual(bytes(ws.append_pcm), expected_pcm16)
        self.assertEqual(ws.commit_count, 1)
        self.assertEqual(ws.finish_count, 1)
        self.assertEqual(ws.sent_types[-2:], ["input_audio_buffer.commit", "session.finish"])
        # No reference prompt/text sent to the server.
        update = [e for e in ws.sent_events if e["type"] == "session.update"][0]
        update_text = json.dumps(update, ensure_ascii=False)
        self.assertNotIn(asr_probe.REFERENCE_TEXT, update_text)
        self.assertNotIn("prompt", update_text)
        report_text = json.dumps(report, ensure_ascii=False)
        self.assertNotIn(str(path), report_text)
        self.assertNotIn(path.name, report_text)
        _assert_no_probe_secrets(self, report_text)

        # Invalid length in offline input is rejected before transport builder/fake network.
        bad_wav = _wav_bytes(tone_pcm(10, sample_rate=24000) + b"\x00\x00")
        bad_path = self._wav_file(bad_wav)
        out_bad = self._out_dir()
        with mock.patch.object(
            asr_probe,
            "_offline_builder",
            side_effect=AssertionError("builder used on invalid input"),
        ):
            report_bad = asr_probe.run_offline_probe(
                out_bad, input_wav=bad_path, scenario="normal", timeout_seconds=1.0
            )
        self.assertFalse(report_bad["success"])
        self.assertTrue(report_bad["report_written"])
        self.assertEqual(report_bad["failure"]["stage"], "input")
        self.assertEqual(report_bad["failure"]["error_code"], "input_length_invalid")
        self.assertIn("input_length_invalid", report_bad["validation"]["errors"])
        self.assertIsNone(report_bad["text_comparison"])
        self.assertEqual(_load_report(out_bad), report_bad)
        self.assertNotIn(str(bad_path), json.dumps(report_bad, ensure_ascii=False))


class OfflineAsrFailureTests(ProbeTestCase):
    def test_failure_scenarios_never_misreport_success_and_are_sanitized(self):
        expectations = {
            "partial_only": ("engine_failed", "session_finished_before_completed", "session_finished_before_completed"),
            "empty_final": ("validation_failed", None, None),
            "error": ("engine_failed", "upstream_or_unknown", "other"),
            "disconnect": ("engine_failed", "connection_closed", "connection_closed"),
            "late_events": ("engine_failed", "preview_after_completed", "preview_after_completed"),
        }
        for scenario, (failure_code, engine_code, abort_code) in expectations.items():
            with self.subTest(scenario=scenario):
                out, report = self._run(
                    scenario, timeout_seconds=5.0, poll_interval_seconds=0.001
                )
                self.assertFalse(report["success"])
                self.assertFalse(report["validation"]["link_passed"])
                self.assertEqual(report["failure"]["error_code"], failure_code)
                self.assertEqual(report["failure"]["engine_error_code"], engine_code)
                self.assertEqual(report["protocol"]["abort_code"], abort_code)
                self.assertEqual(report["cleanup"]["cleanup_errors"], 0)
                self.assertTrue(report["cleanup"]["session_closed"])
                self.assertTrue(report["cleanup"]["transport_close_called"])
                self.assertTrue(report["cleanup"]["websocket_closed"])
                self.assertEqual(
                    sorted(p.name for p in out.iterdir()),
                    [asr_probe.PROBE_REPORT_NAME],
                )
                self.assertEqual(_load_report(out), report)
                serialized = json.dumps(report, ensure_ascii=False)
                _assert_no_probe_secrets(self, serialized)
                self.assertNotIn(str(out), serialized)
                if scenario == "partial_only":
                    self.assertEqual(report["results"]["partial_count"], 3)
                    self.assertEqual(report["results"]["completed_final_count"], 0)
                    self.assertEqual(report["results"]["terminal_states"], ["failed"])
                    self.assertIsNone(report["text_match"])
                    self.assertIsNone(report["text_comparison"])
                    self.assertIsNone(report["timing"]["final_result_local_dispatch_wall_ms"])
                    self.assertIsNotNone(report["timing"]["first_partial_server_event_wall_ms"])
                    self.assertIsNotNone(report["timing"]["first_partial_local_dispatch_wall_ms"])
                elif scenario == "empty_final":
                    self.assertEqual(report["validation"]["errors"], ["final_transcript_blank"])
                    self.assertIn("transcript_mismatch", report["validation"]["warnings"])
                    self.assertFalse(report["text_match"])
                    comparison = report["text_comparison"]
                    self.assertEqual(comparison["final_transcript"], "   ")
                    self.assertEqual(comparison["normalized_final"], "")
                    self.assertEqual(comparison["cer"], 1.0)
                    self.assertFalse(comparison["exact_match"])
                    self.assertEqual(report["results"]["completed_final_count"], 1)
                    self.assertEqual(report["results"]["terminal_states"], ["completed"])
                elif scenario == "error":
                    self.assertIsNone(report["text_match"])
                    self.assertIsNone(report["text_comparison"])
                    self.assertEqual(report["protocol"]["server_event_counts"].get("error"), 1)
                    error_facts = report["protocol"]["server_event_facts_first_seen"]["error"]
                    self.assertTrue(error_facts["fields"]["error_message_present"])
                    self.assertTrue(error_facts["enums"]["error_code_is_safe_token"])
                    self.assertNotIn("OFFLINE_ASR", json.dumps(error_facts, ensure_ascii=False))
                elif scenario == "disconnect":
                    self.assertEqual(report["results"]["partial_count"], 1)
                    self.assertEqual(report["results"]["completed_final_count"], 0)
                    self.assertEqual(report["results"]["terminal_states"], ["failed"])
                    self.assertIsNone(report["text_comparison"])
                elif scenario == "late_events":
                    self.assertEqual(report["results"]["partial_count"], 3)
                    self.assertEqual(report["results"]["completed_final_count"], 0)
                    self.assertEqual(report["results"]["terminal_states"], ["failed"])
                    self.assertIsNone(report["text_comparison"])

        # CLI nonzero + sanitized stdout for error scenario.
        out_cli = self._out_dir()
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = asr_probe.main(
                [
                    "--offline",
                    "--scenario",
                    "error",
                    "--output-dir",
                    str(out_cli),
                    "--timeout-seconds",
                    "5",
                ]
            )
        self.assertEqual(code, 1)
        text = stdout.getvalue()
        self.assertIn("success=false text_match=None cer=None", text)
        self.assertIn("failure_stage=finalize error_code=engine_failed", text)
        _assert_no_probe_secrets(self, text)
        self.assertNotIn("你好", text)
        _assert_no_probe_secrets(self, json.dumps(_load_report(out_cli), ensure_ascii=False))

    def test_no_finish_and_timeout_enforce_wall_deadline_no_premature_final_and_cleanup(self):
        for scenario in ("no_finish", "timeout"):
            with self.subTest(scenario=scenario):
                out = self._out_dir()
                started = time.monotonic()
                report = asr_probe.run_offline_probe(
                    out,
                    scenario=scenario,
                    timeout_seconds=0.35,
                    poll_interval_seconds=0.002,
                )
                elapsed = time.monotonic() - started
                self.assertGreaterEqual(elapsed, 0.32)
                self.assertLess(elapsed, 2.0)
                self.assertFalse(report["success"])
                self.assertEqual(report["failure"]["stage"], "finalize")
                self.assertEqual(report["failure"]["error_code"], "wall_timeout")
                self.assertEqual(report["results"]["completed_final_count"], 0)
                self.assertIsNone(report["text_comparison"])
                self.assertIsNone(report["text_match"])
                self.assertEqual(report["cleanup"]["cleanup_errors"], 0)
                self.assertTrue(report["cleanup"]["session_closed"])
                self.assertTrue(report["cleanup"]["transport_close_called"])
                self.assertTrue(report["cleanup"]["websocket_closed"])
                self.assertEqual(report["protocol"]["cancel_code"], "session_closed")
                self.assertIsNone(report["timing"]["final_result_local_dispatch_wall_ms"])
                self.assertIsNone(report["timing"]["session_finished_server_event_wall_ms"])
                self.assertIsNotNone(report["timing"]["first_partial_server_event_wall_ms"])
                self.assertIsNotNone(report["timing"]["first_partial_local_dispatch_wall_ms"])
                self.assertGreaterEqual(
                    report["timing"]["first_partial_local_dispatch_wall_ms"],
                    report["timing"]["first_partial_server_event_wall_ms"],
                )
                if scenario == "no_finish":
                    self.assertIsNotNone(
                        report["timing"]["completed_server_event_wall_ms"]
                    )
                    self.assertEqual(report["results"]["terminal_states"], ["cancelled"])
                else:
                    self.assertIsNone(
                        report["timing"]["completed_server_event_wall_ms"]
                    )
                    self.assertEqual(report["results"]["partial_count"], 1)
                self.assertEqual(
                    sorted(p.name for p in out.iterdir()),
                    [asr_probe.PROBE_REPORT_NAME],
                )
                _assert_no_probe_secrets(
                    self, json.dumps(report, ensure_ascii=False)
                )


class PrecommitAndRedactionTests(ProbeTestCase):
    def test_precommit_partial_is_temporary_and_final_waits_for_session_finished(self):
        path = self._wav_file(_short_wav_bytes(120))
        out = self._out_dir()
        report = asr_probe.run_offline_probe(
            out,
            input_wav=path,
            scenario="precommit_partial",
            timeout_seconds=5.0,
            poll_interval_seconds=0.001,
        )
        self.assertTrue(report["success"])
        self.assertTrue(report["text_match"])
        self.assertIsNone(report["failure"])
        self.assertEqual(report["results"]["partial_count"], 4)
        self.assertEqual(report["results"]["completed_final_count"], 1)
        self.assertEqual(report["results"]["terminal_states"], ["completed"])
        self.assertEqual(
            report["protocol"]["server_event_counts"][
                "conversation.item.input_audio_transcription.text"
            ],
            4,
        )
        self.assertIsNone(report["protocol"]["abort_code"])
        self.assertIsNone(report["protocol"]["cancel_code"])
        self.assertEqual(report["results"]["diagnostics"]["dropped_events"], 0)
        timing = report["timing"]
        self.assertLess(
            timing["first_partial_server_event_wall_ms"],
            timing["commit_call_wall_ms"],
        )
        self.assertGreater(
            timing["first_partial_local_dispatch_wall_ms"],
            timing["first_partial_server_event_wall_ms"],
        )
        self.assertGreaterEqual(
            timing["final_result_local_dispatch_wall_ms"],
            timing["session_finished_server_event_wall_ms"],
        )
        self.assertFalse(report["text_comparison"]["transcript_redacted"])
        self.assertEqual(report["text_comparison"]["final_transcript"], asr_probe.REFERENCE_TEXT)
        self.assertEqual(report["text_comparison"]["cer"], 0.0)
        self.assertEqual(_load_report(out), report)

    def test_blank_empty_and_whitespace_final_never_reported_success(self):
        path = self._wav_file(_short_wav_bytes(120))
        base_ws = asr_probe._OfflineAsrWebSocket
        for transcript in ("", "   ", "\n\t"):
            with self.subTest(transcript=repr(transcript)):
                out = self._out_dir()

                class EmptyWs(base_ws):
                    def _queue_commit_scenario(self):
                        self._push_committed()
                        self._push_completed(transcript)

                with mock.patch.object(asr_probe, "_OfflineAsrWebSocket", EmptyWs):
                    report = asr_probe.run_offline_probe(
                        out,
                        input_wav=path,
                        scenario="normal",
                        timeout_seconds=5.0,
                        poll_interval_seconds=0.001,
                    )
                self.assertFalse(report["success"])
                self.assertFalse(report["link_success"])
                self.assertFalse(report["validation"]["link_passed"])
                self.assertFalse(report["text_match"])
                self.assertEqual(report["failure"]["stage"], "validation")
                self.assertEqual(report["failure"]["error_code"], "validation_failed")
                self.assertEqual(
                    report["validation"]["errors"], ["final_transcript_blank"]
                )
                self.assertIn("transcript_mismatch", report["validation"]["warnings"])
                self.assertEqual(report["results"]["completed_final_count"], 1)
                self.assertEqual(report["results"]["terminal_states"], ["completed"])
                self.assertEqual(report["text_comparison"]["cer"], 1.0)
                self.assertEqual(report["text_comparison"]["normalized_final"], "")
                self.assertFalse(report["text_comparison"]["transcript_redacted"])
                self.assertEqual(_load_report(out), report)

    def test_sensitive_or_oversized_transcript_redacted_but_link_metrics_kept(self):
        path = self._wav_file(_short_wav_bytes(120))
        base_ws = asr_probe._OfflineAsrWebSocket
        cases = [
            ("Bearer sk-live-secret 12345", "unapproved_transcript_content"),
            ("resp_ABC123_identifier", "unapproved_transcript_content"),
            ("/Users/private/path/audio.wav", "unapproved_transcript_content"),
            ("秘密密钥", "unapproved_transcript_content"),
            ("你好" * 40, "transcript_too_long"),
            ("你好" * 20, "transcript_too_long"),
            ("你好" * 7, "transcript_too_long"),
        ]
        for transcript, reason in cases:
            with self.subTest(reason=reason, sample=transcript[:8]):
                out = self._out_dir()

                class SensitiveWs(base_ws):
                    def _queue_commit_scenario(self):
                        self._push_committed()
                        self._push_previews()
                        self._push_completed(transcript)

                with mock.patch.object(asr_probe, "_OfflineAsrWebSocket", SensitiveWs):
                    report = asr_probe.run_offline_probe(
                        out,
                        input_wav=path,
                        scenario="normal",
                        timeout_seconds=5.0,
                        poll_interval_seconds=0.001,
                    )
                # Link/protocol still succeeded; text match is false and raw
                # transcript content is not echoed.
                self.assertTrue(report["success"])
                self.assertFalse(report["text_match"])
                self.assertEqual(report["validation"]["errors"], [])
                self.assertIn("transcript_redacted", report["validation"]["warnings"])
                self.assertIn("transcript_mismatch", report["validation"]["warnings"])
                comparison = report["text_comparison"]
                self.assertTrue(comparison["transcript_redacted"])
                self.assertEqual(comparison["redaction_reason"], reason)
                self.assertEqual(comparison["final_transcript"], "[redacted]")
                self.assertEqual(comparison["normalized_final"], "[redacted]")
                self.assertEqual(
                    comparison["reference_text"], asr_probe.REFERENCE_TEXT
                )
                self.assertIsInstance(comparison["edit_distance"], int)
                self.assertIsInstance(comparison["cer"], float)
                self.assertGreater(comparison["cer"], 0.0)
                serialized = json.dumps(report, ensure_ascii=False)
                self.assertNotIn(transcript, serialized)
                self.assertNotIn("sk-live-secret", serialized)
                self.assertNotIn("resp_ABC123", serialized)
                self.assertNotIn("/Users/private", serialized)
                self.assertNotIn("秘密密钥", serialized)
                self.assertNotIn("你好" * 20, serialized)
                self.assertNotIn("你好" * 7, serialized)
                self.assertEqual(_load_report(out), report)


class LiveAsrProbeTests(ProbeTestCase):
    def test_allowlist_hashes_exact_and_unknown_input_rejected_before_network(self):
        self.assertEqual(
            asr_probe.ALLOWED_LIVE_SAMPLE_SHA256,
            frozenset(
                {
                    "38e3d7f9bfa3a3001fa5cfeb379e0cf82da7139cb9b42e37fe5ce8728526c888",
                    "421e037a2f7a2565f40299cdfcb9152a873cc15ad141948d055878e56dc57a10",
                }
            ),
        )
        wav_bytes = _short_wav_bytes(120)
        path = self._wav_file(wav_bytes)
        out = self._out_dir()
        stdout = io.StringIO()
        secret = "sk-live-env-secret-sentinel"
        with mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network used for unknown input"),
        ) as connect, mock.patch.dict(
            os.environ, {"DASHSCOPE_API_KEY": secret}, clear=True
        ):
            with contextlib.redirect_stdout(stdout):
                code = asr_probe.main(
                    [
                        "--live",
                        "--input-wav",
                        str(path),
                        "--output-dir",
                        str(out),
                        "--timeout-seconds",
                        "2",
                    ]
                )
        self.assertEqual(code, 1)
        self.assertEqual(connect.call_count, 0)
        report = _load_report(out)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "input")
        self.assertEqual(report["failure"]["error_code"], "input_not_allowed")
        self.assertEqual(report["input"]["source"], "explicit_wav")
        self.assertTrue(report["input"]["allowlist_required"])
        self.assertIsNone(report["input"]["approved_known_sample"])
        self.assertEqual(report["input"]["error_code"], "input_not_allowed")
        self.assertIsNone(report["text_comparison"])
        self.assertEqual(
            sorted(p.name for p in out.iterdir()), [asr_probe.PROBE_REPORT_NAME]
        )
        combined = stdout.getvalue() + json.dumps(report, ensure_ascii=False)
        self.assertNotIn(str(path), combined)
        self.assertNotIn(path.name, combined)
        self.assertNotIn(hashlib.sha256(wav_bytes).hexdigest(), combined)
        self.assertNotIn(secret, combined)
        _assert_no_probe_secrets(self, combined)

        # Public entry points expose no custom whitelist parameter; even
        # rebinding the public constant does not bypass the strict literal
        # verifier used by the real online entry.
        for fn in (
            asr_probe.load_input_wav,
            asr_probe.run_probe,
            asr_probe.run_live_probe,
        ):
            self.assertNotIn("allowed_hashes", inspect.signature(fn).parameters)
        with self.assertRaises(TypeError):
            asr_probe.run_live_probe(
                self._out_dir(),
                input_wav=path,
                credential=secret,
                allowed_hashes={hashlib.sha256(wav_bytes).hexdigest()},
            )
        with self.assertRaises(TypeError):
            asr_probe.run_probe(
                self._out_dir(),
                input_wav=path,
                mode="live",
                offline_scenario=None,
                credential_source="env:DASHSCOPE_API_KEY",
                transport_builder=lambda recorder, deadline: None,
                credential=secret,
                timeout_seconds=1.0,
                allowed_hashes={hashlib.sha256(wav_bytes).hexdigest()},
            )
        digest = hashlib.sha256(wav_bytes).hexdigest()
        out_rebound = self._out_dir()
        stdout_rebound = io.StringIO()
        with mock.patch.object(
            asr_probe, "ALLOWED_LIVE_SAMPLE_SHA256", frozenset({digest})
        ), mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network used after constant rebinding"),
        ) as connect_rebound, mock.patch.dict(
            os.environ, {"DASHSCOPE_API_KEY": secret}, clear=True
        ):
            with contextlib.redirect_stdout(stdout_rebound):
                code_rebound = asr_probe.main(
                    [
                        "--live",
                        "--input-wav",
                        str(path),
                        "--output-dir",
                        str(out_rebound),
                        "--timeout-seconds",
                        "2",
                    ]
                )
        self.assertEqual(code_rebound, 1)
        self.assertEqual(connect_rebound.call_count, 0)
        report_rebound = _load_report(out_rebound)
        self.assertFalse(report_rebound["success"])
        self.assertEqual(report_rebound["failure"]["error_code"], "input_not_allowed")
        self.assertEqual(report_rebound["input"]["error_code"], "input_not_allowed")
        self.assertNotIn(secret, json.dumps(report_rebound, ensure_ascii=False))

        # Missing/unreadable input also fails before any network call.
        out2 = self._out_dir()
        with mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network used for missing input"),
        ) as connect2:
            report2 = asr_probe.run_live_probe(
                out2,
                input_wav=path.parent / "missing.wav",
                credential=secret,
                timeout_seconds=1.0,
            )
        self.assertEqual(connect2.call_count, 0)
        self.assertEqual(report2["failure"]["error_code"], "input_unreadable")
        self.assertNotIn("missing.wav", json.dumps(report2, ensure_ascii=False))

    def test_live_allowed_sample_injects_env_once_and_report_sanitized(self):
        wav_bytes = _short_wav_bytes(120)
        path = self._wav_file(wav_bytes)
        digest = hashlib.sha256(wav_bytes).hexdigest()
        secret = "sk-live-credential-sentinel-0123456789"
        out = self._out_dir()
        fake_ws = asr_probe._OfflineAsrWebSocket("normal")
        stdout = io.StringIO()
        with mock.patch.object(
            asr_probe, "_verify_live_input_bytes", return_value=None
        ) as verify, mock.patch.object(
            asr_probe.StdlibWebSocket, "connect", return_value=fake_ws
        ) as connect, mock.patch.dict(
            os.environ, {"DASHSCOPE_API_KEY": secret}, clear=True
        ):
            with contextlib.redirect_stdout(stdout):
                code = asr_probe.main(
                    [
                        "--live",
                        "--input-wav",
                        str(path),
                        "--output-dir",
                        str(out),
                        "--timeout-seconds",
                        "5",
                    ]
                )
        self.assertEqual(code, 0)
        self.assertEqual(verify.call_count, 1)
        self.assertEqual(verify.call_args.args[0], wav_bytes)
        self.assertEqual(connect.call_count, 1)
        args, kwargs = connect.call_args
        self.assertEqual(args[0], DASHSCOPE_ASR_REALTIME_URL)
        self.assertEqual(args[1]["Authorization"], f"Bearer {secret}")
        self.assertIn("timeout", kwargs)
        self.assertGreater(kwargs["timeout"], 0.0)
        self.assertLessEqual(kwargs["timeout"], 10.0)
        report = _load_report(out)
        self.assertTrue(report["success"])
        self.assertTrue(report["text_match"])
        self.assertEqual(report["mode"], "live")
        self.assertIsNone(report["offline_scenario"])
        self.assertEqual(report["config"]["credential_source"], "env:DASHSCOPE_API_KEY")
        self.assertFalse(report["config"]["credential_value_recorded"])
        self.assertEqual(report["input"]["source"], "explicit_wav")
        self.assertTrue(report["input"]["approved_known_sample"])
        self.assertTrue(report["input"]["allowlist_required"])
        self.assertEqual(report["input"]["converted"]["frames"], 1920)
        self.assertEqual(report["flow"]["automatic_retries"], 0)
        expected_pcm16 = asr_probe.resample_24k_to_16k(
            asr_probe.decode_wav_24k_bytes(wav_bytes)[0]
        )
        self.assertEqual(bytes(fake_ws.append_pcm), expected_pcm16)
        self.assertEqual(fake_ws.commit_count, 1)
        self.assertEqual(fake_ws.finish_count, 1)
        self.assertEqual(
            sorted(p.name for p in out.iterdir()), [asr_probe.PROBE_REPORT_NAME]
        )
        report_text = json.dumps(report, ensure_ascii=False)
        combined = report_text + stdout.getvalue()
        for forbidden in (secret, str(path), path.name, digest):
            self.assertNotIn(forbidden, combined)
        _assert_no_probe_secrets(self, combined)

        # Missing env credential fails before any network/factory call.
        out2 = self._out_dir()
        with mock.patch.object(
            asr_probe, "_verify_live_input_bytes", return_value=None
        ) as verify2, mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network used without credential"),
        ) as connect2, mock.patch.dict(os.environ, {}, clear=True):
            with contextlib.redirect_stdout(io.StringIO()):
                code2 = asr_probe.main(
                    [
                        "--live",
                        "--input-wav",
                        str(path),
                        "--output-dir",
                        str(out2),
                        "--timeout-seconds",
                        "2",
                    ]
                )
        self.assertEqual(code2, 1)
        self.assertEqual(verify2.call_count, 1)
        self.assertEqual(connect2.call_count, 0)
        report2 = _load_report(out2)
        self.assertEqual(report2["failure"]["stage"], "credential")
        self.assertEqual(report2["failure"]["error_code"], "credential_missing")
        self.assertTrue(report2["input"]["approved_known_sample"])
        self.assertNotIn(secret, json.dumps(report2, ensure_ascii=False))

        # Newline-invalid credential rejected before factory/network.
        out3 = self._out_dir()
        bad_secret = "sk-bad-newline-sentinel\n"
        with mock.patch.object(
            asr_probe, "_verify_live_input_bytes", return_value=None
        ) as verify3, mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network used for bad credential"),
        ) as connect3, mock.patch.dict(
            os.environ, {"DASHSCOPE_API_KEY": bad_secret}, clear=True
        ):
            with contextlib.redirect_stdout(io.StringIO()):
                code3 = asr_probe.main(
                    [
                        "--live",
                        "--input-wav",
                        str(path),
                        "--output-dir",
                        str(out3),
                        "--timeout-seconds",
                        "2",
                    ]
                )
        self.assertEqual(code3, 1)
        self.assertEqual(verify3.call_count, 1)
        self.assertEqual(connect3.call_count, 0)
        report3 = _load_report(out3)
        self.assertEqual(report3["failure"]["stage"], "credential")
        self.assertEqual(report3["failure"]["error_code"], "credential_invalid")
        self.assertNotIn("sk-bad-newline-sentinel", json.dumps(report3, ensure_ascii=False))

    def test_live_connect_failure_sanitized_no_retry_and_cleanup(self):
        wav_bytes = _short_wav_bytes(120)
        path = self._wav_file(wav_bytes)
        digest = hashlib.sha256(wav_bytes).hexdigest()
        secret = "sk-live-connect-secret-sentinel"
        out = self._out_dir()
        with mock.patch.object(
            asr_probe, "_verify_live_input_bytes", return_value=None
        ), mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=RuntimeError(f"Bearer {secret} rejected SECRET_RAW"),
        ) as connect:
            report = asr_probe.run_live_probe(
                out,
                input_wav=path,
                credential=secret,
                timeout_seconds=2.0,
            )
        self.assertEqual(connect.call_count, 1)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "connect")
        self.assertEqual(report["failure"]["error_code"], "connection_error")
        self.assertEqual(report["failure"]["category"], "connection_error")
        self.assertIsNone(report["failure"]["http_status"])
        self.assertIsNone(report["failure"]["engine_error_code"])
        self.assertIsNone(report["failure"]["exception_type"])
        self.assertEqual(report["validation"]["errors"], ["connection_error"])
        self.assertEqual(report["flow"]["automatic_retries"], 0)
        self.assertFalse(report["protocol"]["handshake"]["websocket_connected"])
        self.assertTrue(report["cleanup"]["session_closed"])
        self.assertTrue(report["cleanup"]["transport_close_called"])
        self.assertFalse(report["cleanup"]["websocket_closed"])
        self.assertEqual(report["cleanup"]["cleanup_errors"], 0)
        connection = report["connection"]
        self.assertTrue(connection["attempted"])
        self.assertFalse(connection["established"])
        self.assertTrue(connection["never_connected"])
        self.assertTrue(connection["failed"])
        self.assertFalse(connection["websocket_cleanup_required"])
        self.assertTrue(connection["cleanup_ok"])
        self.assertEqual(
            report["protocol"]["connection_error"],
            {
                "code": "connection_error",
                "category": "connection_error",
                "http_status": None,
            },
        )
        self.assertEqual(
            sorted(p.name for p in out.iterdir()), [asr_probe.PROBE_REPORT_NAME]
        )
        report_text = json.dumps(report, ensure_ascii=False)
        for forbidden in (secret, str(path), path.name, digest):
            self.assertNotIn(forbidden, report_text)
        _assert_no_probe_secrets(self, report_text)

    def test_cli_live_requires_input_wav_and_unknown_args_do_not_echo_secrets(self):
        out = self._out_dir()
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as ctx:
                asr_probe.main(["--live", "--output-dir", str(out)])
        self.assertEqual(ctx.exception.code, 2)
        self.assertIn("probe_cli_error=invalid_arguments", stderr.getvalue())
        self.assertEqual(list(out.iterdir()), [])

        secret = "sk-unknown-cli-arg-sentinel"
        stderr2 = io.StringIO()
        with contextlib.redirect_stderr(stderr2):
            with self.assertRaises(SystemExit) as ctx2:
                asr_probe.main(
                    [
                        "--offline",
                        "--api-key",
                        secret,
                        "--output-dir",
                        str(out),
                    ]
                )
        self.assertEqual(ctx2.exception.code, 2)
        self.assertNotIn(secret, stderr2.getvalue())
        self.assertIn("probe_cli_error=invalid_arguments", stderr2.getvalue())


class LiveConnectionFailureTests(ProbeTestCase):
    def test_live_handshake_primary_error_categories_no_cascade_and_cli_summary(self):
        wav_bytes = _short_wav_bytes(120)
        path = self._wav_file(wav_bytes)
        secret = "sk-live-secret-SECRET_CONNECT"
        cases = [
            (
                WebSocketHandshakeError("HTTP 401 InvalidApiKey SECRET_401_RAW", http_status=401),
                "http_401",
                "authentication_failed",
                401,
            ),
            (
                WebSocketHandshakeError("HTTP 403 Forbidden SECRET_403_RAW", http_status=403),
                "http_403",
                "forbidden",
                403,
            ),
            (
                WebSocketHandshakeError("HTTP 429 RateLimited SECRET_429_RAW", http_status=429),
                "http_429",
                "rate_limited",
                429,
            ),
            (
                WebSocketHandshakeError("HTTP 500 ServerError SECRET_500_RAW", http_status=500),
                "http_500",
                "http_error",
                500,
            ),
            (
                WebSocketHandshakeError("handshake closed early SECRET_HS_RAW"),
                "handshake_failed",
                "handshake_failed",
                None,
            ),
            (
                WebSocketConnectionError("TLS SECRET_TLS_RAW", kind="tls"),
                "tls_error",
                "tls_error",
                None,
            ),
            (
                WebSocketConnectionError("TCP SECRET_CONN_RAW", kind="connection"),
                "connection_error",
                "connection_error",
                None,
            ),
            (
                RuntimeError("Bearer sk-raw SECRET_GENERIC_RAW"),
                "connection_error",
                "connection_error",
                None,
            ),
            (
                TimeoutError("SECRET_TIMEOUT_RAW"),
                "connection_timeout",
                "connection_timeout",
                None,
            ),
        ]
        for error, code, category, status in cases:
            with self.subTest(code=code, category=category):
                out = self._out_dir()
                with mock.patch.object(
                    asr_probe, "_verify_live_input_bytes", return_value=None
                ), mock.patch.object(
                    asr_probe.StdlibWebSocket, "connect", side_effect=error
                ) as connect:
                    report = asr_probe.run_live_probe(
                        out,
                        input_wav=path,
                        credential=secret,
                        timeout_seconds=2.0,
                    )
                self.assertEqual(connect.call_count, 1)
                self.assertFalse(report["success"])
                failure = report["failure"]
                self.assertEqual(failure["stage"], "connect")
                self.assertEqual(failure["error_code"], code)
                self.assertEqual(failure["category"], category)
                self.assertEqual(failure["http_status"], status)
                self.assertIsNone(failure["engine_error_code"])
                self.assertIsNone(failure["exception_type"])
                # Only the primary cause is listed; unstarted stages are not
                # emitted as cascaded fake failures.
                self.assertEqual(report["validation"]["errors"], [code])
                self.assertEqual(report["validation"]["warnings"], [])
                connection = report["connection"]
                self.assertEqual(
                    {
                        "attempted": connection["attempted"],
                        "established": connection["established"],
                        "never_connected": connection["never_connected"],
                        "failed": connection["failed"],
                        "error_code": connection["error_code"],
                        "category": connection["category"],
                        "http_status": connection["http_status"],
                        "websocket_cleanup_required": connection[
                            "websocket_cleanup_required"
                        ],
                        "websocket_closed": connection["websocket_closed"],
                        "cleanup_ok": connection["cleanup_ok"],
                    },
                    {
                        "attempted": True,
                        "established": False,
                        "never_connected": True,
                        "failed": True,
                        "error_code": code,
                        "category": category,
                        "http_status": status,
                        "websocket_cleanup_required": False,
                        "websocket_closed": False,
                        "cleanup_ok": True,
                    },
                )
                self.assertEqual(
                    report["cleanup"],
                    {
                        "session_closed": True,
                        "transport_close_called": True,
                        "websocket_closed": False,
                        "cleanup_errors": 0,
                    },
                )
                self.assertEqual(report["flow"]["automatic_retries"], 0)
                self.assertTrue(report["flow"]["open_called"])
                self.assertFalse(report["protocol"]["handshake"]["websocket_connected"])
                self.assertEqual(
                    report["protocol"]["connection_error"],
                    {"code": code, "category": category, "http_status": status},
                )
                serialized = json.dumps(report, ensure_ascii=False)
                self.assertNotIn(secret, serialized)
                self.assertNotIn(str(path), serialized)
                self.assertNotIn(path.name, serialized)
                for marker in (
                    "SECRET_401_RAW",
                    "SECRET_403_RAW",
                    "SECRET_429_RAW",
                    "SECRET_500_RAW",
                    "SECRET_HS_RAW",
                    "SECRET_TLS_RAW",
                    "SECRET_CONN_RAW",
                    "SECRET_GENERIC_RAW",
                    "SECRET_TIMEOUT_RAW",
                    "sk-raw",
                    "InvalidApiKey",
                    "RuntimeError",
                    "TimeoutError",
                    "WebSocketHandshakeError",
                    "WebSocketConnectionError",
                ):
                    self.assertNotIn(marker, serialized)
                self.assertEqual(_load_report(out), report)

        # CLI summary shows primary classification and no raw detail.
        out_cli = self._out_dir()
        stdout = io.StringIO()
        with mock.patch.object(
            asr_probe, "_verify_live_input_bytes", return_value=None
        ), mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=WebSocketHandshakeError(
                "HTTP 401 InvalidApiKey SECRET_CLI_RAW", http_status=401
            ),
        ), mock.patch.dict(
            os.environ, {"DASHSCOPE_API_KEY": secret}, clear=True
        ):
            with contextlib.redirect_stdout(stdout):
                code_cli = asr_probe.main(
                    [
                        "--live",
                        "--input-wav",
                        str(path),
                        "--output-dir",
                        str(out_cli),
                        "--timeout-seconds",
                        "2",
                    ]
                )
        self.assertEqual(code_cli, 1)
        text = stdout.getvalue()
        self.assertIn(
            "failure_stage=connect error_code=http_401", text
        )
        self.assertIn("category=authentication_failed http_status=401", text)
        for forbidden in (
            secret,
            "SECRET_CLI_RAW",
            "InvalidApiKey",
            str(path),
            path.name,
        ):
            self.assertNotIn(forbidden, text)
        report_cli = _load_report(out_cli)
        self.assertEqual(report_cli["failure"]["error_code"], "http_401")
        self.assertEqual(report_cli["validation"]["errors"], ["http_401"])

    def test_connected_but_not_cleaned_is_distinct_from_never_connected(self):
        path = self._wav_file(_short_wav_bytes(120))
        out = self._out_dir()
        base_ws = asr_probe._OfflineAsrWebSocket

        class CloseFailWs(base_ws):
            def close(self, code=1000, reason=""):
                self.close_calls.append((code, reason))
                raise RuntimeError("SECRET_CLOSE_RAW")

        with mock.patch.object(asr_probe, "_OfflineAsrWebSocket", CloseFailWs):
            report = asr_probe.run_offline_probe(
                out,
                input_wav=path,
                scenario="normal",
                timeout_seconds=5.0,
                poll_interval_seconds=0.001,
            )
        self.assertFalse(report["success"])
        self.assertFalse(report["link_success"])
        self.assertEqual(report["failure"]["stage"], "cleanup")
        self.assertEqual(report["failure"]["error_code"], "cleanup_failed")
        self.assertIsNone(report["failure"]["exception_type"])
        self.assertIn("cleanup_failed", report["validation"]["errors"])
        self.assertIn("cleanup_websocket_not_closed", report["validation"]["errors"])
        self.assertIn("cleanup_error", report["validation"]["errors"])
        self.assertTrue(report["results"]["completed_final_count"] == 1)
        self.assertEqual(
            report["cleanup"],
            {
                "session_closed": True,
                "transport_close_called": True,
                "websocket_closed": False,
                "cleanup_errors": 1,
            },
        )
        connection = report["connection"]
        self.assertTrue(connection["attempted"])
        self.assertTrue(connection["established"])
        self.assertFalse(connection["never_connected"])
        self.assertTrue(connection["websocket_cleanup_required"])
        self.assertFalse(connection["websocket_closed"])
        self.assertFalse(connection["cleanup_ok"])
        serialized = json.dumps(report, ensure_ascii=False)
        self.assertNotIn("SECRET_CLOSE_RAW", serialized)
        self.assertNotIn("RuntimeError", serialized)
        self.assertEqual(_load_report(out), report)


class LiveStdlibHandshakeIntegrationTests(ProbeTestCase):
    def test_real_stdlib_401_handshake_becomes_primary_safe_probe_error(self):
        response = (
            b"HTTP/1.1 401 InvalidApiKey SECRET_REASON\r\n"
            b"X-Secret: SECRET_HEADER\r\n\r\nSECRET_BODY"
        )

        class FakeHandshakeSocket:
            def __init__(self):
                self.sent = []
                self.closed = False
                self.close_count = 0
                self.chunks = [response]

            def settimeout(self, timeout):
                self.timeout = timeout

            def setblocking(self, flag):
                self.blocking = flag

            def sendall(self, data):
                self.sent.append(data)

            def recv(self, n):
                if self.chunks:
                    return self.chunks.pop(0)
                return b""

            def close(self):
                self.closed = True
                self.close_count += 1

        fake_socket = FakeHandshakeSocket()
        path = self._wav_file(_short_wav_bytes(120))
        out = self._out_dir()
        secret = "sk-integration-secret-SECRET_KEY"
        class FakeTlsContext:
            def wrap_socket(self, sock, server_hostname=None):
                return sock

        with mock.patch.object(
            asr_probe, "_verify_live_input_bytes", return_value=None
        ), mock.patch.object(
            ws_client.ssl, "create_default_context", return_value=FakeTlsContext()
        ), mock.patch.object(
            ws_client.socket, "create_connection", return_value=fake_socket
        ) as create_connection:
            report = asr_probe.run_live_probe(
                out,
                input_wav=path,
                credential=secret,
                timeout_seconds=2.0,
                connect_timeout_seconds=1.0,
            )
        self.assertEqual(create_connection.call_count, 1)
        self.assertTrue(fake_socket.closed)
        self.assertEqual(fake_socket.close_count, 1)
        self.assertEqual(len(fake_socket.sent), 1)
        request_bytes = fake_socket.sent[0]
        self.assertIn(f"Authorization: Bearer {secret}".encode("ascii"), request_bytes)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "connect")
        self.assertEqual(report["failure"]["error_code"], "http_401")
        self.assertEqual(report["failure"]["category"], "authentication_failed")
        self.assertEqual(report["failure"]["http_status"], 401)
        self.assertEqual(report["validation"]["errors"], ["http_401"])
        self.assertEqual(report["validation"]["warnings"], [])
        self.assertEqual(
            report["connection"],
            {
                "attempted": True,
                "established": False,
                "never_connected": True,
                "failed": True,
                "error_code": "http_401",
                "category": "authentication_failed",
                "http_status": 401,
                "websocket_cleanup_required": False,
                "websocket_closed": False,
                "cleanup_ok": True,
            },
        )
        self.assertEqual(
            report["cleanup"],
            {
                "session_closed": True,
                "transport_close_called": True,
                "websocket_closed": False,
                "cleanup_errors": 0,
            },
        )
        self.assertEqual(
            report["protocol"]["connection_error"],
            {
                "code": "http_401",
                "category": "authentication_failed",
                "http_status": 401,
            },
        )
        self.assertEqual(report["audio_transport"]["sent_bytes"], 0)
        self.assertEqual(report["audio_transport"]["sent_frames"], 0)
        self.assertEqual(report["flow"]["chunks_sent"], 0)
        self.assertEqual(report["flow"]["automatic_retries"], 0)
        serialized = json.dumps(report, ensure_ascii=False)
        for forbidden in (
            secret,
            "SECRET_REASON",
            "SECRET_HEADER",
            "SECRET_BODY",
            "InvalidApiKey",
            "example.test",
            str(path),
            path.name,
            "WebSocketHandshakeError",
            "create_connection",
        ):
            self.assertNotIn(forbidden, serialized)
        _assert_no_probe_secrets(self, serialized)
        self.assertEqual(_load_report(out), report)


class OutputSafetyAsrTests(ProbeTestCase):
    def test_existing_report_symlink_and_lock_rejected_without_touching_history_or_network(self):
        # Existing report file.
        out = self._out_dir()
        report_path = out / asr_probe.PROBE_REPORT_NAME
        report_path.write_bytes(b"historical-report")
        keep = out / "keep.txt"
        keep.write_bytes(b"keep")
        with mock.patch.object(
            asr_probe,
            "_offline_builder",
            side_effect=AssertionError("builder used on report conflict"),
        ), mock.patch.object(
            asr_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network used on report conflict"),
        ) as connect:
            report = asr_probe.run_offline_probe(out, scenario="normal", timeout_seconds=1.0)
        self.assertEqual(connect.call_count, 0)
        self.assertFalse(report["success"])
        self.assertFalse(report["report_written"])
        self.assertEqual(report["failure"]["stage"], "output")
        self.assertEqual(report["failure"]["error_code"], "output_conflict")
        self.assertEqual(report["validation"]["errors"], ["output_conflict"])
        self.assertEqual(report_path.read_bytes(), b"historical-report")
        self.assertEqual(keep.read_bytes(), b"keep")
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            [asr_probe.PROBE_REPORT_NAME, "keep.txt"],
        )
        stdout = io.StringIO()
        with mock.patch.object(
            asr_probe,
            "_offline_builder",
            side_effect=AssertionError("builder used on report conflict"),
        ), contextlib.redirect_stdout(stdout):
            code = asr_probe.main(
                ["--offline", "--output-dir", str(out), "--timeout-seconds", "1"]
            )
        self.assertEqual(code, 1)
        self.assertIn("success=false text_match=None cer=None", stdout.getvalue())
        self.assertIn("failure_stage=output error_code=output_conflict", stdout.getvalue())
        self.assertIn("report=none", stdout.getvalue())
        self.assertEqual(report_path.read_bytes(), b"historical-report")
        self.assertEqual(keep.read_bytes(), b"keep")

        # Existing symlink (valid and dangling) at report path, live path
        # rejects before input read/network.
        for dangling in (False, True):
            with self.subTest(dangling=dangling):
                outer = self._out_dir()
                out2 = outer / "out"
                out2.mkdir()
                victim = outer / "victim.bin"
                victim.write_bytes(b"victim-content")
                link = out2 / asr_probe.PROBE_REPORT_NAME
                link.symlink_to(victim if not dangling else outer / "missing-target")
                original = os.readlink(link)
                path = self._wav_file(_short_wav_bytes(120))
                with mock.patch.object(
                    asr_probe.StdlibWebSocket,
                    "connect",
                    side_effect=AssertionError("network used on symlink conflict"),
                ) as connect2:
                    report2 = asr_probe.run_live_probe(
                        out2,
                        input_wav=path,
                        credential="sk-live-secret",
                        timeout_seconds=1.0,
                    )
                self.assertEqual(connect2.call_count, 0)
                self.assertFalse(report2["success"])
                self.assertEqual(report2["failure"]["error_code"], "output_conflict")
                self.assertTrue(link.is_symlink())
                self.assertEqual(os.readlink(link), original)
                self.assertEqual(victim.read_bytes(), b"victim-content")
                self.assertEqual([p.name for p in out2.iterdir()], [asr_probe.PROBE_REPORT_NAME])

        # Existing lock file: busy rejection, other lock preserved, no files touched.
        out3 = self._out_dir()
        lock = out3 / asr_probe.PROBE_LOCK_NAME
        lock.write_bytes(b"other-run-lock")
        with mock.patch.object(
            asr_probe,
            "_offline_builder",
            side_effect=AssertionError("builder used on busy lock"),
        ):
            report3 = asr_probe.run_offline_probe(out3, scenario="normal", timeout_seconds=1.0)
        self.assertFalse(report3["success"])
        self.assertEqual(report3["failure"]["error_code"], "output_busy")
        self.assertFalse(report3["report_written"])
        self.assertEqual(lock.read_bytes(), b"other-run-lock")
        self.assertEqual([p.name for p in out3.iterdir()], [asr_probe.PROBE_LOCK_NAME])

    def test_concurrent_runs_same_directory_one_holds_lock_other_rejected_busy(self):
        out = self._out_dir()
        keep = out / "keep.txt"
        keep.write_bytes(b"keep")
        first_results = []
        started = threading.Event()

        def run_first():
            started.set()
            first_results.append(
                asr_probe.run_offline_probe(
                    out,
                    scenario="timeout",
                    timeout_seconds=0.25,
                    poll_interval_seconds=0.001,
                )
            )

        thread = threading.Thread(target=run_first)
        thread.start()
        try:
            self.assertTrue(started.wait(1.0))
            lock = out / asr_probe.PROBE_LOCK_NAME
            deadline = time.monotonic() + 2.0
            while not lock.exists() and time.monotonic() < deadline:
                time.sleep(0.001)
            self.assertTrue(lock.exists())
            second = asr_probe.run_offline_probe(
                out, scenario="normal", timeout_seconds=1.0, poll_interval_seconds=0.001
            )
            self.assertFalse(second["success"])
            self.assertEqual(second["failure"]["stage"], "output")
            self.assertEqual(second["failure"]["error_code"], "output_busy")
            self.assertFalse(second["report_written"])
            self.assertTrue(lock.exists())
        finally:
            thread.join(timeout=3.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(first_results), 1)
        first = first_results[0]
        self.assertFalse(first["success"])
        self.assertEqual(first["failure"]["error_code"], "wall_timeout")
        self.assertTrue(first["report_written"])
        self.assertEqual(keep.read_bytes(), b"keep")
        self.assertFalse((out / asr_probe.PROBE_LOCK_NAME).exists())
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            sorted(["keep.txt", asr_probe.PROBE_REPORT_NAME]),
        )
        self.assertEqual(_load_report(out)["failure"]["error_code"], "wall_timeout")

    def test_unexpected_exception_and_report_write_failure_clean_only_own_files(self):
        # Exception after probe run before report publication: lock released,
        # no report left, unrelated file preserved, exception text not printed.
        out = self._out_dir()
        keep = out / "keep.txt"
        keep.write_bytes(b"keep")
        secret_message = "SECRET_UNEXPECTED_EXCEPTION_TEXT"
        stdout = io.StringIO()
        with mock.patch.object(
            asr_probe,
            "_build_timing_report",
            side_effect=RuntimeError(secret_message),
        ), contextlib.redirect_stdout(stdout):
            code = asr_probe.main(
                ["--offline", "--output-dir", str(out), "--timeout-seconds", "2"]
            )
        self.assertEqual(code, 2)
        self.assertNotIn(secret_message, stdout.getvalue())
        self.assertEqual(
            sorted(p.name for p in out.iterdir()), ["keep.txt"]
        )
        self.assertFalse((out / asr_probe.PROBE_LOCK_NAME).exists())

        # Report write failure: no report file, no artifacts, unrelated preserved,
        # sanitized in-memory failure result.
        out2 = self._out_dir()
        keep2 = out2 / "keep.txt"
        keep2.write_bytes(b"keep")
        with mock.patch.object(
            asr_probe,
            "atomic_write_json_exclusive",
            side_effect=OSError("SECRET_REPORT_WRITE_FAILURE"),
        ):
            report = asr_probe.run_offline_probe(
                out2, scenario="normal", timeout_seconds=2.0, poll_interval_seconds=0.001
            )
        self.assertFalse(report["success"])
        self.assertFalse(report["report_written"])
        self.assertEqual(report["failure"]["error_code"], "output_write_failed")
        self.assertIn("report_write_failed", report["validation"]["errors"])
        self.assertNotIn("SECRET_REPORT_WRITE_FAILURE", json.dumps(report, ensure_ascii=False))
        self.assertEqual(sorted(p.name for p in out2.iterdir()), ["keep.txt"])
        self.assertEqual(keep2.read_bytes(), b"keep")
        self.assertFalse((out2 / asr_probe.PROBE_LOCK_NAME).exists())


if __name__ == "__main__":
    unittest.main()
