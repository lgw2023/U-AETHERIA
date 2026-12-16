import contextlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
import wave
from unittest import mock

from dashscope_realtime import (
    DASHSCOPE_MODEL,
    DASHSCOPE_REALTIME_URL,
    DASHSCOPE_SERVICE,
    DASHSCOPE_VOICE,
    DashScopeRealtimeTransport,
)
import tts_probe
from synthetic import tone_pcm
from voice_engine import (
    EngineDiagnostics,
    LipSyncCue,
    SegmentReceipt,
    TurnReceipt,
)

_HERE = Path(__file__).resolve().parent


class _GuardEnviron:
    """Fails if offline mode touches the credential env var (stdlib locale reads allowed)."""

    def get(self, key, default=None):
        if key == "DASHSCOPE_API_KEY":
            raise AssertionError("credential environment was read in offline mode")
        return default

    def __getitem__(self, key):
        if key == "DASHSCOPE_API_KEY":
            raise AssertionError("credential environment was read in offline mode")
        raise KeyError(key)

    def __contains__(self, key):
        if key == "DASHSCOPE_API_KEY":
            raise AssertionError("credential environment was read in offline mode")
        return False

    def __iter__(self):
        return iter(())

    def __len__(self):
        return 0


def _load_report(out_dir: Path):
    return json.loads((out_dir / tts_probe.PROBE_REPORT_NAME).read_text(encoding="utf-8"))


def _assert_no_sensitive_leak(test: unittest.TestCase, text: str) -> None:
    forbidden = [
        tts_probe.PROBE_SEGMENT_TEXTS[0],
        tts_probe.PROBE_SEGMENT_TEXTS[1],
        tts_probe._OFFLINE_CREDENTIAL,
        tts_probe._OFFLINE_SENTINEL_MESSAGE,
        tts_probe._OFFLINE_SENTINEL_ID,
        tts_probe._OFFLINE_SENTINEL_CODE,
    ]
    for value in forbidden:
        test.assertNotIn(value, text)


class ProbeTestCase(unittest.TestCase):
    def _out_dir(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix=".tts_probe_test_", dir=str(_HERE))
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def _run(self, scenario: str, *, timeout_seconds: float = 2.0, poll_interval_seconds: float = 0.001):
        out = self._out_dir()
        report = tts_probe.run_offline_probe(
            out,
            scenario=scenario,
            timeout_seconds=timeout_seconds,
            poll_interval_seconds=poll_interval_seconds,
        )
        return out, report


