import base64
import contextlib
import hashlib
import io
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import wave

import demo_v06_native_audio
import native_audio
from native_audio import (
    MacOSNativeAudioOutput,
    NativeAudioError,
    NativeAudioLimitError,
    NativeAudioUnavailableError,
)
import native_scene
from native_scene import (
    NativeSceneError,
    WavInputError,
    default_synthetic_output_pcm,
    load_pcm16_wav_24k_readonly,
    run_bidirectional_silent_scene,
    run_native_pause_resume_verification,
    run_native_pcm_verification,
    run_wav_native_file_verification,
)
from simulated_transport import SimulatedTransport
from synthetic import tone_pcm
from voice_engine import DeterministicSilentSink, PcmFormat, PlaybackEngine, SegmentSpec

_HERE = Path(__file__).resolve().parent
_BUILD_DIR = _HERE / ".build_v06"
_HELPER_PATH = native_audio.DEFAULT_HELPER_PATH

NATIVE_READY = bool(
    sys.platform == "darwin"
    and _HELPER_PATH.is_file()
    and os.access(_HELPER_PATH, os.X_OK)
)
native_required = unittest.skipUnless(
    NATIVE_READY,
    "V06 native helper not built; run python3 spikes/voice/build_native_audio.py",
)

FMT24 = PcmFormat(sample_rate=24000)


def _tone_frames(frames, *, freq=440.0, amp=0.35):
    return struct.pack(
        "<%dh" % frames,
        *[
            int(round(amp * math.sin(2.0 * math.pi * freq * i / 24000.0) * 32767))
            for i in range(frames)
        ],
    )


def _wav_bytes(pcm, *, rate=24000, channels=1, width=2, declared_frames=None, truncate=0):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav_file:
        wav_file.setnchannels(channels)
        wav_file.setsampwidth(width)
        wav_file.setframerate(rate)
        if channels == 1 and width == 2:
            wav_file.writeframes(pcm)
        else:
            # write bytes directly only for valid wave-compatible widths/channels
            wav_file.writeframes(pcm)
    data = buffer.getvalue()
    if truncate:
        data = data[:-truncate]
    if declared_frames is not None:
        # Patch RIFF/data sizes and header frame count conservatively not needed
        # for normal tests; use wave only.
        pass
    return data


def _write_executable_script(directory: Path, name: str, content: str) -> Path:
    path = directory / name
    path.write_text(content, encoding="utf-8")
    path.chmod(0o755)
    return path


def _fake_helper_source(mode: str, *, secret: str = "FAKE_SECRET_RAW_DETAIL") -> str:
    return f'''#!/usr/bin/env python3
import base64, json, struct, sys, time
MODE = {mode!r}
SECRET = {secret!r}

def respond(obj):
    sys.stdout.write(json.dumps(obj) + "\\n")
    sys.stdout.flush()

def stats(pcm, frames):
    vals = struct.unpack("<%dh" % frames, pcm)
    rms = math.sqrt(sum(v * v for v in vals) / max(1, frames)) / 32768.0
    peak = max((abs(v) for v in vals), default=0) / 32768.0
    non_silent = sum(1 for v in vals if v != 0)
    return round(rms, 6), round(peak, 6), non_silent

import math
native_sample_time = 0
for line in sys.stdin:
    if not line.strip():
        continue
    req = json.loads(line)
    op = req.get("op")
    if op == "init":
        if MODE == "init_error":
            sys.stderr.write(SECRET + "\\n")
            respond({{"ok": False, "error": "init_boom"}})
            sys.exit(1)
        respond({{
            "ok": True,
            "engine": "AVAudioEngine",
            "manualRenderingMode": "offline",
            "sampleRate": req["sampleRate"],
            "channels": 1,
            "format": "pcmFormatFloat32",
            "maxFrames": req["maxFrames"],
        }})
        if MODE == "stall_after_init":
            time.sleep(3600)
    elif op == "render":
        frames = req["frames"]
        pcm = base64.b64decode(req["pcm"])
        rid = req.get("requestId")
        if MODE == "sleep":
            time.sleep(3)
        if MODE == "exit":
            sys.stderr.write(SECRET + "\\n")
            sys.exit(7)
        if MODE == "malformed":
            sys.stdout.write("NOT_JSON " + SECRET + "\\n")
            sys.stdout.flush()
            continue
        if MODE == "error":
            sys.stderr.write(SECRET + "\\n")
            respond({{"ok": False, "error": "render_boom", "requestId": rid}})
            continue
        if MODE == "sample_time_error":
            respond({{"ok": False, "error": "native_sample_time_mismatch", "requestId": rid}})
            continue
        if MODE == "wrong_request_id":
            rid = (rid or 0) + 1
        before = native_sample_time
        after = before + frames
        if MODE == "bad_sample_time":
            before = native_sample_time + 1
            after = before + frames
        else:
            native_sample_time = after
        if MODE == "wrong_frames":
            respond({{
                "ok": True, "engine": "AVAudioEngine", "manualRenderingMode": "offline",
                "status": 0, "requestedFrames": frames, "renderedFrames": frames - 1,
                "pcm": base64.b64encode(pcm[:-2]).decode(),
                "rms": 0.0, "peak": 0.0, "nonSilentFrames": 0, "requestId": rid,
                "sampleTimeBefore": before, "sampleTimeAfter": after,
            }})
            continue
        out = bytes(frames * 2) if MODE == "silence" else pcm
        rms, peak, non_silent = stats(out, frames)
        respond({{
            "ok": True, "engine": "AVAudioEngine", "manualRenderingMode": "offline",
            "status": 0, "requestedFrames": frames, "renderedFrames": frames,
            "pcm": base64.b64encode(out).decode(), "rms": rms, "peak": peak,
            "nonSilentFrames": non_silent, "requestId": rid,
            "sampleTimeBefore": before, "sampleTimeAfter": after,
        }})
    elif op == "shutdown":
        respond({{"ok": True, "shutdown": True}})
        break
'''


class _TempDirMixin:
    def _temp_dir(self) -> Path:
        _BUILD_DIR.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.TemporaryDirectory(prefix="v06_test_", dir=str(_BUILD_DIR))
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)