class OfflineNormalTests(ProbeTestCase):
    def test_normal_two_segment_offline_probe_success_wav_metrics_and_report(self):
        out, report = self._run("normal")
        self.assertTrue(report["success"])
        self.assertEqual(report["mode"], "offline")
        self.assertEqual(report["offline_scenario"], "normal")
        self.assertIsNone(report["failure"])
        self.assertTrue(report["validation"]["passed"])
        self.assertEqual(report["validation"]["errors"], [])
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            ["tts_probe.wav", "tts_probe_report.json"],
        )
        on_disk = _load_report(out)
        self.assertEqual(on_disk, report)
        self.assertTrue(report["report_written"])
        _assert_no_sensitive_leak(self, json.dumps(report, ensure_ascii=False))
        _assert_no_sensitive_leak(self, (out / tts_probe.PROBE_REPORT_NAME).read_text(encoding="utf-8"))

        # Config remains the fixed DashScope/Momo/commit/24k mono PCM16LE setup.
        cfg = report["config"]
        self.assertEqual(cfg["service"], DASHSCOPE_SERVICE)
        self.assertEqual(cfg["model"], DASHSCOPE_MODEL)
        self.assertEqual(cfg["voice"], DASHSCOPE_VOICE)
        self.assertEqual(cfg["endpoint"], DASHSCOPE_REALTIME_URL)
        self.assertEqual(cfg["mode"], "commit")
        self.assertEqual(cfg["response_format"], "pcm")
        self.assertEqual(cfg["sample_rate"], 24000)
        self.assertEqual((cfg["channels"], cfg["sample_width"]), (1, 2))
        self.assertEqual(cfg["expected_segments"], 2)
        self.assertEqual(cfg["automatic_retries"], 0)
        self.assertEqual(cfg["engine_virtual_timeouts"], "disabled")
        self.assertFalse(cfg["credential_value_recorded"])

        # Flow: handshake session.updated -> first append -> first PCM -> second append + seal.
        flow = report["flow"]
        self.assertTrue(flow["open_called"])
        self.assertTrue(flow["handshake_session_updated_observed"])
        self.assertTrue(flow["first_segment_appended"])
        self.assertTrue(flow["first_segment_append_after_session_updated"])
        self.assertTrue(flow["first_valid_pcm_observed_before_second_append"])
        self.assertEqual(flow["second_segment_append_calls"], 1)
        self.assertEqual(flow["explicit_end_input_calls"], 1)
        self.assertTrue(flow["end_input_returned"])
        self.assertEqual(flow["automatic_retries"], 0)

        # Wall-clock timing vs virtual playback clock are distinct.
        timing = report["timing"]
        self.assertIn("monotonic", timing["wall_clock"])
        for key in (
            "connection_establishment_ms",
            "open_turn_total_ms",
            "startup_to_first_valid_pcm_ms",
            "first_segment_submit_to_first_valid_pcm_ms",
            "handshake_ready_to_first_valid_pcm_ms",
            "second_append_wall_ms",
            "end_input_wall_ms",
            "wall_total_ms",
        ):
            self.assertIsNotNone(timing[key], key)
            self.assertGreaterEqual(timing[key], 0.0, key)
        self.assertGreaterEqual(
            timing["startup_to_first_valid_pcm_ms"],
            timing["first_segment_submit_to_first_valid_pcm_ms"],
        )
        self.assertGreaterEqual(
            timing["handshake_ready_to_first_valid_pcm_ms"],
            timing["first_segment_submit_to_first_valid_pcm_ms"],
        )
        self.assertGreaterEqual(
            timing["second_append_after_first_valid_pcm_ms"],
            0.0,
        )
        net = timing["network_receive"]
        self.assertEqual(len(net["per_segment"]), 2)
        for index, seg in enumerate(net["per_segment"]):
            self.assertEqual(seg["segment"], index)
            self.assertIsNotNone(seg["first_valid_pcm_wall_ms"])
            self.assertIsNotNone(seg["last_valid_pcm_wall_ms"])
            self.assertGreaterEqual(seg["receive_span_ms"], 0.0)
            self.assertEqual(seg["audio_event_count"], 2)
            self.assertEqual(seg["valid_pcm_event_count"], 2)
            self.assertEqual(seg["inter_arrival"]["count"], 1)
            self.assertGreater(seg["bytes_received"], 0)
        self.assertIsNotNone(net["between_segments_first_pcm_ms"])
        self.assertIsNotNone(net["between_segments_audio_gap_ms"])
        self.assertGreaterEqual(net["between_segments_first_pcm_ms"], 0.0)
        self.assertEqual(net["all_valid_pcm_inter_arrival"]["count"], 3)
        virtual = timing["virtual_playback"]
        self.assertIn("not wall", virtual["clock"])
        self.assertEqual(virtual["total_consumed_ms"], 220.0)
        self.assertEqual(virtual["engine_now_ms"], 220)
        self.assertEqual(virtual["first_audio_cue_start_ms"], 0)
        self.assertEqual(virtual["last_audio_cue_end_ms"], 220)
        self.assertGreater(virtual["sink_consumed_blocks"], 0)

        # Protocol whitelist/observation, handshake, and safe field facts only.
        protocol = report["protocol"]
        handshake = protocol["handshake"]
        for state in (
            "websocket_connected",
            "session_created",
            "session_updated",
            "finish_sent",
            "session_finished",
            "websocket_closed",
        ):
            self.assertTrue(handshake[state], state)
        self.assertEqual(
            protocol["client_event_order"],
            [
                "session.update",
                "input_text_buffer.append",
                "input_text_buffer.commit",
                "input_text_buffer.append",
                "input_text_buffer.commit",
                "session.finish",
            ],
        )
        self.assertEqual(
            protocol["client_event_counts"],
            {
                "session.update": 1,
                "input_text_buffer.append": 2,
                "input_text_buffer.commit": 2,
                "session.finish": 1,
            },
        )
        order = protocol["server_event_order"]
        self.assertEqual(
            order[:7],
            [
                "session.created",
                "session.updated",
                "response.created",
                "response.audio.delta",
                "response.audio.delta",
                "response.audio.done",
                "response.done",
            ],
        )
        self.assertEqual(protocol["server_event_counts"]["response.created"], 2)
        self.assertEqual(protocol["server_event_counts"]["response.audio.delta"], 4)
        self.assertEqual(protocol["server_event_counts"]["response.audio.done"], 2)
        self.assertEqual(protocol["server_event_counts"]["response.done"], 2)
        self.assertIn("session.finished", order)
        facts = protocol["server_event_facts_first_seen"]
        self.assertTrue(facts["session.created"]["enums"]["session_model_matches_fixed"])
        self.assertFalse(facts["session.created"]["enums"]["session_voice_matches_fixed"])
        self.assertFalse(facts["session.created"]["enums"]["session_mode_is_commit"])
        self.assertTrue(facts["session.updated"]["enums"]["session_voice_matches_fixed"])
        self.assertTrue(facts["session.updated"]["enums"]["session_mode_is_commit"])
        self.assertTrue(facts["session.updated"]["enums"]["session_format_is_pcm"])
        self.assertTrue(facts["session.updated"]["enums"]["session_sample_rate_matches"])
        self.assertEqual(facts["response.done"]["enums"]["response_status"], "completed")
        self.assertTrue(facts["response.audio.delta"]["fields"]["response_id_present"])
        self.assertTrue(facts["response.audio.delta"]["fields"]["delta_present"])
        self.assertIsNone(protocol["abort_code"])
        # Facts contain only booleans/safe enum strings, never raw payloads.
        facts_text = json.dumps(facts, ensure_ascii=False)
        self.assertNotIn(tts_probe._OFFLINE_SENTINEL_ID, facts_text)

        # Audio metrics and WAV export.
        audio = report["audio"]
        self.assertEqual(audio["wav_file"], "tts_probe.wav")
        self.assertTrue(audio["wav_written"])
        self.assertEqual(audio["wav_bytes"], 10560)
        self.assertTrue(audio["received_consumed_bytes_match"])
        self.assertEqual(audio["consumed_order"], [0, 1])
        self.assertEqual(audio["total_frames"], 5280)
        self.assertEqual(audio["total_duration_ms"], 220.0)
        self.assertEqual(audio["total_bytes"], 10560)
        segments = audio["segments"]
        self.assertEqual([s["segment"] for s in segments], [0, 1])
        self.assertEqual([s["frames"] for s in segments], [2880, 2400])
        self.assertEqual([s["duration_ms"] for s in segments], [120.0, 100.0])
        self.assertEqual([s["bytes"] for s in segments], [5760, 4800])
        for seg in segments:
            self.assertTrue(seg["has_sound"])
            self.assertGreater(seg["rms_normalized"], 0.0)
            self.assertGreater(seg["peak_lsb"], 0)
            self.assertGreater(seg["silence_ratio"], 0.0)
            self.assertLess(seg["silence_ratio"], 1.0)
            self.assertEqual(seg["clipping_ratio"], 0.0)
        self.assertEqual(audio["quality_warnings"], [])
        thresholds = audio["thresholds"]
        self.assertEqual(thresholds["silence_threshold_lsb"], tts_probe.SILENCE_THRESHOLD_LSB)
        self.assertEqual(thresholds["clip_threshold_lsb"], tts_probe.CLIP_THRESHOLD_LSB)

        wav_path = out / tts_probe.PROBE_WAV_NAME
        with wave.open(str(wav_path), "rb") as wav_file:
            self.assertEqual(wav_file.getnchannels(), 1)
            self.assertEqual(wav_file.getsampwidth(), 2)
            self.assertEqual(wav_file.getframerate(), 24000)
            self.assertEqual(wav_file.getnframes(), 5280)
            raw = wav_file.readframes(wav_file.getnframes())
        self.assertEqual(len(raw), 10560)
        metrics = tts_probe._pcm_metrics(raw)
        self.assertTrue(metrics["has_sound"])

        # Receipts/lipsync summaries (no engine/internal identifiers).
        receipts = report["receipts"]
        self.assertEqual(receipts["segment_terminal_count"], 2)
        self.assertEqual([s["segment"] for s in receipts["segments"]], [0, 1])
        for seg in receipts["segments"]:
            self.assertEqual(seg["state"], "completed")
            self.assertTrue(seg["terminal"])
            self.assertTrue(seg["received_complete"])
            self.assertTrue(seg["playback_complete"])
            self.assertEqual(seg["consumed_bytes"], seg["received_bytes"])
            for forbidden in ("playback_id", "turn_id", "segment_id"):
                self.assertNotIn(forbidden, seg)
        turn = receipts["turn"]
        self.assertEqual(turn["state"], "completed")
        self.assertTrue(turn["terminal"])
        self.assertEqual(turn["segment_states"], ["completed", "completed"])
        self.assertEqual(turn["consumed_bytes"], 10560)
        self.assertEqual(turn["position_ms"], 220.0)
        self.assertIsNone(turn["error_code"])
        for forbidden in ("playback_id", "turn_id", "error_message"):
            self.assertNotIn(forbidden, turn)
        self.assertEqual(receipts["turn_receipt_count"], 1)
        self.assertFalse(receipts["engine_diagnostics"]["active"])
        self.assertTrue(receipts["engine_diagnostics"]["closed"])

        lipsync = report["lipsync"]
        self.assertGreater(lipsync["cue_count"], 0)
        self.assertGreater(lipsync["counts"]["audio"], 0)
        self.assertEqual(lipsync["counts"]["reset"], 1)
        self.assertTrue(lipsync["reset_zero"])
        self.assertTrue(lipsync["current_mouth_zero"])
        self.assertTrue(lipsync["cues_included"])
        self.assertEqual(lipsync["first_audio_cue_start_ms"], 0)
        self.assertEqual(lipsync["last_audio_cue_end_ms"], 220)
        self.assertEqual(lipsync["cues"][-1]["kind"], "reset")
        self.assertEqual(lipsync["cues"][-1]["openness"], 0.0)
        self.assertEqual(lipsync["cues"][-1]["rms"], 0.0)
        for cue in lipsync["cues"]:
            self.assertEqual(
                set(cue), {"seq", "kind", "start_ms", "end_ms", "openness", "rms", "reason"}
            )
            self.assertNotIn("playback_id", cue)
            self.assertNotIn("turn_id", cue)
        self.assertEqual(
            report["cleanup"],
            {
                "cleanup_errors": 0,
                "engine_closed": True,
                "transport_close_called": True,
                "websocket_closed": True,
            },
        )

    def test_chunk_invariance_offline_normal_pcm_and_wav_same_across_runs(self):
        out1, report1 = self._run("normal")
        out2, report2 = self._run("normal")
        self.assertEqual((out1 / tts_probe.PROBE_WAV_NAME).read_bytes(), (out2 / tts_probe.PROBE_WAV_NAME).read_bytes())
        self.assertEqual(report1["audio"]["segments"], report2["audio"]["segments"])
        self.assertEqual(report1["receipts"], report2["receipts"])
        self.assertEqual(report1["lipsync"]["cues"], report2["lipsync"]["cues"])
        self.assertEqual(report1["protocol"]["server_event_order"], report2["protocol"]["server_event_order"])


class OfflineFailureTests(ProbeTestCase):
    def test_error_scenario_sanitized_failure_no_secret_leak_and_cleanup(self):
        out = self._out_dir()
        # Unrelated user files are never touched; only this run's report is written.
        (out / "keep.txt").write_bytes(b"unrelated-user-file")
        report = tts_probe.run_offline_probe(
            out, scenario="error", timeout_seconds=2.0, poll_interval_seconds=0.001
        )
        self.assertFalse(report["success"])
        self.assertFalse(report["validation"]["passed"])
        self.assertEqual(report["failure"]["error_code"], "engine_failed")
        self.assertEqual(report["failure"]["engine_error_code"], "upstream_or_unknown")
        self.assertEqual(report["failure"]["stage"], "first_audio")
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            ["keep.txt", "tts_probe_report.json"],
        )
        self.assertEqual((out / "keep.txt").read_bytes(), b"unrelated-user-file")
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertFalse((out / tts_probe.PROBE_LOCK_NAME).exists())
        self.assertFalse(report["audio"]["wav_written"])
        self.assertIsNone(report["audio"]["wav_file"])
        raw_text = (out / tts_probe.PROBE_REPORT_NAME).read_text(encoding="utf-8")
        _assert_no_sensitive_leak(self, raw_text)
        _assert_no_sensitive_leak(self, json.dumps(report, ensure_ascii=False))

        # Protocol diagnostics still expose whitelisted event/field facts only.
        protocol = report["protocol"]
        self.assertEqual(protocol["abort_code"], "other")
        self.assertEqual(protocol["server_event_order"][-1], "error")
        error_facts = protocol["server_event_facts_first_seen"]["error"]
        self.assertTrue(error_facts["fields"]["error_present"])
        self.assertTrue(error_facts["fields"]["error_code_present"])
        self.assertTrue(error_facts["fields"]["error_message_present"])
        self.assertTrue(error_facts["enums"]["error_code_is_str"])
        self.assertTrue(error_facts["enums"]["error_code_is_safe_token"])
        self.assertTrue(error_facts["enums"]["error_message_is_str"])
        self.assertNotIn("OFFLINE", json.dumps(error_facts, ensure_ascii=False))
        self.assertEqual(
            report["cleanup"],
            {
                "cleanup_errors": 0,
                "engine_closed": True,
                "transport_close_called": True,
                "websocket_closed": True,
            },
        )
        # CLI exit code/non-leak for the same path.
        out_cli = self._out_dir()
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = tts_probe.main(
                ["--offline", "--scenario", "error", "--output-dir", str(out_cli), "--timeout-seconds", "2"]
            )
        self.assertEqual(code, 1)
        cli_text = stdout.getvalue()
        _assert_no_sensitive_leak(self, cli_text)
        self.assertIn("success=false", cli_text)
        self.assertIn("failure_stage=first_audio", cli_text)
        self.assertFalse((out_cli / tts_probe.PROBE_WAV_NAME).exists())

    def test_timeout_scenario_uses_real_wall_deadline_cleans_up_and_leaves_no_wav(self):
        out = self._out_dir()
        started = time.monotonic()
        report = tts_probe.run_offline_probe(
            out,
            scenario="timeout",
            timeout_seconds=0.05,
            poll_interval_seconds=0.001,
        )
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.04)
        self.assertLess(elapsed, 2.0)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["error_code"], "wall_timeout")
        self.assertEqual(report["failure"]["stage"], "first_audio")
        self.assertFalse(report["validation"]["passed"])
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["tts_probe_report.json"])
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertEqual(report["protocol"]["server_event_order"][-1], "response.created")
        self.assertTrue(report["protocol"]["handshake"]["session_updated"])
        self.assertFalse(report["protocol"]["handshake"]["finish_sent"])
        self.assertTrue(report["protocol"]["handshake"]["websocket_closed"])
        self.assertEqual(
            report["cleanup"],
            {
                "cleanup_errors": 0,
                "engine_closed": True,
                "transport_close_called": True,
                "websocket_closed": True,
            },
        )
        with contextlib.redirect_stdout(io.StringIO()):
            code = tts_probe.main(
                ["--offline", "--scenario", "timeout", "--output-dir", str(self._out_dir()), "--timeout-seconds", "0.03"]
            )
        self.assertEqual(code, 1)

    def test_missing_credential_offline_never_builds_transport_or_network(self):
        out = self._out_dir()
        def forbidden_builder(recorder, deadline):
            raise AssertionError("transport builder used without credential")

        with mock.patch.object(
            tts_probe, "_offline_builder", return_value=forbidden_builder
        ) as builder_factory:
            report = tts_probe.run_offline_probe(
                out, scenario="missing_credential", timeout_seconds=1.0
            )
        self.assertEqual(builder_factory.call_count, 0)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "credential")
        self.assertEqual(report["failure"]["error_code"], "credential_missing")
        self.assertEqual(report["config"]["credential_source"], "offline_none")
        self.assertFalse(report["cleanup"]["engine_closed"])
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["tts_probe_report.json"])

    def test_abnormal_audio_scenarios_are_never_marked_success(self):
        expectations = {
            "silent": ("validation", "validation_failed", ["segment_0_silent", "segment_1_silent"]),
            "empty": ("first_audio", "engine_failed", ["segment_0_empty"]),
            "odd_pcm": ("first_audio", "engine_failed", ["segment_0_odd_pcm_byte_count"]),
            "one_segment": ("finalize", "engine_failed", ["segment_1_empty"]),
        }
        for scenario, (stage, failure_code, required_errors) in expectations.items():
            with self.subTest(scenario=scenario):
                out, report = self._run(scenario, timeout_seconds=2.0)
                self.assertFalse(report["success"])
                self.assertFalse(report["validation"]["passed"])
                self.assertEqual(report["failure"]["stage"], stage)
                self.assertEqual(report["failure"]["error_code"], failure_code)
                self.assertEqual(report["failure"]["engine_error_code"], {
                    "silent": None,
                    "empty": "empty_segment",
                    "odd_pcm": "odd_pcm_byte_count",
                    "one_segment": "connection_closed",
                }[scenario])
                for error in required_errors:
                    self.assertIn(error, report["validation"]["errors"])
                self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
                self.assertFalse(report["audio"]["wav_written"])
                self.assertIsNone(report["audio"]["wav_file"])
                self.assertEqual(sorted(p.name for p in out.iterdir()), ["tts_probe_report.json"])
                self.assertEqual(
                    report["cleanup"],
                    {
                        "cleanup_errors": 0,
                        "engine_closed": True,
                        "transport_close_called": True,
                        "websocket_closed": True,
                    },
                )
                if scenario == "silent":
                    self.assertEqual(report["receipts"]["turn"]["state"], "completed")
                    self.assertTrue(report["audio"]["received_consumed_bytes_match"])
                    self.assertEqual(
                        [s["rms_normalized"] for s in report["audio"]["segments"]],
                        [0.0, 0.0],
                    )
                    self.assertEqual(
                        [s["silence_ratio"] for s in report["audio"]["segments"]],
                        [1.0, 1.0],
                    )
                if scenario == "one_segment":
                    self.assertTrue(report["flow"]["first_valid_pcm_observed_before_second_append"])
                    self.assertGreater(report["audio"]["segments"][0]["bytes"], 0)

    def test_validate_evidence_rejects_one_segment_even_with_completed_looking_receipts(self):
        pcm = tone_pcm(40, amplitude=0.35, sample_rate=24000)
        frames = len(pcm) // 2
        metrics = tts_probe._pcm_metrics(pcm)
        segment = SegmentReceipt(
            playback_id=1,
            turn_id="synthetic",
            seq=0,
            segment_id="s0",
            state="completed",
            terminal=True,
            received_bytes=len(pcm),
            received_frames=frames,
            received_complete=True,
            consumed_bytes=len(pcm),
            consumed_frames=frames,
            position_ms=40.0,
            received_ms=40.0,
            playback_complete=True,
            reason=None,
        )
        turn = TurnReceipt(
            playback_id=1,
            turn_id="synthetic",
            state="completed",
            terminal=True,
            segment_states=("completed",),
            received_bytes=len(pcm),
            consumed_bytes=len(pcm),
            consumed_frames=frames,
            position_ms=40.0,
            reason="completed",
            error_code=None,
            error_message=None,
        )
        diagnostics = EngineDiagnostics(
            active=False,
            closed=True,
            playback_id=None,
            turn_id=None,
            current_seq=None,
            now_ms=40,
            current_mouth=0.0,
            engine_buffered_bytes=0,
            sink_pending_bytes=0,
            dropped_events=0,
            discarded_bytes_total=0,
            last_error_code=None,
            last_error_message=None,
            callback_errors=0,
            transport_stop_errors=0,
        )
        lipsync = [
            LipSyncCue(1, "synthetic", 0, "audio", 0, 40, 0.2, 0.2, None),
            LipSyncCue(1, "synthetic", None, "reset", 40, 40, 0.0, 0.0, "completed"),
        ]
        flow = {
            "handshake_session_updated_observed": True,
            "first_segment_append_after_session_updated": True,
            "second_segment_append_calls": 1,
            "first_valid_pcm_observed_before_second_append": True,
            "explicit_end_input_calls": 1,
            "end_input_returned": True,
        }
        protocol = {
            "handshake": {
                "websocket_connected": True,
                "session_created": True,
                "session_updated": True,
                "websocket_closed": True,
            },
            "client_event_counts": {
                "input_text_buffer.append": 2,
                "input_text_buffer.commit": 2,
                "session.finish": 1,
            },
            "abort_code": None,
            "server_event_order": [],
        }
        cleanup = {
            "engine_closed": True,
            "transport_close_called": True,
            "websocket_closed": True,
        }
        errors, _ = tts_probe.validate_probe_evidence(
            turn_receipts=[turn],
            segment_receipts=[segment],
            received_pcm={0: pcm},
            consumed_pcm={0: pcm},
            consumed_seq_blocks=[0],
            lipsync_timeline=lipsync,
            current_mouth=0.0,
            diagnostics=diagnostics,
            quality={0: metrics, 1: tts_probe._pcm_metrics(b"")},
            flow=flow,
            protocol=protocol,
            cleanup=cleanup,
        )
        self.assertIn("segment_1_empty", errors)
        self.assertIn("segment_1_terminal_receipt_missing", errors)
        self.assertIn("turn_segment_states_not_both_completed", errors)
        self.assertIn("consumed_segment_order_mismatch", errors)
        self.assertIn("lipsync_missing_segment_audio", errors)
        self.assertFalse(errors == [])