class NativeUnavailableAndBridgeFailureTests(_TempDirMixin, unittest.TestCase):
    def test_missing_helper_and_non_darwin_are_explicit_no_fallback(self):
        tmp = self._temp_dir()
        missing = tmp / "missing_helper"
        with self.assertRaises(NativeAudioUnavailableError) as ctx:
            MacOSNativeAudioOutput(FMT24, helper_path=missing)
        self.assertEqual(ctx.exception.code, "native_unavailable")
        self.assertIn("no fallback", str(ctx.exception))
        self.assertNotIn(str(missing), str(ctx.exception))

        with mock.patch.object(native_audio.sys, "platform", "linux"):
            with self.assertRaises(NativeAudioUnavailableError) as ctx2:
                MacOSNativeAudioOutput(FMT24, helper_path=_HELPER_PATH)
        self.assertEqual(ctx2.exception.code, "native_unavailable")

        # Constructor validation fails before any helper spawn.
        with self.assertRaises(ValueError):
            MacOSNativeAudioOutput(FMT24, helper_path=missing, max_buffered_bytes=0)
        with self.assertRaises(ValueError):
            MacOSNativeAudioOutput(FMT24, helper_path=missing, max_render_frames=70000)
        with self.assertRaises(ValueError):
            MacOSNativeAudioOutput(FMT24, helper_path=missing, max_advance_ms=0)
        with self.assertRaises(ValueError):
            MacOSNativeAudioOutput(FMT24, helper_path=missing, waveform_tolerance_lsb=-1)
        with self.assertRaises(ValueError):
            MacOSNativeAudioOutput(FMT24, helper_path=missing, helper_timeout_seconds=0)
        with self.assertRaises(TypeError):
            MacOSNativeAudioOutput("not-format", helper_path=missing)

    def test_init_error_hidden_and_runtime_error_modes_fail_cleanly(self):
        tmp = self._temp_dir()
        modes = [
            ("init_error", "native_init_failed"),
            ("error", "native_render_failed"),
            ("exit", "native_helper_exited"),
            ("malformed", "native_protocol_error"),
            ("wrong_frames", "native_frame_mismatch"),
            ("silence", "native_waveform_mismatch"),
            ("wrong_request_id", "native_protocol_error"),
            ("sample_time_error", "native_sample_time_mismatch"),
            ("bad_sample_time", "native_sample_time_mismatch"),
            ("sleep", "native_helper_timeout"),
        ]
        for mode, expected_code in modes:
            with self.subTest(mode=mode):
                helper = _write_executable_script(
                    tmp, f"helper_{mode}.py", _fake_helper_source(mode)
                )
                secret = "FAKE_SECRET_RAW_DETAIL"
                if mode == "init_error":
                    with self.assertRaises(NativeAudioError) as ctx:
                        MacOSNativeAudioOutput(
                            FMT24,
                            helper_path=helper,
                            helper_timeout_seconds=0.25,
                        )
                    self.assertEqual(ctx.exception.code, expected_code)
                    self.assertNotIn(secret, str(ctx.exception))
                    self.assertNotIn(secret, repr(ctx.exception))
                    continue
                sink = MacOSNativeAudioOutput(
                    FMT24,
                    helper_path=helper,
                    helper_timeout_seconds=0.25,
                )
                sink.enqueue(1, 0, _tone_frames(240))
                started = time.monotonic()
                with self.assertRaises(NativeAudioError) as ctx:
                    sink.advance(10)
                elapsed = time.monotonic() - started
                if mode == "sleep":
                    self.assertLess(elapsed, 1.5)
                self.assertEqual(ctx.exception.code, expected_code)
                self.assertNotIn(secret, str(ctx.exception))
                self.assertNotIn(secret, repr(ctx.exception))
                self.assertEqual(sink.failed_code, expected_code)
                self.assertEqual(sink.source_frames_consumed_total, 0)
                self.assertEqual(sink.source_frames_by_playback_id, {})
                self.assertEqual(sink.rendered_frames_total, 0)
                # Queue remains until PlaybackEngine/close flush; flush is allowed
                # after failure and clears only the queue.
                self.assertEqual(sink.flush(), 480)
                self.assertEqual(sink.pending_bytes(), 0)
                with self.assertRaises(NativeAudioError) as ctx2:
                    sink.advance(10)
                self.assertEqual(ctx2.exception.code, expected_code)
                with self.assertRaises(NativeAudioError):
                    sink.enqueue(1, 0, b"\x00\x00")
                sink.close()
                sink.close()  # idempotent
                cleanup = sink.cleanup_metrics()
                self.assertTrue(cleanup["closed"])
                self.assertTrue(cleanup["helper_started"])
                self.assertTrue(cleanup["helper_exited"])
                self.assertTrue(cleanup["pipes_closed"])
                self.assertTrue(cleanup["queue_empty"])
                self.assertEqual(cleanup["cleanup_errors"], 0)
                metrics = sink.native_metrics()
                self.assertTrue(metrics["failed"])
                self.assertEqual(metrics["failed_code"], expected_code)
                if expected_code == "native_sample_time_mismatch":
                    self.assertFalse(metrics["native_sample_time_continuous"])
                    self.assertEqual(metrics["native_sample_time_mismatch_count"], 1)

    def test_stalled_helper_large_payload_times_out_with_bounded_cleanup(self):
        tmp = self._temp_dir()
        helper = _write_executable_script(
            tmp, "helper_stall_after_init.py", _fake_helper_source("stall_after_init")
        )
        sink = MacOSNativeAudioOutput(
            FMT24,
            helper_path=helper,
            max_render_frames=65536,
            helper_timeout_seconds=0.3,
        )
        source_pcm = _tone_frames(2400)  # 4800 bytes; 72000-frame advance > pipe payload
        sink.enqueue(1, 0, source_pcm)
        outcome = {}

        def worker():
            started = time.monotonic()
            try:
                outcome["blocks"] = sink.advance(3000)
            except BaseException as exc:  # captured for assertion
                outcome["error"] = exc
            outcome["elapsed"] = time.monotonic() - started

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()
        thread.join(timeout=2.5)
        if thread.is_alive():
            # Test-level hard fallback: abort pipes/child so a regression cannot
            # leave this test or its helper process hanging.
            sink._bridge.abort()
            thread.join(timeout=1.0)
            self.fail("native advance did not honor unified write/read timeout")
        self.assertFalse(thread.is_alive())
        self.assertIn("error", outcome)
        self.assertIsInstance(outcome["error"], NativeAudioError)
        self.assertEqual(outcome["error"].code, "native_helper_timeout")
        self.assertLess(outcome["elapsed"], 1.5)
        self.assertGreaterEqual(outcome["elapsed"], 0.2)
        self.assertEqual(sink.failed_code, "native_helper_timeout")
        # No source frames were consumed or counted despite the large payload.
        self.assertEqual(sink.source_frames_consumed_total, 0)
        self.assertEqual(sink.source_frames_by_playback_id, {})
        self.assertEqual(sink.rendered_frames_total, 0)
        self.assertEqual(sink.pending_bytes(), 4800)
        self.assertEqual(sink.native_metrics()["native_render_calls"], 0)
        cleanup = sink.cleanup_metrics()
        self.assertTrue(cleanup["helper_started"])
        self.assertTrue(cleanup["helper_exited"])
        self.assertTrue(cleanup["pipes_closed"])
        self.assertTrue(cleanup["aborted"])
        self.assertEqual(cleanup["cleanup_errors"], 0)
        self.assertIsNotNone(cleanup["helper_exit_code"])
        self.assertFalse(sink._bridge.alive)
        self.assertEqual(sink.flush(), 4800)
        sink.close()
        self.assertEqual(sink.pending_bytes(), 0)

        # Closing a helper that stops reading (without a prior render failure)
        # is also bounded by one request deadline and reaps the child/pipes.
        sink2 = MacOSNativeAudioOutput(
            FMT24,
            helper_path=helper,
            helper_timeout_seconds=0.25,
        )
        started_close = time.monotonic()
        sink2.close()
        elapsed_close = time.monotonic() - started_close
        self.assertLess(elapsed_close, 1.8)
        cleanup2 = sink2.cleanup_metrics()
        self.assertTrue(cleanup2["closed"])
        self.assertTrue(cleanup2["helper_exited"])
        self.assertTrue(cleanup2["pipes_closed"])
        self.assertFalse(sink2._bridge.alive)
        self.assertIsNotNone(cleanup2["helper_exit_code"])
        self.assertFalse(cleanup2["shutdown_acknowledged"])

    def test_native_error_becomes_engine_failed_receipt_without_fallback(self):
        tmp = self._temp_dir()
        helper = _write_executable_script(tmp, "helper_engine_error.py", _fake_helper_source("error"))
        sink = MacOSNativeAudioOutput(FMT24, helper_path=helper)
        transport = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, fmt: _tone_frames(480),
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink,
            block_ms=10,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        try:
            handle = engine.start_turn(
                "native-error-turn", [SegmentSpec(0, "ERR", "err-seg")]
            )
            transport.deliver_all()
            engine.advance(10)
            receipt = engine.turn_receipts[-1]
            self.assertEqual(receipt.state, "failed")
            self.assertEqual(receipt.error_code, "audio_output_error")
            self.assertEqual(receipt.playback_id, handle.playback_id)
            self.assertEqual(engine.current_mouth, 0.0)
            self.assertEqual(sink.pending_bytes(), 0)
            self.assertTrue(sink.native_metrics()["failed"])
        finally:
            engine.close()
        cleanup = sink.cleanup_metrics()
        self.assertTrue(cleanup["helper_exited"])
        self.assertTrue(cleanup["pipes_closed"])
        self.assertTrue(cleanup["queue_empty"])
        self.assertEqual(cleanup["cleanup_errors"], 0)