class OutputSafetyTests(ProbeTestCase):
    def _assert_no_probe_artifacts_except(self, out: Path, allowed: list[str]) -> None:
        self.assertEqual(sorted(p.name for p in out.iterdir()), sorted(allowed))
        self.assertFalse((out / tts_probe.PROBE_LOCK_NAME).exists())
        self.assertFalse(any(p.name.startswith(".tts_probe_") for p in out.iterdir()))

    def test_existing_wav_or_report_rejected_before_builder_with_history_unchanged(self):
        for existing_name, existing_bytes in (
            (tts_probe.PROBE_WAV_NAME, b"historical-wav-evidence"),
            (tts_probe.PROBE_REPORT_NAME, b"historical-report-evidence"),
        ):
            with self.subTest(existing=existing_name):
                out = self._out_dir()
                target = out / existing_name
                target.write_bytes(existing_bytes)
                unrelated = out / "keep.txt"
                unrelated.write_bytes(b"keep")
                built = []

                def forbidden_builder(recorder, deadline):
                    built.append(True)
                    raise AssertionError("transport builder must not run on output conflict")

                with mock.patch.object(
                    tts_probe, "_offline_builder", return_value=forbidden_builder
                ):
                    report = tts_probe.run_offline_probe(
                        out, scenario="normal", timeout_seconds=2.0
                    )
                self.assertEqual(built, [])
                self.assertFalse(report["success"])
                self.assertFalse(report["validation"]["passed"])
                self.assertFalse(report["report_written"])
                self.assertEqual(report["failure"]["stage"], "output")
                self.assertEqual(report["failure"]["error_code"], "output_conflict")
                self.assertIn("output_conflict", report["validation"]["errors"])
                self.assertFalse(report["audio"]["wav_written"])
                self.assertIsNone(report["audio"]["wav_file"])
                self.assertEqual(target.read_bytes(), existing_bytes)
                self.assertEqual(unrelated.read_bytes(), b"keep")
                self._assert_no_probe_artifacts_except(
                    out, [existing_name, "keep.txt"]
                )
                # CLI must exit nonzero, preserve history, and not report a written report.
                stdout = io.StringIO()
                with mock.patch.object(
                    tts_probe, "_offline_builder", return_value=forbidden_builder
                ), contextlib.redirect_stdout(stdout):
                    code = tts_probe.main(
                        ["--offline", "--output-dir", str(out), "--timeout-seconds", "2"]
                    )
                self.assertEqual(code, 1)
                self.assertIn("success=false", stdout.getvalue())
                self.assertIn("error_code=output_conflict", stdout.getvalue())
                self.assertIn("report=none", stdout.getvalue())
                self.assertEqual(target.read_bytes(), existing_bytes)
                self.assertEqual(unrelated.read_bytes(), b"keep")
                self._assert_no_probe_artifacts_except(
                    out, [existing_name, "keep.txt"]
                )

    def test_existing_symlink_at_probe_output_rejected_and_targets_unchanged(self):
        cases = ("wav_valid_symlink", "report_valid_symlink", "wav_dangling_symlink", "report_dangling_symlink")
        for case in cases:
            with self.subTest(case=case):
                outer = self._out_dir()
                out = outer / "out"
                out.mkdir()
                victim = outer / "victim.bin"
                victim.write_bytes(b"victim-content")
                if case == "wav_valid_symlink":
                    link_path = out / tts_probe.PROBE_WAV_NAME
                    link_path.symlink_to(victim)
                elif case == "report_valid_symlink":
                    link_path = out / tts_probe.PROBE_REPORT_NAME
                    link_path.symlink_to(victim)
                elif case == "wav_dangling_symlink":
                    link_path = out / tts_probe.PROBE_WAV_NAME
                    link_path.symlink_to(outer / "missing-target")
                else:
                    link_path = out / tts_probe.PROBE_REPORT_NAME
                    link_path.symlink_to(outer / "missing-target")
                original_link_target = os.readlink(link_path)
                built = []

                def forbidden_builder(recorder, deadline):
                    built.append(True)
                    raise AssertionError("builder used on symlink conflict")

                with mock.patch.object(
                    tts_probe, "_offline_builder", return_value=forbidden_builder
                ):
                    report = tts_probe.run_offline_probe(
                        out, scenario="normal", timeout_seconds=1.0
                    )
                self.assertEqual(built, [])
                self.assertFalse(report["success"])
                self.assertEqual(report["failure"]["stage"], "output")
                self.assertEqual(report["failure"]["error_code"], "output_conflict")
                self.assertTrue(link_path.is_symlink())
                self.assertEqual(os.readlink(link_path), original_link_target)
                self.assertEqual(victim.read_bytes(), b"victim-content")
                self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists() and case != "wav_valid_symlink" and case != "wav_dangling_symlink")
                # Only the original symlink entry may exist in out; no lock/report/temp.
                self.assertEqual([p.name for p in out.iterdir()], [link_path.name])
                self.assertFalse((out / tts_probe.PROBE_LOCK_NAME).exists())
                self.assertFalse(any(p.name.startswith(".tts_probe_") for p in out.iterdir()))
                # Live path must reject before any network connection as well.
                connect_calls = []
                with mock.patch.object(
                    tts_probe.StdlibWebSocket,
                    "connect",
                    side_effect=lambda *a, **k: connect_calls.append(1),
                ):
                    live_report = tts_probe.run_live_probe(
                        out,
                        credential="sk-synthetic-test-credential",
                        timeout_seconds=1.0,
                    )
                self.assertEqual(connect_calls, [])
                self.assertFalse(live_report["success"])
                self.assertEqual(live_report["failure"]["error_code"], "output_conflict")
                self.assertTrue(link_path.is_symlink())
                self.assertEqual(victim.read_bytes(), b"victim-content")

    def test_output_path_is_file_rejected_safely_before_builder(self):
        outer = self._out_dir()
        output_file = outer / "not-a-dir"
        output_file.write_bytes(b"history-file")
        built = []

        def forbidden_builder(recorder, deadline):
            built.append(True)
            raise AssertionError("builder used for invalid output path")

        with mock.patch.object(
            tts_probe, "_offline_builder", return_value=forbidden_builder
        ):
            report = tts_probe.run_offline_probe(output_file, scenario="normal", timeout_seconds=1.0)
        self.assertEqual(built, [])
        self.assertFalse(report["success"])
        self.assertFalse(report["report_written"])
        self.assertEqual(report["failure"]["stage"], "output")
        self.assertEqual(report["failure"]["error_code"], "output_path_invalid")
        self.assertEqual(output_file.read_bytes(), b"history-file")
        self.assertFalse((outer / tts_probe.PROBE_LOCK_NAME).exists())
        self.assertEqual(sorted(p.name for p in outer.iterdir()), ["not-a-dir"])

    def test_existing_directory_at_probe_output_rejected(self):
        out = self._out_dir()
        (out / tts_probe.PROBE_WAV_NAME).mkdir()
        (out / tts_probe.PROBE_WAV_NAME / "inside").write_bytes(b"keep")
        built = []

        def forbidden_builder(recorder, deadline):
            built.append(True)
            raise AssertionError("builder used on directory conflict")

        with mock.patch.object(
            tts_probe, "_offline_builder", return_value=forbidden_builder
        ):
            report = tts_probe.run_offline_probe(out, scenario="normal", timeout_seconds=1.0)
        self.assertEqual(built, [])
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["error_code"], "output_conflict")
        self.assertEqual((out / tts_probe.PROBE_WAV_NAME / "inside").read_bytes(), b"keep")
        self.assertFalse((out / tts_probe.PROBE_LOCK_NAME).exists())
        self.assertEqual(sorted(p.name for p in out.iterdir()), [tts_probe.PROBE_WAV_NAME])

    def test_existing_lock_rejected_busy_without_touching_lock_and_no_network(self):
        out = self._out_dir()
        lock = out / tts_probe.PROBE_LOCK_NAME
        lock.write_bytes(b"other-run-lock")
        unrelated = out / "keep.txt"
        unrelated.write_bytes(b"keep")
        built = []

        def forbidden_builder(recorder, deadline):
            built.append(True)
            raise AssertionError("builder used while lock exists")

        with mock.patch.object(
            tts_probe, "_offline_builder", return_value=forbidden_builder
        ):
            report = tts_probe.run_offline_probe(out, scenario="normal", timeout_seconds=1.0)
        self.assertEqual(built, [])
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "output")
        self.assertEqual(report["failure"]["error_code"], "output_busy")
        self.assertFalse(report["report_written"])
        self.assertEqual(lock.read_bytes(), b"other-run-lock")
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertFalse((out / tts_probe.PROBE_REPORT_NAME).exists())
        self.assertEqual(sorted(p.name for p in out.iterdir()), [tts_probe.PROBE_LOCK_NAME, "keep.txt"])

    def test_concurrent_runs_same_directory_do_not_delete_or_overwrite_each_other(self):
        out = self._out_dir()
        unrelated = out / "keep.txt"
        unrelated.write_bytes(b"keep")
        first_results = []
        first_started = threading.Event()

        def run_first():
            first_started.set()
            first_results.append(
                tts_probe.run_offline_probe(
                    out,
                    scenario="timeout",
                    timeout_seconds=0.25,
                    poll_interval_seconds=0.001,
                )
            )

        thread = threading.Thread(target=run_first)
        thread.start()
        try:
            self.assertTrue(first_started.wait(1.0))
            lock = out / tts_probe.PROBE_LOCK_NAME
            deadline = time.monotonic() + 2.0
            while not lock.exists() and time.monotonic() < deadline:
                time.sleep(0.001)
            self.assertTrue(lock.exists(), "first run did not acquire output lock")
            # Second run starts while first holds the lock; must refuse before
            # transport/network and must not remove first run's lock or files.
            second = tts_probe.run_offline_probe(
                out, scenario="normal", timeout_seconds=1.0, poll_interval_seconds=0.001
            )
            self.assertFalse(second["success"])
            self.assertEqual(second["failure"]["stage"], "output")
            self.assertEqual(second["failure"]["error_code"], "output_busy")
            self.assertFalse(second["report_written"])
            self.assertTrue(lock.exists())
            self.assertEqual(lock.read_bytes(), b"")
        finally:
            thread.join(timeout=3.0)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(first_results), 1)
        first = first_results[0]
        self.assertFalse(first["success"])
        self.assertEqual(first["failure"]["error_code"], "wall_timeout")
        self.assertTrue(first["report_written"])
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self.assertFalse((out / tts_probe.PROBE_LOCK_NAME).exists())
        self.assertEqual(
            sorted(p.name for p in out.iterdir()),
            ["keep.txt", "tts_probe_report.json"],
        )
        report_on_disk = _load_report(out)
        self.assertFalse(report_on_disk["success"])
        self.assertEqual(report_on_disk["failure"]["error_code"], "wall_timeout")
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())

    def test_exception_after_wav_creation_cleans_only_own_files_and_lock(self):
        out = self._out_dir()
        unrelated = out / "keep.txt"
        unrelated.write_bytes(b"keep")
        secret_message = "SECRET_UNEXPECTED_CLEANUP_MESSAGE"
        stdout = io.StringIO()
        with mock.patch.object(
            tts_probe,
            "_build_timing_report",
            side_effect=RuntimeError(secret_message),
        ):
            with contextlib.redirect_stdout(stdout):
                code = tts_probe.main(
                    ["--offline", "--output-dir", str(out), "--timeout-seconds", "2"]
                )
        self.assertEqual(code, 2)
        self.assertNotIn(secret_message, stdout.getvalue())
        self.assertIn("probe_error=output_or_internal_failure", stdout.getvalue())
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self._assert_no_probe_artifacts_except(out, ["keep.txt"])

    def test_exception_during_report_write_cleans_own_wav_and_preserves_others(self):
        out = self._out_dir()
        unrelated = out / "keep.txt"
        unrelated.write_bytes(b"keep")
        secret_message = "SECRET_REPORT_WRITE_FAILURE"
        real_write_json = tts_probe._atomic_write_json

        def failing_write_json(final_path, payload):
            if final_path.name == tts_probe.PROBE_REPORT_NAME:
                raise OSError(secret_message)
            return real_write_json(final_path, payload)

        with mock.patch.object(tts_probe, "_atomic_write_json", side_effect=failing_write_json):
            report = tts_probe.run_offline_probe(
                out, scenario="normal", timeout_seconds=2.0, poll_interval_seconds=0.001
            )
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["error_code"], "output_write_failed")
        self.assertFalse(report["report_written"])
        self.assertFalse(report["audio"]["wav_written"])
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertFalse((out / tts_probe.PROBE_REPORT_NAME).exists())
        self.assertFalse((out / tts_probe.PROBE_LOCK_NAME).exists())
        self.assertEqual(unrelated.read_bytes(), b"keep")
        self._assert_no_probe_artifacts_except(out, ["keep.txt"])
        self.assertNotIn(secret_message, json.dumps(report, ensure_ascii=False))


class CliAndSecurityTests(ProbeTestCase):
    def test_default_cli_without_live_reads_no_env_and_never_opens_network(self):
        out = self._out_dir()
        stdout = io.StringIO()
        with mock.patch.object(tts_probe.os, "environ", _GuardEnviron()), mock.patch.object(
            tts_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("network connect called in offline mode"),
        ) as connect:
            with contextlib.redirect_stdout(stdout):
                code = tts_probe.main(
                    ["--output-dir", str(out), "--timeout-seconds", "2"]
                )
        self.assertEqual(code, 0)
        self.assertEqual(connect.call_count, 0)
        text = stdout.getvalue()
        _assert_no_sensitive_leak(self, text)
        self.assertIn("mode=offline scenario=normal success=true", text)
        self.assertIn("wav=tts_probe.wav", text)
        report = _load_report(out)
        self.assertTrue(report["success"])
        self.assertEqual(report["mode"], "offline")
        _assert_no_sensitive_leak(self, json.dumps(report, ensure_ascii=False))

    def test_cli_rejects_live_with_offline_scenario_and_requires_output_dir(self):
        out = self._out_dir()
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                tts_probe.main(["--live", "--scenario", "error", "--output-dir", str(out)])
        self.assertEqual(ctx.exception.code, 2)
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                tts_probe.main(["--offline"])
        self.assertEqual(ctx.exception.code, 2)

    def test_live_missing_env_credential_fails_without_network_or_secret(self):
        out = self._out_dir()
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(
            tts_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("connect must not run without credential"),
        ) as connect:
            with contextlib.redirect_stdout(stdout):
                code = tts_probe.main(["--live", "--output-dir", str(out)])
        self.assertEqual(code, 1)
        self.assertEqual(connect.call_count, 0)
        report = _load_report(out)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "credential")
        self.assertEqual(report["failure"]["error_code"], "credential_missing")
        self.assertEqual(report["config"]["credential_source"], "env:DASHSCOPE_API_KEY")
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        _assert_no_sensitive_leak(self, stdout.getvalue())
        _assert_no_sensitive_leak(self, json.dumps(report, ensure_ascii=False))

    def test_live_env_credential_injected_once_never_leaks_and_connect_failure_cleans_up(self):
        out = self._out_dir()
        secret = "sk-live-credential-sentinel-0123456789"
        stdout = io.StringIO()
        with mock.patch.dict(os.environ, {"DASHSCOPE_API_KEY": secret}, clear=True), mock.patch.object(
            tts_probe.StdlibWebSocket,
            "connect",
            side_effect=RuntimeError("synthetic connect rejected"),
        ) as connect:
            with contextlib.redirect_stdout(stdout):
                code = tts_probe.main(
                    ["--live", "--output-dir", str(out), "--timeout-seconds", "3"]
                )
        self.assertEqual(code, 1)
        # Exactly one connection attempt, fixed endpoint, bounded timeout, no retry.
        self.assertEqual(connect.call_count, 1)
        args, kwargs = connect.call_args
        self.assertEqual(args[0], tts_probe.FIXED_ENDPOINT)
        self.assertEqual(args[1]["Authorization"], f"Bearer {secret}")
        self.assertIn("timeout", kwargs)
        self.assertGreater(kwargs["timeout"], 0.0)
        self.assertLessEqual(kwargs["timeout"], 10.0)
        report = _load_report(out)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["error_code"], "engine_failed")
        self.assertEqual(report["failure"]["engine_error_code"], "transport_start_failed")
        self.assertEqual(report["failure"]["stage"], "connect")
        self.assertEqual(report["flow"]["automatic_retries"], 0)
        self.assertEqual(report["config"]["automatic_retries"], 0)
        self.assertFalse(report["protocol"]["handshake"]["websocket_connected"])
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["tts_probe_report.json"])
        self.assertTrue(report["cleanup"]["engine_closed"])
        self.assertTrue(report["cleanup"]["transport_close_called"])
        # Secret, texts, and sentinels absent from report and CLI output.
        _assert_no_sensitive_leak(self, json.dumps(report, ensure_ascii=False))
        _assert_no_sensitive_leak(self, stdout.getvalue())
        self.assertNotIn(secret, json.dumps(report, ensure_ascii=False))
        self.assertNotIn(secret, stdout.getvalue())

    def test_live_credential_with_newline_fails_before_factory_or_network(self):
        out = self._out_dir()
        secret = "sk-bad-newline-sentinel\n"
        with mock.patch.dict(os.environ, {"DASHSCOPE_API_KEY": secret}, clear=True), mock.patch.object(
            tts_probe.StdlibWebSocket,
            "connect",
            side_effect=AssertionError("connect must not run for invalid credential"),
        ) as connect:
            with contextlib.redirect_stdout(io.StringIO()):
                code = tts_probe.main(["--live", "--output-dir", str(out)])
        self.assertEqual(code, 1)
        self.assertEqual(connect.call_count, 0)
        report = _load_report(out)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "connect")
        self.assertEqual(report["failure"]["engine_error_code"], "transport_start_failed")
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertNotIn("sk-bad-newline-sentinel", json.dumps(report, ensure_ascii=False))

    def test_config_mismatch_is_rejected_before_network(self):
        out = self._out_dir()

        class WrongConfig(DashScopeRealtimeTransport):
            @property
            def model(self):
                return "wrong-model-fallback"

        built = []

        def builder(recorder, deadline):
            built.append(True)
            return WrongConfig(enabled=True)

        report = tts_probe.run_probe(
            out,
            transport_builder=builder,
            credential="synthetic-test-credential",
            mode="live",
            offline_scenario=None,
            credential_source="test",
            timeout_seconds=1.0,
        )
        self.assertEqual(len(built), 1)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["stage"], "config")
        self.assertEqual(report["failure"]["error_code"], "config_mismatch")
        self.assertFalse(report["protocol"]["handshake"]["websocket_connected"])
        self.assertTrue(report["cleanup"]["transport_close_called"])
        self.assertFalse(report["cleanup"]["engine_closed"])
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["tts_probe_report.json"])
        self.assertIn("config_mismatch", json.dumps(report, ensure_ascii=False))

    def test_fixed_two_texts_single_websocket_session_and_no_extra_requests(self):
        out = self._out_dir()
        self.assertEqual(
            tts_probe.PROBE_SEGMENT_TEXTS,
            ("你好，今天阳光很好。", "我们出发吧。"),
        )
        websockets = []
        factories = []
        base_ws = tts_probe._OfflineWebSocket
        base_factory = tts_probe._OfflineFactory

        class SpyWebSocket(base_ws):
            def __init__(self, scenario):
                super().__init__(scenario)
                websockets.append(self)

        class SpyFactory(base_factory):
            def __init__(self, scenario):
                super().__init__(scenario)
                factories.append(self)

        with mock.patch.object(tts_probe, "_OfflineWebSocket", SpyWebSocket), mock.patch.object(
            tts_probe, "_OfflineFactory", SpyFactory
        ):
            report = tts_probe.run_offline_probe(
                out, scenario="normal", timeout_seconds=2.0, poll_interval_seconds=0.001
            )
        self.assertTrue(report["success"])
        self.assertEqual(len(factories), 1)
        self.assertEqual(factories[0].calls, 1)
        self.assertEqual(len(websockets), 1)
        self.assertEqual(websockets[0].append_texts, list(tts_probe.PROBE_SEGMENT_TEXTS))
        self.assertEqual(
            websockets[0].sent_types,
            [
                "session.update",
                "input_text_buffer.append",
                "input_text_buffer.commit",
                "input_text_buffer.append",
                "input_text_buffer.commit",
                "session.finish",
            ],
        )
        self.assertEqual(report["protocol"]["server_event_counts"]["session.created"], 1)
        self.assertEqual(report["protocol"]["server_event_counts"]["session.updated"], 1)
        self.assertEqual(report["protocol"]["server_event_counts"]["response.done"], 2)
        self.assertEqual(report["flow"]["automatic_retries"], 0)

    def test_unexpected_exception_aborts_cleans_up_and_never_leaks_exception_text(self):
        out = self._out_dir()
        secret_message = "SECRET_UNEXPECTED_EXCEPTION_TEXT_DO_NOT_LEAK"
        base_engine = tts_probe.PlaybackEngine

        class ExplodingEngine(base_engine):
            def advance(self, ms):
                if ms == 0:
                    return super().advance(ms)
                raise RuntimeError(secret_message)

        with mock.patch.object(tts_probe, "PlaybackEngine", ExplodingEngine):
            report = tts_probe.run_offline_probe(
                out, scenario="normal", timeout_seconds=1.0, poll_interval_seconds=0.001
            )
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["error_code"], "probe_exception")
        self.assertEqual(report["failure"]["exception_type"], "RuntimeError")
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["tts_probe_report.json"])
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())
        self.assertTrue(report["cleanup"]["engine_closed"])
        self.assertTrue(report["cleanup"]["transport_close_called"])
        self.assertTrue(report["cleanup"]["websocket_closed"])
        report_text = (out / tts_probe.PROBE_REPORT_NAME).read_text(encoding="utf-8")
        self.assertNotIn(secret_message, report_text)
        _assert_no_sensitive_leak(self, report_text)

    def test_timeout_failure_resets_current_mouth_and_cleans_up(self):
        out, report = self._run("timeout", timeout_seconds=0.05)
        self.assertFalse(report["success"])
        self.assertEqual(report["failure"]["error_code"], "wall_timeout")
        self.assertTrue(report["lipsync"]["current_mouth_zero"])
        self.assertEqual(report["receipts"]["engine_diagnostics"]["current_mouth"], 0.0)
        self.assertTrue(report["cleanup"]["engine_closed"])
        self.assertTrue(report["cleanup"]["websocket_closed"])
        self.assertFalse((out / tts_probe.PROBE_WAV_NAME).exists())

    def test_unknown_cli_credential_argument_is_rejected_without_echoing_value(self):
        out = self._out_dir()
        secret = "sk-cli-argument-secret-sentinel"
        stderr = io.StringIO()
        stdout = io.StringIO()
        with contextlib.redirect_stderr(stderr), contextlib.redirect_stdout(stdout):
            with self.assertRaises(SystemExit) as ctx:
                tts_probe.main(
                    [
                        "--live",
                        "--api-key",
                        secret,
                        "--output-dir",
                        str(out),
                    ]
                )
        self.assertEqual(ctx.exception.code, 2)
        combined = stderr.getvalue() + stdout.getvalue()
        self.assertNotIn(secret, combined)
        self.assertIn("probe_cli_error=invalid_arguments", combined)
        self.assertEqual(list(out.iterdir()), [])

    def test_invalid_scenario_value_is_not_echoed_in_cli_error(self):
        out = self._out_dir()
        secret = "SECRET_SCENARIO_VALUE_SENTINEL"
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as ctx:
                tts_probe.main(
                    ["--offline", "--scenario", secret, "--output-dir", str(out)]
                )
        self.assertEqual(ctx.exception.code, 2)
        self.assertNotIn(secret, stderr.getvalue())
        self.assertIn("probe_cli_error=invalid_arguments", stderr.getvalue())

    def test_metrics_thresholds_and_quality_warning_cases(self):
        silent = tts_probe._pcm_metrics(bytes(2400 * 2))
        self.assertEqual(silent["frames"], 2400)
        self.assertEqual(silent["rms_normalized"], 0.0)
        self.assertEqual(silent["peak_lsb"], 0)
        self.assertEqual(silent["silence_ratio"], 1.0)
        self.assertFalse(silent["has_sound"])
        empty = tts_probe._pcm_metrics(b"")
        self.assertEqual(empty["frames"], 0)
        self.assertFalse(empty["has_sound"])
        clipped = b"\xff\x7f" * 2400
        clip_metrics = tts_probe._pcm_metrics(clipped)
        self.assertTrue(clip_metrics["has_sound"])
        self.assertEqual(clip_metrics["clipping_ratio"], 1.0)
        self.assertGreater(clip_metrics["peak_lsb"], 32760)

    def test_observer_protocol_facts_never_contain_raw_ids_text_or_error_message(self):
        out = self._out_dir()
        report = tts_probe.run_offline_probe(
            out, scenario="error", timeout_seconds=2.0, poll_interval_seconds=0.001
        )
        protocol_text = json.dumps(report["protocol"], ensure_ascii=False)
        _assert_no_sensitive_leak(self, protocol_text)
        # Field facts keys are whitelisted and values are presence booleans/safe enums.
        self.assertIn("error", report["protocol"]["server_event_facts_first_seen"])
        for event_name, facts in report["protocol"]["server_event_facts_first_seen"].items():
            for key, value in facts["fields"].items():
                self.assertIsInstance(value, bool, (event_name, key))
            for key, value in facts["enums"].items():
                self.assertTrue(
                    isinstance(value, bool)
                    or (isinstance(value, str) and len(value) <= 32),
                    (event_name, key, value),
                )


if __name__ == "__main__":
    unittest.main()