@native_required
class NativeAudioDirectTests(_TempDirMixin, unittest.TestCase):
    def test_native_engine_info_waveform_and_cleanup(self):
        sink = MacOSNativeAudioOutput(FMT24)
        info = sink.native_info
        self.assertEqual(info["engine"], "AVAudioEngine")
        self.assertEqual(info["manual_rendering_mode"], "offline")
        self.assertEqual(info["protocol"], "v06-jsonl-1")
        self.assertIn("no", str(info["device_io"]).lower())
        pcm = _tone_frames(240, freq=440.0, amp=0.35)
        sink.enqueue(7, 0, pcm)
        blocks = sink.advance(10)
        self.assertEqual(len(blocks), 1)
        block = blocks[0]
        self.assertEqual((block.playback_id, block.seq), (7, 0))
        self.assertEqual(block.frames, 240)
        self.assertEqual(len(block.pcm), 480)
        self.assertEqual(block.clock_start_ms, 0)
        self.assertEqual(block.clock_end_ms, 10)
        self.assertLessEqual(
            max(abs(a - b) for a, b in zip(struct.unpack("<240h", pcm), struct.unpack("<240h", block.pcm))),
            sink.native_metrics()["waveform_tolerance_lsb"],
        )
        self.assertNotEqual(block.pcm, bytes(480))
        metrics = sink.native_metrics()
        self.assertEqual(metrics["rendered_frames_total"], 240)
        self.assertEqual(metrics["source_frames_consumed_total"], 240)
        self.assertEqual(metrics["source_frames_by_playback_id"], {7: 240})
        self.assertEqual(metrics["underrun_silence_frames_total"], 0)
        self.assertEqual(metrics["render_clock_ms"], 10)
        self.assertGreater(metrics["native_non_silent_frames_total"], 200)
        self.assertGreater(metrics["native_peak"], 0.3)
        self.assertGreater(metrics["native_rms"], 0.2)
        self.assertLessEqual(metrics["native_max_abs_waveform_error_lsb"], 2)
        self.assertEqual(metrics["native_sample_time_before_last"], 0)
        self.assertEqual(metrics["native_sample_time_after_last"], 240)
        self.assertEqual(metrics["native_sample_time_tick_start"], 0)
        self.assertEqual(metrics["native_sample_time_tick_end"], 240)
        self.assertTrue(metrics["native_sample_time_continuous"])
        self.assertEqual(metrics["native_sample_time_mismatch_count"], 0)
        self.assertFalse(metrics["hardware_clock_connected"])
        self.assertIn("manualRenderingSampleTime", str(metrics["clock_source"]))
        # An idle advance renders native silence and advances both native
        # sampleTime and the cumulative render clock without source credit.
        self.assertEqual(sink.advance(10), [])
        metrics2 = sink.native_metrics()
        self.assertEqual(metrics2["rendered_frames_total"], 480)
        self.assertEqual(metrics2["source_frames_consumed_total"], 240)
        self.assertEqual(metrics2["underrun_silence_frames_total"], 240)
        self.assertEqual(metrics2["native_sample_time_before_last"], 240)
        self.assertEqual(metrics2["native_sample_time_after_last"], 480)
        self.assertEqual(metrics2["native_sample_time_tick_start"], 240)
        self.assertEqual(metrics2["native_sample_time_tick_end"], 480)
        self.assertTrue(metrics2["native_sample_time_continuous"])
        self.assertTrue(sink.cleanup_metrics()["helper_exited"] is False)
        sink.close()
        cleanup = sink.cleanup_metrics()
        self.assertTrue(cleanup["closed"])
        self.assertTrue(cleanup["helper_started"])
        self.assertTrue(cleanup["helper_exited"])
        self.assertEqual(cleanup["helper_exit_code"], 0)
        self.assertTrue(cleanup["shutdown_acknowledged"])
        self.assertTrue(cleanup["pipes_closed"])
        self.assertTrue(cleanup["queue_empty"])
        self.assertEqual(cleanup["cleanup_errors"], 0)
        self.assertFalse(sink._bridge.alive)
        sink.close()
        self.assertEqual(sink.cleanup_metrics(), cleanup)

    def test_fragmented_chunks_non_tick_tail_and_silence_fill(self):
        pcm = _tone_frames(250, freq=330.0, amp=0.4)
        sink = MacOSNativeAudioOutput(FMT24)
        # Arbitrary odd byte fragments, including 1-byte pieces.
        positions = [0]
        step = 1
        pattern = [1, 2, 3, 5, 7, 11, 13]
        index = 0
        while positions[-1] < len(pcm):
            size = pattern[index % len(pattern)]
            positions.append(min(len(pcm), positions[-1] + size))
            index += 1
        for start, end in zip(positions, positions[1:]):
            sink.enqueue(1, 0, pcm[start:end])
        self.assertEqual(sink.pending_bytes(), 500)
        first = sink.advance(10)
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0].frames, 240)
        self.assertEqual(len(first[0].pcm), 480)
        self.assertEqual(first[0].pcm, pcm[:480])
        self.assertEqual((first[0].clock_start_ms, first[0].clock_end_ms), (0, 10))
        self.assertEqual(sink.pending_bytes(), 20)
        self.assertEqual(sink.now_ms, 10)
        m1 = sink.native_metrics()
        self.assertEqual((m1["native_sample_time_before_last"], m1["native_sample_time_after_last"]), (0, 240))
        self.assertEqual((m1["native_sample_time_tick_start"], m1["native_sample_time_tick_end"]), (0, 240))
        self.assertTrue(m1["native_sample_time_continuous"])
        second = sink.advance(10)
        self.assertEqual(len(second), 1)
        self.assertEqual(second[0].frames, 10)
        self.assertEqual(len(second[0].pcm), 20)
        self.assertEqual(second[0].pcm, pcm[480:])
        self.assertEqual((second[0].clock_start_ms, second[0].clock_end_ms), (10, 20))
        self.assertEqual(sink.pending_bytes(), 0)
        self.assertEqual(sink.now_ms, 20)
        self.assertEqual(sink.source_frames_consumed_total, 250)
        self.assertEqual(sink.source_frames_by_playback_id, {1: 250})
        self.assertEqual(sink.underrun_silence_frames_total, 230)
        m2 = sink.native_metrics()
        self.assertEqual((m2["native_sample_time_before_last"], m2["native_sample_time_after_last"]), (240, 480))
        self.assertEqual((m2["native_sample_time_tick_start"], m2["native_sample_time_tick_end"]), (240, 480))
        third = sink.advance(10)
        self.assertEqual(third, [])
        self.assertEqual(sink.now_ms, 30)
        self.assertEqual(sink.underrun_silence_frames_total, 470)
        self.assertEqual(sink.rendered_frames_total, 720)
        metrics = sink.native_metrics()
        self.assertEqual(metrics["rendered_frames_total"], 720)
        self.assertEqual(metrics["source_frames_consumed_total"], 250)
        self.assertEqual(metrics["underrun_silence_frames_total"], 470)
        self.assertEqual(
            metrics["rendered_frames_total"],
            metrics["source_frames_consumed_total"]
            + metrics["underrun_silence_frames_total"]
            + metrics["paused_silence_frames_total"],
        )
        self.assertEqual(metrics["render_clock_ms"], 30)
        self.assertLess(metrics["source_clock_ms"], metrics["render_clock_ms"])
        self.assertEqual(metrics["native_max_abs_waveform_error_lsb"], 0)
        self.assertEqual(metrics["native_sample_time_before_last"], 480)
        self.assertEqual(metrics["native_sample_time_after_last"], 720)
        self.assertEqual(metrics["native_sample_time_tick_start"], 480)
        self.assertEqual(metrics["native_sample_time_tick_end"], 720)
        self.assertTrue(metrics["native_sample_time_continuous"])
        self.assertGreater(metrics["native_non_silent_frames_total"], 200)
        sink.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink.cleanup_metrics()))

    def test_large_advance_splits_atomically_into_bounded_native_renders(self):
        pcm = _tone_frames(480, freq=700.0, amp=0.3)
        sink = MacOSNativeAudioOutput(FMT24, max_render_frames=240)
        sink.enqueue(1, 0, pcm)
        blocks = sink.advance(20)  # 480 frames, split into two native calls
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].frames, 480)
        self.assertEqual(blocks[0].pcm, pcm)
        self.assertEqual((blocks[0].clock_start_ms, blocks[0].clock_end_ms), (0, 20))
        self.assertEqual(sink.now_ms, 20)
        self.assertEqual(sink.source_frames_consumed_total, 480)
        self.assertEqual(sink.underrun_silence_frames_total, 0)
        self.assertEqual(sink.pending_bytes(), 0)
        metrics = sink.native_metrics()
        self.assertEqual(metrics["native_render_calls"], 2)
        self.assertEqual(metrics["rendered_frames_total"], 480)
        self.assertEqual(metrics["native_max_abs_waveform_error_lsb"], 0)
        self.assertEqual(metrics["max_render_frames"], 240)
        self.assertEqual(metrics["native_sample_time_before_last"], 240)
        self.assertEqual(metrics["native_sample_time_after_last"], 480)
        self.assertEqual(metrics["native_sample_time_tick_start"], 0)
        self.assertEqual(metrics["native_sample_time_tick_end"], 480)
        self.assertTrue(metrics["native_sample_time_continuous"])
        sink.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink.cleanup_metrics()))

    def test_large_advance_limit_no_huge_alloc_and_normal_large_advance(self):
        # Explicit single-advance limit rejects huge ms before coalescing/alloc.
        sink = MacOSNativeAudioOutput(FMT24, max_advance_ms=100)
        pcm = _tone_frames(2400)
        sink.enqueue(2, 0, pcm)
        started = time.monotonic()
        with self.assertRaises(NativeAudioLimitError) as ctx:
            sink.advance(101)
        self.assertEqual(ctx.exception.code, "native_limit_exceeded")
        self.assertLess(time.monotonic() - started, 0.2)
        with self.assertRaises(NativeAudioLimitError):
            sink.advance(10**9)
        metrics = sink.native_metrics()
        self.assertEqual(metrics["rendered_frames_total"], 0)
        self.assertEqual(metrics["source_frames_consumed_total"], 0)
        self.assertEqual(metrics["native_render_calls"], 0)
        self.assertEqual(sink.pending_bytes(), len(pcm))
        self.assertFalse(metrics["failed"])
        self.assertTrue(sink._bridge.alive)
        # Sink remains healthy at the exact configured limit.
        blocks = sink.advance(100)
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].frames, 2400)
        self.assertEqual(blocks[0].pcm, pcm)
        self.assertEqual(blocks[0].clock_start_ms, 0)
        self.assertEqual(blocks[0].clock_end_ms, 100)
        m = sink.native_metrics()
        self.assertEqual(m["rendered_frames_total"], 2400)
        self.assertEqual(m["source_frames_consumed_total"], 2400)
        self.assertEqual(m["native_sample_time_before_last"], 0)
        self.assertEqual(m["native_sample_time_after_last"], 2400)
        self.assertEqual(m["native_sample_time_tick_end"], 2400)
        self.assertTrue(m["native_sample_time_continuous"])
        sink.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink.cleanup_metrics()))

        # Normal large advance > max_render_frames still works with 65536-frame
        # native render chunks (no full-advance silence allocation).
        big_pcm = _tone_frames(72000, freq=300.0, amp=0.25)
        sink2 = MacOSNativeAudioOutput(FMT24, max_render_frames=65536)
        sink2.enqueue(3, 0, big_pcm)
        started2 = time.monotonic()
        big_blocks = sink2.advance(3000)
        self.assertLess(time.monotonic() - started2, 5.0)
        self.assertEqual(len(big_blocks), 1)
        self.assertEqual(big_blocks[0].frames, 72000)
        self.assertEqual(big_blocks[0].pcm, big_pcm)
        self.assertEqual((big_blocks[0].clock_start_ms, big_blocks[0].clock_end_ms), (0, 3000))
        bm = sink2.native_metrics()
        self.assertEqual(bm["native_render_calls"], 2)
        self.assertEqual(bm["rendered_frames_total"], 72000)
        self.assertEqual(bm["source_frames_consumed_total"], 72000)
        self.assertEqual(bm["underrun_silence_frames_total"], 0)
        self.assertEqual(bm["native_max_abs_waveform_error_lsb"], 0)
        self.assertEqual(bm["native_sample_time_before_last"], 65536)
        self.assertEqual(bm["native_sample_time_after_last"], 72000)
        self.assertEqual(bm["native_sample_time_tick_start"], 0)
        self.assertEqual(bm["native_sample_time_tick_end"], 72000)
        self.assertTrue(bm["native_sample_time_continuous"])
        sink2.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink2.cleanup_metrics()))

    def test_engine_unaligned_tail_receipts_lipsync_and_clock_separation(self):
        pcm = _tone_frames(250, freq=520.0, amp=0.35)
        sink = MacOSNativeAudioOutput(FMT24)
        transport = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, fmt: pcm,
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink,
            block_ms=10,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        try:
            handle = engine.start_turn(
                "unaligned", [SegmentSpec(0, "TAIL", "tail-seg")]
            )
            transport.deliver_all()
            engine.advance(10)
            self.assertEqual(engine.active_handle, handle)
            self.assertEqual(engine.turn_receipts, [])
            engine.advance(10)
            self.assertIsNone(engine.active_handle)
            self.assertEqual(len(engine.turn_receipts), 1)
            receipt = engine.turn_receipts[0]
            self.assertEqual(receipt.state, "completed")
            self.assertEqual(receipt.consumed_frames, 250)
            self.assertEqual(receipt.consumed_bytes, 500)
            self.assertEqual(receipt.received_bytes, 500)
            self.assertAlmostEqual(receipt.position_ms, 250 * 1000 / 24000, places=3)
            self.assertEqual(engine.now_ms, 20)
            self.assertEqual(sink.now_ms, 20)
            self.assertEqual(sink.source_frames_consumed_total, 250)
            self.assertEqual(sink.source_frames_by_playback_id, {handle.playback_id: 250})
            self.assertEqual(sink.underrun_silence_frames_total, 230)
            self.assertEqual(sink.rendered_frames_total, 480)
            self.assertEqual(engine.current_mouth, 0.0)
            self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
            self.assertEqual(engine.lipsync_timeline[-1].openness, 0.0)
            audio_cues = [c for c in engine.lipsync_timeline if c.kind == "audio"]
            self.assertGreaterEqual(len(audio_cues), 2)
            self.assertGreater(max(c.openness for c in audio_cues), 0.1)
            self.assertTrue(all(c.seq == 0 for c in audio_cues))
            # The second cue spans the full render tick including trailing
            # silence, while the receipt credits only the 10 source frames.
            self.assertEqual(
                [(c.start_ms, c.end_ms) for c in audio_cues[:2]],
                [(0, 10), (10, 20)],
            )
        finally:
            engine.close()
        cleanup = sink.cleanup_metrics()
        self.assertTrue(native_scene._native_cleanup_ok(cleanup))

    def test_engine_accepts_arbitrary_byte_fragments_across_events(self):
        pcm = _tone_frames(250, freq=660.0, amp=0.3)
        sink = MacOSNativeAudioOutput(FMT24)
        transport = SimulatedTransport(plan_on_start=False)
        engine = PlaybackEngine(
            transport,
            sink,
            block_ms=10,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        try:
            handle = engine.start_turn(
                "fragments", [SegmentSpec(0, "FRAG", "frag-seg")]
            )
            pos = 0
            sizes = [1, 3, 2, 5, 1, 7, 4]
            idx = 0
            while pos < len(pcm):
                size = sizes[idx % len(sizes)]
                transport.emit_chunk(handle.playback_id, 0, pcm[pos : pos + size])
                pos += size
                idx += 1
            transport.emit_end(handle.playback_id, 0)
            engine.advance(10)
            engine.advance(10)
            self.assertIsNone(engine.active_handle)
            receipt = engine.turn_receipts[-1]
            self.assertEqual(receipt.state, "completed")
            self.assertEqual(receipt.consumed_frames, 250)
            self.assertEqual(sink.source_frames_consumed_total, 250)
            self.assertEqual(sink.underrun_silence_frames_total, 230)
            self.assertEqual(engine.now_ms, 20)
            self.assertEqual(
                sink.native_metrics()["native_max_abs_waveform_error_lsb"], 0
            )
        finally:
            engine.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink.cleanup_metrics()))

    def test_pause_resume_and_simulated_interruption_preserve_source(self):
        pcm = _tone_frames(480, freq=440.0, amp=0.4)
        sink = MacOSNativeAudioOutput(FMT24)
        sink.enqueue(1, 0, pcm)
        first = sink.advance(10)
        self.assertEqual(first[0].frames, 240)
        mouth_block_rms = math.sqrt(
            sum(v * v for v in struct.unpack("<240h", first[0].pcm)) / 240
        )
        self.assertGreater(mouth_block_rms, 1000)
        sink.pause()
        self.assertTrue(sink.paused)
        paused = sink.advance(10)
        self.assertEqual(paused, [])
        self.assertEqual(sink.source_frames_consumed_total, 240)
        self.assertEqual(sink.pending_bytes(), 480)
        self.assertEqual(sink.paused_silence_frames_total, 240)
        self.assertEqual(sink.underrun_silence_frames_total, 0)
        self.assertEqual(sink.now_ms, 20)
        self.assertEqual(sink.rendered_frames_total, 480)
        pm = sink.native_metrics()
        self.assertEqual(pm["native_sample_time_before_last"], 240)
        self.assertEqual(pm["native_sample_time_after_last"], 480)
        self.assertEqual(pm["native_sample_time_tick_start"], 240)
        self.assertEqual(pm["native_sample_time_tick_end"], 480)
        self.assertTrue(pm["native_sample_time_continuous"])
        sink.resume()
        self.assertFalse(sink.paused)
        resumed = sink.advance(10)
        self.assertEqual(len(resumed), 1)
        self.assertEqual(resumed[0].frames, 240)
        self.assertEqual(resumed[0].pcm, pcm[480:])
        self.assertEqual(sink.source_frames_consumed_total, 480)
        self.assertEqual(sink.now_ms, 30)
        self.assertEqual(sink.rendered_frames_total, 720)
        self.assertEqual(sink.silence_fill_frames_total, 240)
        final_m = sink.native_metrics()
        self.assertEqual(final_m["native_sample_time_before_last"], 480)
        self.assertEqual(final_m["native_sample_time_after_last"], 720)
        self.assertEqual(final_m["native_sample_time_tick_end"], 720)
        self.assertTrue(final_m["native_sample_time_continuous"])
        self.assertFalse(final_m["hardware_clock_connected"])
        sink.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink.cleanup_metrics()))

        metrics = run_native_pause_resume_verification()
        self.assertEqual(metrics["input_frames"], 2880)
        self.assertEqual(metrics["source_frames_consumed_total"], 2880)
        self.assertEqual(metrics["native_rendered_frames_total"], 3360)
        self.assertEqual(metrics["paused_silence_frames_total"], 480)
        self.assertEqual(metrics["underrun_silence_frames_total"], 0)
        self.assertEqual(metrics["render_clock_ms"], 140)
        self.assertEqual(metrics["mouth_during_pause"], 0.0)
        self.assertGreater(metrics["max_mouth_openness"], 0.1)
        self.assertEqual(metrics["turn_state"], "completed")
        self.assertEqual(metrics["native_sample_time_after_last"], 3360)
        self.assertEqual(metrics["native_sample_time_tick_end"], 3360)
        self.assertTrue(metrics["native_sample_time_continuous"])
        self.assertFalse(metrics["hardware_clock_connected"])
        self.assertIn("manualRenderingSampleTime", str(metrics["clock_source"]))
        self.assertTrue(metrics["cleanup_ok"])
        self.assertEqual(metrics["cleanup"]["cleanup_errors"], 0)

    def test_flush_and_interrupt_next_generation_has_no_old_audio_residue(self):
        old_pcm = _tone_frames(6000, freq=220.0, amp=0.4)  # 250 ms
        new_pcm = _tone_frames(4800, freq=880.0, amp=0.25)  # 200 ms

        # Direct sink flush -> next generation renders only its own PCM.
        sink = MacOSNativeAudioOutput(FMT24)
        sink.enqueue(1, 0, old_pcm[:480])
        sink.enqueue(1, 0, old_pcm[480:960])
        first = sink.advance(10)
        self.assertEqual(first[0].playback_id, 1)
        self.assertEqual(sink.pending_bytes(), 480)
        flushed = sink.flush()
        self.assertEqual(flushed, 480)
        self.assertEqual(sink.pending_bytes(), 0)
        sink.enqueue(2, 0, new_pcm[:960])
        block = sink.advance(10)[0]
        self.assertEqual(block.playback_id, 2)
        self.assertEqual(block.pcm, new_pcm[:480])
        self.assertEqual(sink.source_frames_by_playback_id, {1: 240, 2: 240})
        self.assertEqual(sink.discarded_bytes_total, 480)
        fm = sink.native_metrics()
        self.assertEqual(fm["native_sample_time_before_last"], 240)
        self.assertEqual(fm["native_sample_time_after_last"], 480)
        self.assertEqual(fm["native_sample_time_tick_start"], 240)
        self.assertEqual(fm["native_sample_time_tick_end"], 480)
        self.assertTrue(fm["native_sample_time_continuous"])
        sink.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink.cleanup_metrics()))

        # Engine interrupt flushes old queue; next turn with same business
        # turn_id must render only new PCM and ignore late old transport events.
        sink2 = MacOSNativeAudioOutput(FMT24)
        payloads = {"OLD": old_pcm, "NEW": new_pcm}
        transport = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, fmt: payloads[segment.text],
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink2,
            block_ms=10,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        try:
            old_handle = engine.start_turn(
                "reused-bidi", [SegmentSpec(0, "OLD", "seg-old")]
            )
            transport.deliver_all()
            engine.advance(10)
            engine.advance(10)
            self.assertTrue(
                engine.interrupt("v06_barge_in", playback_id=old_handle.playback_id)
            )
            self.assertEqual(engine.turn_receipts[-1].state, "interrupted")
            self.assertEqual(sink2.pending_bytes(), 0)
            self.assertEqual(engine.current_mouth, 0.0)
            discarded_after_interrupt = sink2.discarded_bytes_total
            self.assertGreater(discarded_after_interrupt, 0)
            old_frames = sink2.source_frames_by_playback_id[old_handle.playback_id]
            self.assertEqual(old_frames, 480)

            new_handle = engine.start_turn(
                "reused-bidi", [SegmentSpec(0, "NEW", "seg-new")]
            )
            transport.deliver_all()
            dropped_before = engine.diagnostics().dropped_events
            transport.emit_chunk(old_handle.playback_id, 0, old_pcm[:480])
            transport.emit_end(old_handle.playback_id, 0)
            transport.emit_error(old_handle.playback_id, "late_old", "late old")
            self.assertEqual(engine.active_handle, new_handle)
            self.assertEqual(
                engine.diagnostics().dropped_events - dropped_before, 3
            )
            engine.advance(10)
            self.assertEqual(engine.current_mouth > 0.0, True)
            ticks = 1
            while engine.active_handle is not None and ticks < 40:
                engine.advance(10)
                ticks += 1
            self.assertIsNone(engine.active_handle)
            receipt = engine.turn_receipts[-1]
            self.assertEqual(receipt.playback_id, new_handle.playback_id)
            self.assertEqual(receipt.state, "completed")
            self.assertEqual(receipt.consumed_frames, 4800)
            self.assertEqual(
                sink2.source_frames_by_playback_id,
                {old_handle.playback_id: 480, new_handle.playback_id: 4800},
            )
            self.assertEqual(sink2.pending_bytes(), 0)
            self.assertEqual(engine.current_mouth, 0.0)
            self.assertEqual(engine.lipsync_timeline[-1].kind, "reset")
            metrics = sink2.native_metrics()
            self.assertEqual(
                metrics["rendered_frames_total"],
                metrics["source_frames_consumed_total"]
                + metrics["underrun_silence_frames_total"]
                + metrics["paused_silence_frames_total"],
            )
            self.assertEqual(metrics["native_max_abs_waveform_error_lsb"], 0)
            self.assertTrue(metrics["native_sample_time_continuous"])
            self.assertEqual(
                metrics["native_sample_time_after_last"],
                metrics["rendered_frames_total"],
            )
            self.assertEqual(
                metrics["native_sample_time_tick_end"],
                metrics["rendered_frames_total"],
            )
            self.assertFalse(metrics["hardware_clock_connected"])
        finally:
            engine.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink2.cleanup_metrics()))

    def test_queue_limits_cleanup_and_multi_round_helper_lifecycle(self):
        sink = MacOSNativeAudioOutput(FMT24, max_buffered_bytes=300, max_pending_chunks=2)
        sink.enqueue(1, 0, _tone_frames(120))  # 240 bytes
        with self.assertRaises(NativeAudioLimitError) as ctx:
            sink.enqueue(1, 0, _tone_frames(60))  # +120 -> 360 > 300
        self.assertEqual(ctx.exception.code, "native_limit_exceeded")
        self.assertEqual(sink.pending_bytes(), 240)
        sink.enqueue(1, 0, _tone_frames(20))  # 40 bytes -> 280
        with self.assertRaises(NativeAudioLimitError):
            sink.enqueue(1, 0, b"\x00\x00")  # third chunk > max_pending_chunks
        self.assertEqual(sink.pending_bytes(), 280)
        sink.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink.cleanup_metrics()))

        # Engine turns queue-limit errors into explicit failed receipts.
        sink2 = MacOSNativeAudioOutput(FMT24, max_buffered_bytes=200)
        transport = SimulatedTransport(
            chunk_ms=20,
            audio_factory=lambda segment, fmt: _tone_frames(480),
            plan_on_start=True,
        )
        engine = PlaybackEngine(
            transport,
            sink2,
            block_ms=10,
            input_idle_timeout_ms=None,
            first_audio_timeout_ms=None,
            stall_timeout_ms=None,
        )
        try:
            engine.start_turn("limit", [SegmentSpec(0, "LIMIT", "limit-seg")])
            transport.deliver_all()
            receipt = engine.turn_receipts[-1]
            self.assertEqual(receipt.state, "failed")
            self.assertEqual(receipt.error_code, "audio_output_error")
            self.assertEqual(sink2.pending_bytes(), 0)
            self.assertEqual(engine.current_mouth, 0.0)
        finally:
            engine.close()
        self.assertTrue(native_scene._native_cleanup_ok(sink2.cleanup_metrics()))

        # Multiple sequential helper lifecycles clean up without leftovers.
        for round_index in range(2):
            with MacOSNativeAudioOutput(FMT24) as round_sink:
                round_sink.enqueue(round_index + 1, 0, _tone_frames(240))
                blocks = round_sink.advance(10)
                self.assertEqual(blocks[0].frames, 240)
            cleanup = round_sink.cleanup_metrics()
            self.assertTrue(native_scene._native_cleanup_ok(cleanup))
            self.assertEqual(cleanup["helper_exit_code"], 0)

    def test_default_python_sink_path_is_unchanged(self):
        sink = DeterministicSilentSink(FMT24)
        transport = SimulatedTransport(plan_on_start=False)
        engine = PlaybackEngine(transport, sink, block_ms=10)
        handle = engine.start_turn("py", [SegmentSpec(0, "PY", "py-seg")])
        transport.emit_chunk(handle.playback_id, 0, _tone_frames(240))
        transport.emit_end(handle.playback_id, 0)
        engine.advance(10)
        self.assertEqual(engine.turn_receipts[-1].state, "completed")
        self.assertEqual(sink.now_ms, 10)
        self.assertIsInstance(sink, DeterministicSilentSink)
        engine.close()


@native_required
class V06SceneAndDemoTests(_TempDirMixin, unittest.TestCase):
    def test_native_verify_default_synthetic_and_explicit_wav_non_aligned_readonly(self):
        metrics = run_native_pcm_verification(default_synthetic_output_pcm())
        self.assertEqual(metrics["source"], "synthetic")
        self.assertEqual(metrics["engine"], "AVAudioEngine")
        self.assertEqual(metrics["manual_rendering_mode"], "offline")
        self.assertIn("no", str(metrics["device_io"]).lower())
        self.assertEqual(metrics["input_frames"], 5880)
        self.assertEqual(metrics["native_rendered_frames_total"], 6000)
        self.assertEqual(metrics["source_frames_consumed_total"], 5880)
        self.assertEqual(metrics["underrun_silence_frames_total"], 120)
        self.assertEqual(metrics["paused_silence_frames_total"], 0)
        self.assertEqual(metrics["render_clock_ms"], 250)
        self.assertEqual(metrics["source_clock_ms"], 245.0)
        self.assertEqual(metrics["native_sample_time_before_last"], 5760)
        self.assertEqual(metrics["native_sample_time_after_last"], 6000)
        self.assertEqual(metrics["native_sample_time_tick_start"], 5760)
        self.assertEqual(metrics["native_sample_time_tick_end"], 6000)
        self.assertTrue(metrics["native_sample_time_continuous"])
        self.assertFalse(metrics["hardware_clock_connected"])
        self.assertIn("manualRenderingSampleTime", str(metrics["clock_source"]))
        self.assertGreater(metrics["native_non_silent_frames_total"], 5000)
        self.assertGreater(metrics["native_peak"], 0.3)
        self.assertGreater(metrics["native_rms"], 0.2)
        self.assertLessEqual(metrics["native_max_abs_waveform_error_lsb"], 2)
        self.assertEqual(metrics["turn_state"], "completed")
        self.assertEqual(metrics["receipt_consumed_frames"], 5880)
        self.assertAlmostEqual(metrics["receipt_position_ms"], 245.0, places=3)
        self.assertGreater(metrics["max_mouth_openness"], 0.2)
        self.assertEqual(metrics["final_mouth_openness"], 0.0)
        self.assertTrue(metrics["cleanup_ok"])
        self.assertEqual(metrics["cleanup"]["cleanup_errors"], 0)

        tmp = self._temp_dir()
        wav_path = tmp / "explicit_250f.wav"
        pcm = _tone_frames(250, freq=390.0, amp=0.35)
        wav_bytes = _wav_bytes(pcm)
        wav_path.write_bytes(wav_bytes)
        before_hash = hashlib.sha256(wav_path.read_bytes()).hexdigest()
        wav_metrics = run_wav_native_file_verification(wav_path)
        after_hash = hashlib.sha256(wav_path.read_bytes()).hexdigest()
        self.assertEqual(before_hash, after_hash)
        self.assertEqual(wav_metrics["source"], "explicit_wav")
        self.assertEqual(wav_metrics["wav"]["frames"], 250)
        self.assertEqual(wav_metrics["wav"]["bytes"], 500)
        self.assertEqual(wav_metrics["input_frames"], 250)
        self.assertEqual(wav_metrics["native_rendered_frames_total"], 480)
        self.assertEqual(wav_metrics["source_frames_consumed_total"], 250)
        self.assertEqual(wav_metrics["underrun_silence_frames_total"], 230)
        self.assertEqual(wav_metrics["render_clock_ms"], 20)
        self.assertEqual(wav_metrics["native_sample_time_before_last"], 240)
        self.assertEqual(wav_metrics["native_sample_time_after_last"], 480)
        self.assertEqual(wav_metrics["native_sample_time_tick_start"], 240)
        self.assertEqual(wav_metrics["native_sample_time_tick_end"], 480)
        self.assertTrue(wav_metrics["native_sample_time_continuous"])
        self.assertFalse(wav_metrics["hardware_clock_connected"])
        self.assertAlmostEqual(wav_metrics["source_clock_ms"], 250 * 1000 / 24000, places=3)
        self.assertEqual(wav_metrics["turn_state"], "completed")
        self.assertEqual(wav_metrics["receipt_consumed_frames"], 250)
        self.assertGreater(wav_metrics["native_non_silent_frames_total"], 200)
        self.assertGreater(wav_metrics["max_mouth_openness"], 0.1)
        self.assertEqual(wav_metrics["final_mouth_openness"], 0.0)
        self.assertTrue(wav_metrics["cleanup_ok"])
        serialized = json.dumps(wav_metrics, ensure_ascii=False)
        self.assertNotIn(str(wav_path), serialized)
        self.assertNotIn(str(tmp), serialized)

    def test_wav_reader_rejects_invalid_formats_before_native_helper(self):
        tmp = self._temp_dir()
        valid_pcm = _tone_frames(240)
        bad_cases = {
            "wav_format_invalid_rate": (
                _wav_bytes(valid_pcm, rate=16000),
                "wav_format_invalid",
            ),
            "wav_format_invalid_channels": (
                _wav_bytes(b"\x00\x00" * 480, channels=2),
                "wav_format_invalid",
            ),
            "wav_format_invalid_width": (
                _wav_bytes(b"\x00" * 480, width=1),
                "wav_format_invalid",
            ),
            "wav_invalid": (b"not a wav", "wav_invalid"),
            "wav_truncated": (_wav_bytes(valid_pcm)[:100], "wav_truncated"),
            "wav_empty": (_wav_bytes(b""), "wav_empty"),
        }
        for label, (data, expected) in bad_cases.items():
            with self.subTest(case=label):
                path = tmp / f"{label}.wav"
                path.write_bytes(data)
                before = path.read_bytes()
                with self.assertRaises(WavInputError) as ctx:
                    load_pcm16_wav_24k_readonly(path)
                self.assertEqual(ctx.exception.code, expected)
                self.assertEqual(path.read_bytes(), before)
                # Invalid WAV must fail before any native helper availability check.
                with self.assertRaises(WavInputError):
                    run_wav_native_file_verification(
                        path, helper_path=tmp / "no_such_helper"
                    )

        with self.assertRaises(WavInputError) as ctx:
            load_pcm16_wav_24k_readonly(tmp / "missing.wav")
        self.assertEqual(ctx.exception.code, "wav_unreadable")
        valid_path = tmp / "too_big.wav"
        valid_path.write_bytes(_wav_bytes(valid_pcm))
        with self.assertRaises(WavInputError) as ctx:
            load_pcm16_wav_24k_readonly(valid_path, max_bytes=64)
        self.assertEqual(ctx.exception.code, "wav_too_large")

    def test_bidirectional_silent_scene_end_to_end(self):
        metrics = run_bidirectional_silent_scene()
        self.assertEqual(metrics["scene"], "native_bidirectional_silent")
        self.assertIn("no AEC", str(metrics["device_boundary"]))
        self.assertEqual(metrics["vad_counts"]["noise_rejected"], 1)
        self.assertEqual(metrics["speech_start_events"], 1)
        self.assertEqual(metrics["speech_end_events"], 1)
        self.assertEqual(metrics["barge_interrupted_actions"], 1)
        self.assertEqual(metrics["barge_interrupt_count"], 1)
        self.assertEqual(
            metrics["barge_outcome_counts"].get("interrupted"), 1
        )
        self.assertIn(
            "not_confirmed_speech_start",
            metrics["barge_ignored_reasons"],
        )
        self.assertIn("already_triggered", metrics["barge_ignored_reasons"])
        self.assertIn(
            "not_confirmed_speech_start",
            metrics["recovery_ignored_reasons"],
        )
        self.assertEqual(metrics["first_turn_state"], "interrupted")
        self.assertEqual(metrics["second_turn_state"], "completed")
        self.assertEqual(metrics["first_receipt_consumed_frames"], 4080)
        self.assertEqual(metrics["second_receipt_consumed_frames"], 4800)
        self.assertGreater(metrics["old_max_mouth_openness"], 0.1)
        self.assertEqual(metrics["mouth_after_interrupt"], 0.0)
        self.assertGreater(metrics["recovery_max_mouth_openness"], 0.1)
        self.assertEqual(metrics["final_mouth_openness"], 0.0)
        self.assertEqual(metrics["late_old_binding_reason"], "stale_binding")
        self.assertEqual(metrics["late_old_transport_dropped"], 3)
        self.assertEqual(metrics["scripted_asr_final_count"], 1)
        self.assertEqual(metrics["scripted_asr_final_text"], "SYNTHETIC_V06_BARGE")
        self.assertEqual(metrics["recovery_vad_counts"].get("speech_start", 0), 0)
        self.assertEqual(metrics["native_rendered_frames_total"], 12000)
        self.assertEqual(metrics["source_frames_consumed_total"], 8880)
        self.assertEqual(
            metrics["source_frames_by_playback_id"], {1: 4080, 2: 4800}
        )
        self.assertEqual(metrics["underrun_silence_frames_total"], 3120)
        self.assertEqual(metrics["render_clock_ms"], 500)
        self.assertAlmostEqual(metrics["source_clock_ms"], 370.0, places=3)
        self.assertGreater(metrics["discarded_bytes_total"], 0)
        self.assertGreater(metrics["native_non_silent_frames_total"], 7000)
        self.assertGreater(metrics["native_peak"], 0.25)
        self.assertLessEqual(metrics["native_max_abs_waveform_error_lsb"], 2)
        self.assertEqual(metrics["native_sample_time_after_last"], 12000)
        self.assertEqual(metrics["native_sample_time_tick_end"], 12000)
        self.assertTrue(metrics["native_sample_time_continuous"])
        self.assertFalse(metrics["hardware_clock_connected"])
        self.assertIn("manualRenderingSampleTime", str(metrics["clock_source"]))
        self.assertTrue(metrics["cleanup_ok"])
        self.assertEqual(metrics["cleanup"]["cleanup_errors"], 0)

    def test_demo_cli_synthetic_wav_and_missing_helper(self):
        # Default synthetic acceptance mode.
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            code = demo_v06_native_audio.main(["--json"])
        self.assertEqual(code, 0)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(
            set(payload), {"native_verify", "pause_resume", "bidirectional"}
        )
        self.assertTrue(payload["native_verify"]["cleanup_ok"])
        self.assertTrue(payload["pause_resume"]["cleanup_ok"])
        self.assertTrue(payload["bidirectional"]["cleanup_ok"])
        self.assertNotIn(str(_HERE), stdout.getvalue())

        # Explicit WAV read-only mode, text output.
        tmp = self._temp_dir()
        wav_path = tmp / "demo_wav.wav"
        wav_path.write_bytes(_wav_bytes(_tone_frames(240)))
        before = hashlib.sha256(wav_path.read_bytes()).hexdigest()
        stdout2 = io.StringIO()
        with contextlib.redirect_stdout(stdout2):
            code2 = demo_v06_native_audio.main(["--input-wav", str(wav_path)])
        self.assertEqual(code2, 0)
        text = stdout2.getvalue()
        self.assertEqual(hashlib.sha256(wav_path.read_bytes()).hexdigest(), before)
        self.assertIn("WAV_SOURCE explicit_wav", text)
        self.assertIn("NATIVE_VERIFY", text)
        self.assertIn("underrun_fill=0", text)
        self.assertIn("V06_OFFLINE_NATIVE_OK", text)
        self.assertNotIn(str(wav_path), text)
        self.assertNotIn(str(tmp), text)

        # Invalid WAV and missing helper are explicit non-zero failures (no fallback).
        bad_wav = tmp / "bad.wav"
        bad_wav.write_bytes(b"not a wav")
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            code3 = demo_v06_native_audio.main(["--input-wav", str(bad_wav)])
        self.assertEqual(code3, 1)
        self.assertIn("v06_error=wav_input", stderr.getvalue())
        self.assertNotIn(str(bad_wav), stderr.getvalue())

        stderr2 = io.StringIO()
        with contextlib.redirect_stderr(stderr2):
            code4 = demo_v06_native_audio.main(
                ["--native-helper", str(tmp / "missing_helper")]
            )
        self.assertEqual(code4, 1)
        text2 = stderr2.getvalue()
        self.assertIn("v06_error=native_audio", text2)
        self.assertIn("code=native_unavailable", text2)
        self.assertNotIn("V06_OFFLINE_NATIVE_OK", text2)


if __name__ == "__main__":
    unittest.main()
