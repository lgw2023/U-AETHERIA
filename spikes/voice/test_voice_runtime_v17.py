from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import select
import subprocess
import sys
import threading
import time
import unittest
from typing import Callable, Dict, List, Optional, Tuple
from unittest.mock import patch

from device_event_bridge import DEFAULT_DEVICE_EVENT_HELPER_PATH
from device_voice import DeviceVoiceError, DeviceVoiceSession
from duplex_voice import DuplexVoiceSession
from device_voice_runtime import (
    PCM_DIAGNOSTICS_SCHEMA,
    RUNTIME_DIAGNOSTICS_SCHEMA,
    PCM_FRAME_BYTES,
    PCM_FRAME_FRAMES,
    PCM_FRAME_SCHEMA,
    PCM_SAMPLE_RATE,
    RuntimePcmConsumer,
    RuntimePcmFrame,
    DeviceVoiceRuntime,
    VoiceRuntimeError,
)
from native_audio import DEFAULT_HELPER_PATH as DEFAULT_NATIVE_HELPER_PATH
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from test_device_lifecycle import _TransportPool
from test_voice_runtime import _RawSeq, _options, _raw
from test_voice_runtime_v16 import _FakeClock
from stability_v16 import V17_STABILITY_SCHEMA
from stability_v17 import run_v17_stability


HERE = Path(__file__).resolve().parent
DEMO = HERE / "demo_v17_pcm_stream.py"
STABILITY = HERE / "stability_v17.py"
HELPER_READY = __import__("os").access(
    DEFAULT_DEVICE_EVENT_HELPER_PATH, __import__("os").X_OK
)
NATIVE_HELPER_READY = __import__("os").access(
    DEFAULT_NATIVE_HELPER_PATH, __import__("os").X_OK
)


@unittest.skipUnless(HELPER_READY, "V14 offline Swift helper not built")
class DeviceVoiceRuntimeV17Tests(unittest.TestCase):
    def _make(
        self,
        *,
        auto_advance: bool = True,
        auto_pcm_output: bool = True,
        auto_tick_ms: int = 10,
        auto_max_catchup_ticks: int = 4,
        auto_long_pause_ms: int = 1000,
        max_output_pending: int = 64,
        max_pcm_pending: int = 8,
        max_pcm_latency_ms: Optional[int] = None,
        idle_poll_ms: int = 1,
        max_pending_commands: int = 32,
        monotonic_fn: Optional[Callable[[], float]] = None,
        options: Optional[Dict[str, object]] = None,
    ) -> Tuple[_TransportPool, object, DeviceVoiceRuntime]:
        pool = _TransportPool(
            options=dict(options) if options is not None else _options(),
            segment_ms=100,
        )
        device = pool.device(
            device_id="v17-test-device",
            session_id="v17-test-session",
            scope_id="v17-test-scope",
        )
        runtime = DeviceVoiceRuntime(
            device,
            auto_advance=auto_advance,
            auto_pcm_output=auto_pcm_output,
            auto_tick_ms=auto_tick_ms,
            auto_max_catchup_ticks=auto_max_catchup_ticks,
            auto_long_pause_ms=auto_long_pause_ms,
            max_output_pending=max_output_pending,
            max_pcm_pending=max_pcm_pending,
            max_pcm_latency_ms=max_pcm_latency_ms,
            idle_poll_ms=idle_poll_ms,
            max_pending_commands=max_pending_commands,
            monotonic_fn=monotonic_fn,
        )
        self.addCleanup(
            lambda: runtime.close(timeout_ms=3000)
            if not runtime.closed
            else None
        )
        return pool, device, runtime

    def _wait_until(
        self, predicate: Callable[[], bool], timeout_s: float = 2.0
    ) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.001)
        return bool(predicate())

    def _wait_running(self, runtime: DeviceVoiceRuntime) -> None:
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state == "running", timeout_s=2.0
            ),
            runtime.diagnostics(timeout_ms=1000).get("auto"),
        )

    def _start_playback(
        self, runtime: DeviceVoiceRuntime, turn_id: str = "v17-turn"
    ) -> object:
        handle = runtime.start_text_turn(turn_id, timeout_ms=3000)
        runtime.append_text_segment(
            "SYNTH_V17_TEXT", "seg-1", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        return handle

    def _tick_auto_ms(
        self,
        runtime: DeviceVoiceRuntime,
        clock: _FakeClock,
        ms: int,
        count: int = 1,
    ) -> None:
        for _ in range(count):
            target = runtime._counters["auto_ticks_executed"] + 1
            clock.advance_ms(ms)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime._counters["auto_ticks_executed"]
                    >= target,
                    1.0,
                )
            )
            time.sleep(0.002)

    def _tick_auto(
        self, runtime: DeviceVoiceRuntime, clock: _FakeClock, count: int = 1
    ) -> None:
        self._tick_auto_ms(runtime, clock, 10, count)

    def _poll_frames(
        self,
        consumer: RuntimePcmConsumer,
        *,
        min_frames: int = 0,
        max_items: int = 16,
        timeout_s: float = 1.0,
    ) -> List[RuntimePcmFrame]:
        frames: List[RuntimePcmFrame] = []
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            frames.extend(consumer.poll(timeout_ms=0, max_items=max_items))
            if len(frames) >= min_frames:
                break
            time.sleep(0.002)
        return frames

    def _poll_output_until(
        self,
        runtime: DeviceVoiceRuntime,
        predicate: Callable[[List[Dict[str, object]]], bool],
        timeout_s: float = 2.0,
    ) -> List[Dict[str, object]]:
        items: List[Dict[str, object]] = []
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            items.extend(runtime.poll_output(timeout_ms=10, max_items=64))
            if predicate(items):
                return items
        return items

    @staticmethod
    def _flatten_receipts(
        items: List[Dict[str, object]],
    ) -> List[Dict[str, object]]:
        receipts: List[Dict[str, object]] = []
        for item in items:
            raw = item.get("terminal_receipts")
            if isinstance(raw, list):
                for receipt in raw:
                    if isinstance(receipt, dict):
                        receipts.append(receipt)
        return receipts

    def test_default_disabled_compat_and_config_validation(self) -> None:
        clock = _FakeClock(100.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=False,
            monotonic_fn=clock,
        )
        self.assertFalse(runtime.auto_pcm_output)
        with self.assertRaises(VoiceRuntimeError) as ctx:
            runtime.acquire_pcm_consumer()
        self.assertEqual(ctx.exception.code, "runtime_pcm_output_disabled")
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["pcm"]["schema"], PCM_DIAGNOSTICS_SCHEMA)
        self.assertFalse(diag["pcm"]["enabled"])
        self.assertFalse(diag["pcm"]["policy"]["hardware_playback"])
        self.assertFalse(
            diag["device"]["rendered_pcm_observer_installed"]
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

        with self.assertRaises(ValueError) as ctx2:
            DeviceVoiceRuntime(
                _device,
                auto_advance=False,
                auto_pcm_output=True,
            )
        self.assertIn("auto_pcm_output requires auto_advance", str(ctx2.exception))
        for bad in (0, -1, 1025, True, 1.5):
            with self.assertRaises(ValueError):
                DeviceVoiceRuntime(
                    _device,
                    auto_advance=True,
                    auto_pcm_output=True,
                    max_pcm_pending=bad,  # type: ignore[arg-type]
                )
        for bad_latency in (0, -1, 600001, True):
            with self.assertRaises(ValueError):
                DeviceVoiceRuntime(
                    _device,
                    auto_advance=True,
                    auto_pcm_output=True,
                    max_pcm_latency_ms=bad_latency,  # type: ignore[arg-type]
                )

    def test_actual_rendered_pcm_bytes_conserved_and_aligns_metadata_receipt(
        self,
    ) -> None:
        # Independent manual V13 actual render reference (same synthetic
        # transports) for byte-for-byte comparison with V17 auto PCM output.
        manual_pool = _TransportPool(
            options=_options(), segment_ms=100
        )
        manual_device = manual_pool.device(
            device_id="v17-manual-device",
            session_id="v17-manual-session",
            scope_id="v17-manual-scope",
        )
        manual_frames: List[Dict[str, object]] = []
        manual_device.set_rendered_pcm_observer(
            lambda meta: manual_frames.append(dict(meta))
        )
        manual_device.start()
        manual_token = manual_device.token
        manual_handle = manual_device.start_text_turn(
            "t-ref", token=manual_token
        )
        manual_device.append_text_segment(
            "SYNTH_V17_TEXT", "seg-1", handle=manual_handle
        )
        manual_device.end_text_input(handle=manual_handle)
        manual_device.push_input(
            b"\x00\x00" * 320, token=manual_token
        )
        for _ in range(14):
            manual_device.advance_output(10, token=manual_token)
        self.assertEqual(len(manual_frames), 14)
        manual_device.close()

        clock = _FakeClock(2000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=32,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        handle = self._start_playback(runtime, "t-ref")
        frames: List[RuntimePcmFrame] = []
        output_items: List[Dict[str, object]] = []
        for _ in range(14):
            self._tick_auto(runtime, clock, 1)
            frames.extend(
                consumer.poll(timeout_ms=0, max_items=16)
            )
            output_items.extend(
                runtime.poll_output(timeout_ms=0, max_items=64)
            )
        self.assertEqual(len(frames), 14)

        # Byte-for-byte + per-sample metadata equality against V10 actual
        # rendered reference from the manual V13 chain.
        self.assertEqual(
            [f.pcm for f in frames],
            [m["pcm"] for m in manual_frames],
        )
        total_bytes = 0
        total_samples = 0
        total_source = 0
        total_silence = 0
        active_nonzero = 0
        for index, (frame, manual) in enumerate(
            zip(frames, manual_frames)
        ):
            self.assertIsInstance(frame, RuntimePcmFrame)
            self.assertEqual(frame.schema, PCM_FRAME_SCHEMA)
            self.assertIsInstance(frame.pcm, bytes)
            self.assertEqual(frame.frames, PCM_FRAME_FRAMES)
            self.assertEqual(frame.sample_rate, PCM_SAMPLE_RATE)
            self.assertEqual(frame.channels, 1)
            self.assertEqual(frame.sample_width_bytes, 2)
            self.assertEqual(frame.encoding, "pcm_s16le")
            self.assertEqual(len(frame.pcm), PCM_FRAME_BYTES)
            self.assertEqual(
                len(frame.pcm) // 2, frame.frames
            )  # sample count
            self.assertEqual(
                frame.source_frames + frame.silence_fill_frames,
                frame.frames,
            )
            self.assertEqual(frame.source_frames, manual["source_frames"])
            self.assertEqual(
                frame.silence_fill_frames,
                manual["silence_fill_frames"],
            )
            self.assertEqual(
                frame.sample_time_before, manual["sample_time_before"]
            )
            self.assertEqual(
                frame.sample_time_after, manual["sample_time_after"]
            )
            self.assertEqual(
                frame.render_clock_ms, manual["clock_ms"]
            )
            self.assertEqual(frame.lip_value, manual["lip_value"])
            self.assertEqual(frame.paused, manual["paused"])
            self.assertEqual(
                frame.render_backend, manual["render_backend"]
            )
            self.assertTrue(frame.offline_rendered)
            self.assertFalse(frame.hardware_playback)
            self.assertFalse(frame.simulated)
            self.assertEqual(
                frame.generation, handle.generation
            )
            if frame.source_frames > 0 or frame.terminal:
                self.assertEqual(frame.playback_id, handle.playback_id)
                self.assertEqual(frame.turn_id, handle.turn_id)
            self.assertEqual(
                frame.sample_time_after - frame.sample_time_before,
                frame.frames,
            )
            self.assertEqual(frame.render_clock_ms, (index + 1) * 10)
            self.assertEqual(frame.device_clock_ms, (index + 1) * 10)
            if frame.silence_fill_frames:
                tail = frame.pcm[
                    -frame.silence_fill_frames * 2:
                ]
                self.assertEqual(tail, b"\x00" * len(tail))
            if frame.source_frames:
                self.assertTrue(any(frame.pcm))
                active_nonzero += 1
            total_bytes += len(frame.pcm)
            total_samples += len(frame.pcm) // 2
            total_source += frame.source_frames
            total_silence += frame.silence_fill_frames

        self.assertEqual(total_bytes, 14 * PCM_FRAME_BYTES)
        self.assertEqual(total_samples, 14 * PCM_FRAME_FRAMES)
        self.assertEqual(total_source, 2400)
        self.assertGreater(active_nonzero, 0)
        self.assertEqual(total_source + total_silence, total_samples)

        # Align per-frame PCM with V16 metadata advance items and canonical
        # terminal receipt (single critical receipt, consumed_frames=2400).
        advances = {
            int(item["seq"]): item
            for item in output_items
            if item.get("kind") == "advance"
        }
        by_output: Dict[int, List[RuntimePcmFrame]] = {}
        for frame in frames:
            self.assertIsNotNone(frame.output_seq)
            self.assertIn(frame.output_seq, advances)
            by_output.setdefault(int(frame.output_seq), []).append(frame)
        for seq, group in by_output.items():
            item = advances[seq]
            self.assertEqual(item["generation"], handle.generation)
            self.assertEqual(
                sum(f.frames for f in group),
                item["rendered_frames_24k_delta"],
            )
            self.assertEqual(
                sum(f.source_frames for f in group),
                item["consumed_frames_delta"],
            )
            self.assertEqual(
                sum(f.silence_fill_frames for f in group),
                item["rendered_frames_24k_delta"]
                - item["consumed_frames_delta"],
            )
            self.assertEqual(group[-1].tick_lip_value, item["lip_value"])
            self.assertEqual(group[-1].device_clock_ms, item["device_clock_ms"])
            self.assertEqual(group[-1].monotonic_time_s, item["monotonic_time_s"])
        terminal_frames = [f for f in frames if f.terminal]
        self.assertEqual(len(terminal_frames), 1)
        terminal_frame = terminal_frames[0]
        self.assertIsNotNone(terminal_frame.terminal_output_seq)
        critical_items = {
            int(item["seq"]): item
            for item in output_items
            if item.get("kind") == "terminal"
        }
        terminal_item = critical_items[terminal_frame.terminal_output_seq]
        receipts = terminal_item["terminal_receipts"]
        self.assertEqual(len(receipts), 1)
        receipt = receipts[0]
        self.assertEqual(receipt["generation"], handle.generation)
        self.assertEqual(receipt["playback_id"], handle.playback_id)
        self.assertEqual(receipt["turn_id"], handle.turn_id)
        self.assertEqual(receipt["state"], "completed")
        self.assertEqual(receipt["consumed_frames"], total_source)
        self.assertEqual(receipt["consumed_frames"], 2400)

        # PCM must not leak into diagnostics, output items, metadata or repr.
        diag = runtime.diagnostics(timeout_ms=2000)
        pcm_diag = diag["pcm"]
        self.assertEqual(pcm_diag["schema"], PCM_DIAGNOSTICS_SCHEMA)
        self.assertTrue(pcm_diag["active"])
        self.assertTrue(pcm_diag["conservation"]["frames_balanced"])
        self.assertTrue(
            pcm_diag["conservation"]["source_frames_balanced"]
        )
        self.assertTrue(
            pcm_diag["conservation"]["silence_frames_balanced"]
        )
        self.assertEqual(pcm_diag["counters"]["frames_consumed"], 14 * 240)
        self.assertEqual(pcm_diag["counters"]["observer_errors"], 0)
        self.assertEqual(pcm_diag["queue"]["current_chunks"], 0)
        self.assertFalse(pcm_diag["policy"]["raw_pcm_in_diagnostics"])
        self.assertFalse(pcm_diag["policy"]["hardware_playback"])
        self.assertEqual(pcm_diag["latency"]["limit_ms"], 320)
        serialized = json.dumps(diag, sort_keys=True)
        raw_hex = frames[0].pcm[:16].hex()
        self.assertNotIn(raw_hex, serialized)
        self.assertNotIn("SYNTH_V17_TEXT", serialized)
        self.assertNotIn(repr(frames[0].pcm), repr(frames[0]))
        for frame in frames:
            self.assertNotIn("pcm", frame.metadata())
            self.assertNotIn("pcm", frame.to_dict())
            self.assertNotIn(frame.pcm[:8].hex(), repr(frame))
            self.assertEqual(
                frame.to_dict(include_pcm=True)["pcm"], frame.pcm
            )
        for item in output_items:
            self.assertNotIn("pcm", item)
        self.assertNotIn("pcm", diag["device"])
        self.assertNotIn("pcm", diag["output"])
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])
        final_pcm = runtime.diagnostics()["pcm"]
        self.assertTrue(final_pcm["conservation"]["frames_balanced"])
        self.assertEqual(final_pcm["queue"]["current_chunks"], 0)

    @unittest.skipUnless(
        NATIVE_HELPER_READY, "V06 offline audio helper not built"
    )
    def test_native_offline_actual_render_pcm_matches_manual_and_conserved(
        self,
    ) -> None:
        native_options = _options()
        native_options["render_backend"] = "native"
        native_options["helper_path"] = str(DEFAULT_NATIVE_HELPER_PATH)
        manual_pool = _TransportPool(
            options=dict(native_options), segment_ms=100
        )
        manual_device = manual_pool.device(
            device_id="v17-native-manual-device",
            session_id="v17-native-manual-session",
            scope_id="v17-native-manual-scope",
        )
        manual_frames: List[Dict[str, object]] = []
        manual_device.set_rendered_pcm_observer(
            lambda meta: manual_frames.append(dict(meta))
        )
        manual_device.start()
        manual_token = manual_device.token
        manual_handle = manual_device.start_text_turn(
            "t-native", token=manual_token
        )
        manual_device.append_text_segment(
            "SYNTH_V17_NATIVE", "seg-1", handle=manual_handle
        )
        manual_device.end_text_input(handle=manual_handle)
        manual_device.push_input(
            b"\x00\x00" * 320, token=manual_token
        )
        for _ in range(12):
            manual_device.advance_output(10, token=manual_token)
        self.assertEqual(len(manual_frames), 12)
        manual_device.close()

        clock = _FakeClock(3000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            max_pcm_pending=32,
            monotonic_fn=clock,
            options=dict(native_options),
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        self._start_playback(runtime, "t-native")
        frames: List[RuntimePcmFrame] = []
        for _ in range(12):
            self._tick_auto(runtime, clock, 1)
            frames.extend(consumer.poll(timeout_ms=0, max_items=16))
        self.assertEqual(len(frames), 12)
        self.assertEqual(
            [frame.pcm for frame in frames],
            [meta["pcm"] for meta in manual_frames],
        )
        for frame, meta in zip(frames, manual_frames):
            self.assertEqual(frame.source_frames, meta["source_frames"])
            self.assertEqual(
                frame.silence_fill_frames, meta["silence_fill_frames"]
            )
            self.assertEqual(frame.lip_value, meta["lip_value"])
            self.assertEqual(frame.render_backend, meta["render_backend"])
            self.assertTrue(frame.offline_rendered)
            self.assertFalse(frame.hardware_playback)
            self.assertFalse(frame.simulated)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertTrue(diag["pcm"]["conservation"]["frames_balanced"])
        self.assertTrue(diag["pcm"]["conservation"]["source_frames_balanced"])
        self.assertGreater(diag["pcm"]["counters"]["frames_consumed"], 0)
        self.assertGreater(
            diag["pcm"]["counters"]["source_frames_consumed"], 0
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_single_consumer_ownership_release_busy_and_close_cleanup(
        self,
    ) -> None:
        clock = _FakeClock(4000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            max_pcm_pending=8,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        self.assertTrue(consumer.active)
        self.assertTrue(runtime.pcm_consumer_active)
        with self.assertRaises(VoiceRuntimeError) as ctx:
            runtime.acquire_pcm_consumer()
        self.assertEqual(ctx.exception.code, "runtime_pcm_consumer_owned")
        consumer.release()
        self.assertFalse(consumer.active)
        with self.assertRaises(VoiceRuntimeError) as ctx2:
            consumer.poll(timeout_ms=0)
        self.assertEqual(ctx2.exception.code, "runtime_pcm_consumer_released")
        consumer2 = runtime.acquire_pcm_consumer()
        self.assertTrue(consumer2.active)
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        self._start_playback(runtime, "t-busy")
        self._tick_auto(runtime, clock, 2)
        # Same consumer concurrent poll is explicitly rejected (single owner).
        results: Dict[str, object] = {}
        entered = threading.Event()

        def slow_poll() -> None:
            entered.set()
            try:
                results["frames"] = consumer2.poll(
                    timeout_ms=150, max_items=4
                )
            except BaseException as exc:  # pragma: no cover
                results["error"] = exc

        # Drain existing frames first so this poll actually waits.
        consumer2.poll(timeout_ms=0, max_items=16)
        waiter = threading.Thread(target=slow_poll)
        waiter.start()
        self.assertTrue(entered.wait(0.5))
        time.sleep(0.01)
        with self.assertRaises(VoiceRuntimeError) as ctx3:
            consumer2.poll(timeout_ms=0)
        self.assertEqual(ctx3.exception.code, "runtime_pcm_consumer_busy")
        waiter.join(2.0)
        self.assertFalse(waiter.is_alive())
        self.assertEqual(results.get("frames"), [])
        closed = runtime.close(timeout_ms=5000)
        self.assertTrue(closed["cleanup_ok"])
        self.assertFalse(consumer2.active)
        with self.assertRaises(VoiceRuntimeError) as ctx4:
            consumer2.poll(timeout_ms=0)
        self.assertEqual(ctx4.exception.code, "runtime_pcm_consumer_released")
        final = runtime.diagnostics()["pcm"]
        self.assertEqual(final["queue"]["current_chunks"], 0)
        self.assertTrue(final["conservation"]["frames_balanced"])

    def test_long_tick_split_into_aligned_10ms_pcm_frames(self) -> None:
        clock = _FakeClock(5000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=20,
            max_pcm_pending=16,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        handle = self._start_playback(runtime, "t-20ms")
        frames: List[RuntimePcmFrame] = []
        outputs: List[Dict[str, object]] = []
        for _ in range(5):
            target = runtime._counters["auto_ticks_executed"] + 1
            clock.advance_ms(20)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime._counters["auto_ticks_executed"]
                    >= target,
                    1.0,
                )
            )
            time.sleep(0.002)
            frames.extend(consumer.poll(timeout_ms=0, max_items=16))
            outputs.extend(runtime.poll_output(timeout_ms=0, max_items=64))
        self.assertEqual(len(frames), 10)
        advances = [
            item for item in outputs if item.get("kind") == "advance"
        ]
        self.assertEqual(len(advances), 5)
        for index, advance in enumerate(advances):
            pair = frames[index * 2:(index + 1) * 2]
            self.assertEqual(len(pair), 2)
            self.assertEqual(
                [f.render_clock_ms for f in pair],
                [(index * 2 + 1) * 10, (index * 2 + 2) * 10],
            )
            self.assertEqual(
                [f.device_clock_ms for f in pair],
                [(index + 1) * 20, (index + 1) * 20],
            )
            self.assertEqual(pair[0].output_seq, advance["seq"])
            self.assertEqual(pair[1].output_seq, advance["seq"])
            self.assertEqual(
                sum(f.frames for f in pair),
                advance["rendered_frames_24k_delta"],
            )
            self.assertEqual(
                sum(f.source_frames for f in pair),
                advance["consumed_frames_delta"],
            )
            self.assertEqual(pair[-1].tick_lip_value, advance["lip_value"])
            self.assertEqual(pair[-1].lip_value, advance["lip_value"])
        self.assertEqual(frames[0].sample_time_before, 0)
        for left, right in zip(frames, frames[1:]):
            self.assertEqual(left.sample_time_after, right.sample_time_before)
            self.assertEqual(left.generation, handle.generation)
        final = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertTrue(final["conservation"]["frames_balanced"])
        self.assertTrue(final["conservation"]["source_frames_balanced"])
        self.assertEqual(final["counters"]["observer_errors"], 0)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_bounded_slow_and_no_consumer_drop_discontinuity_and_latency(self) -> None:
        clock = _FakeClock(6000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            max_pcm_pending=4,
            max_pcm_latency_ms=40,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        self._start_playback(runtime, "t-slow")
        # Produce 12 frames without consuming: queue must stay <= 4, dropping
        # oldest with observable counters and discontinuity.
        self._tick_auto(runtime, clock, 12)
        diag = runtime.diagnostics(timeout_ms=2000)
        pcm_diag = diag["pcm"]
        self.assertEqual(pcm_diag["queue"]["capacity_chunks"], 4)
        self.assertEqual(pcm_diag["queue"]["capacity_bytes"], 4 * 480)
        self.assertEqual(pcm_diag["queue"]["current_chunks"], 4)
        self.assertEqual(pcm_diag["queue"]["peak_chunks"], 4)
        self.assertLessEqual(
            pcm_diag["queue"]["peak_bytes"], 4 * 480
        )
        self.assertEqual(runtime.pcm_pending_chunks, 4)
        self.assertEqual(pcm_diag["counters"]["chunks_dropped_overflow"], 8)
        self.assertEqual(pcm_diag["counters"]["frames_dropped"], 8 * 240)
        self.assertTrue(pcm_diag["conservation"]["frames_balanced"])
        self.assertEqual(
            pcm_diag["counters"]["frames_rendered"], 12 * 240
        )
        frames = consumer.poll(timeout_ms=0, max_items=16)
        self.assertEqual(len(frames), 4)
        self.assertEqual([f.seq for f in frames], [9, 10, 11, 12])
        self.assertTrue(frames[0].discontinuity)
        self.assertEqual(frames[0].dropped_before_chunks, 8)
        self.assertEqual(frames[0].dropped_before_frames, 8 * 240)
        self.assertFalse(frames[1].discontinuity)
        self.assertLessEqual(
            max(f.age_s for f in frames), 0.040 + 1e-6
        )
        # Slow-bounded delivery: queue fills again; advancing the injected
        # clock beyond the latency limit expires stale queued frames on poll.
        self._tick_auto(runtime, clock, 4)
        self.assertEqual(runtime.pcm_pending_chunks, 4)
        with runtime._cond:
            # Hold the runtime lock so the worker cannot render while the
            # injected clock advances; poll is re-entrant under RLock.
            clock.advance_ms(50)
            expired_frames = consumer.poll(timeout_ms=0, max_items=16)
        self.assertEqual(expired_frames, [])
        diag_exp = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(
            diag_exp["pcm"]["counters"]["chunks_dropped_expired"], 4
        )
        self.assertTrue(
            diag_exp["pcm"]["conservation"]["frames_balanced"]
        )
        # Let the worker observe the clock jump/resync, then a normal tick
        # delivers a new frame with accumulated drop gap.
        time.sleep(0.03)
        self._tick_auto(runtime, clock, 1)
        recovered = consumer.poll(timeout_ms=0, max_items=4)
        self.assertGreaterEqual(len(recovered), 1)
        self.assertTrue(recovered[0].discontinuity)
        self.assertGreater(recovered[0].dropped_before_chunks, 0)
        runtime.close(timeout_ms=5000)

        # No consumer at all: bounded memory, observable drops, close clears.
        clock2 = _FakeClock(6500.0)
        _pool2, _device2, no_consumer = self._make(
            auto_pcm_output=True,
            max_pcm_pending=4,
            monotonic_fn=clock2,
        )
        no_consumer.start(timeout_ms=5000)
        self._wait_running(no_consumer)
        # Explicit host input lets V11's startup fill pass so idle ticks
        # actually render synchronized silence PCM (runtime never fakes input).
        no_consumer.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(no_consumer, clock2, 20)
        d = no_consumer.diagnostics(timeout_ms=2000)["pcm"]
        self.assertFalse(d["consumer"]["active"])
        self.assertEqual(d["queue"]["current_chunks"], 4)
        self.assertEqual(d["queue"]["peak_chunks"], 4)
        self.assertEqual(d["counters"]["chunks_dropped_overflow"], 16)
        self.assertTrue(d["conservation"]["frames_balanced"])
        self.assertTrue(no_consumer.close(timeout_ms=5000)["cleanup_ok"])
        final_d = no_consumer.diagnostics()["pcm"]
        self.assertEqual(final_d["queue"]["current_chunks"], 0)
        self.assertEqual(final_d["counters"]["frames_dropped"], 20 * 240)
        self.assertTrue(final_d["conservation"]["frames_balanced"])
        with self.assertRaises(VoiceRuntimeError) as ctx:
            no_consumer.acquire_pcm_consumer()
        self.assertEqual(ctx.exception.code, "runtime_closed")

    def test_clear_on_cancel_interrupt_voice_disable_and_revoke(self) -> None:
        # Cancel clears queued PCM and preserves exactly one critical receipt.
        clock = _FakeClock(7000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            max_pcm_pending=16,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = self._start_playback(runtime, "t-cancel")
        self._tick_auto(runtime, clock, 4)
        first = consumer.poll(timeout_ms=0, max_items=1)
        self.assertEqual(len(first), 1)
        old_seq = first[0].seq
        self.assertGreater(runtime.pcm_pending_chunks, 0)
        self.assertTrue(
            runtime.cancel_playback(
                reason="v17_cancel", timeout_ms=3000
            )
        )
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=4), [])
        cancel_items = self._poll_output_until(
            runtime,
            lambda items: any(
                r.get("reason") == "v17_cancel"
                for r in self._flatten_receipts(items)
            ),
        )
        cancel_receipts = [
            r
            for r in self._flatten_receipts(cancel_items)
            if r.get("reason") == "v17_cancel"
        ]
        self.assertEqual(len(cancel_receipts), 1)
        self.assertEqual(cancel_receipts[0]["state"], "cancelled")
        self.assertEqual(
            cancel_receipts[0]["playback_id"], handle.playback_id
        )
        self.assertGreater(
            int(cancel_receipts[0]["consumed_frames"]), 0
        )
        diag = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertGreaterEqual(diag["counters"]["cleared_chunks"], 1)
        self.assertGreaterEqual(diag["counters"]["chunks_dropped_stale"], 1)
        self.assertTrue(diag["conservation"]["frames_balanced"])
        # New playback starts cleanly with new identity and no old PCM.
        new_handle = self._start_playback(runtime, "t-after-cancel")
        self._tick_auto(runtime, clock, 2)
        after = consumer.poll(timeout_ms=0, max_items=8)
        self.assertTrue(after)
        for frame in after:
            self.assertGreater(frame.seq, old_seq)
            self.assertNotEqual(frame.playback_id, handle.playback_id)
            self.assertEqual(frame.playback_id, new_handle.playback_id)
            self.assertEqual(frame.generation, new_handle.generation)
        first_after = after[0]
        self.assertTrue(
            first_after.discontinuity
            or first_after.dropped_before_chunks > 0
            or first_after.seq != old_seq + 1
        )
        self.assertTrue(
            runtime.interrupt_playback(
                reason="v17_interrupt", timeout_ms=3000
            )
        )
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=4), [])
        interrupts = [
            r
            for r in self._flatten_receipts(
                runtime.poll_output(timeout_ms=0, max_items=64)
            )
            if r.get("reason") == "v17_interrupt"
        ]
        self.assertEqual(len(interrupts), 1)
        self.assertEqual(interrupts[0]["state"], "interrupted")
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

        # Voice disable clears queued PCM, cancels active playback with one
        # critical receipt, suspends auto, and resume has no old PCM.
        clock2 = _FakeClock(7500.0)
        _pool2, _device2, disabled = self._make(
            auto_pcm_output=True,
            max_pcm_pending=16,
            monotonic_fn=clock2,
        )
        consumer2 = disabled.acquire_pcm_consumer()
        disabled.start(timeout_ms=5000)
        self._wait_running(disabled)
        disabled.diagnostics(timeout_ms=2000)
        d_handle = self._start_playback(disabled, "t-voice-disable")
        self._tick_auto(disabled, clock2, 3)
        self.assertGreater(disabled.pcm_pending_chunks, 0)
        disabled.set_voice_enabled(False, timeout_ms=3000)
        self.assertEqual(disabled.pcm_pending_chunks, 0)
        self.assertEqual(consumer2.poll(timeout_ms=0, max_items=8), [])
        voice_items = disabled.poll_output(timeout_ms=0, max_items=64)
        voice_receipts = self._flatten_receipts(voice_items)
        self.assertEqual(len(voice_receipts), 1)
        self.assertEqual(voice_receipts[0]["state"], "cancelled")
        self.assertEqual(voice_receipts[0]["reason"], "voice_disabled")
        self.assertEqual(
            voice_receipts[0]["playback_id"], d_handle.playback_id
        )
        self.assertFalse(
            any(item.get("kind") == "advance" for item in voice_items)
        )
        clock2.advance_ms(10)
        self.assertTrue(
            self._wait_until(
                lambda: disabled.auto_state == "suspended", 1.0
            )
        )
        disabled.set_voice_enabled(True, timeout_ms=3000)
        # Voice disable cleared buffered input through the existing V11/V13
        # path; host must supply new input explicitly (runtime never fakes
        # input) before the next rendered tick.
        disabled.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        disabled.resume_auto()
        self._tick_auto(disabled, clock2, 1)
        resumed_frames = consumer2.poll(timeout_ms=0, max_items=4)
        self.assertEqual(len(resumed_frames), 1)
        self.assertEqual(resumed_frames[0].source_frames, 0)
        self.assertTrue(resumed_frames[0].discontinuity)
        self.assertEqual(resumed_frames[0].pcm, b"\x00" * 480)
        self.assertTrue(disabled.close(timeout_ms=5000)["cleanup_ok"])

        # Revoke clears queued PCM, releases single consumer and preserves
        # critical receipt through final diagnostics/output.
        clock3 = _FakeClock(8000.0)
        _pool3, _device3, revoked = self._make(
            auto_pcm_output=True,
            max_pcm_pending=16,
            monotonic_fn=clock3,
        )
        consumer3 = revoked.acquire_pcm_consumer()
        revoked.start(timeout_ms=5000)
        self._wait_running(revoked)
        revoked.diagnostics(timeout_ms=2000)
        r_handle = self._start_playback(revoked, "t-revoke")
        self._tick_auto(revoked, clock3, 3)
        old_frames = consumer3.poll(timeout_ms=0, max_items=1)
        self.assertEqual(len(old_frames), 1)
        self.assertGreater(revoked.pcm_pending_chunks, 0)
        revoke_result = revoked.revoke(
            reason="v17_revoke", timeout_ms=3000
        )
        self.assertEqual(revoke_result["state"], "revoked")
        self.assertEqual(revoked.pcm_pending_chunks, 0)
        self.assertFalse(consumer3.active)
        with self.assertRaises(VoiceRuntimeError) as rctx:
            consumer3.poll(timeout_ms=0)
        self.assertEqual(
            rctx.exception.code, "runtime_pcm_consumer_released"
        )
        revoke_items = revoked.poll_output(timeout_ms=0, max_items=64)
        revoke_receipts = self._flatten_receipts(revoke_items)
        matched = [
            r
            for r in revoke_receipts
            if r.get("playback_id") == r_handle.playback_id
            and r.get("state") == "cancelled"
        ]
        self.assertTrue(matched)
        self.assertGreater(int(matched[0]["consumed_frames"]), 0)
        final = revoked.diagnostics()["pcm"]
        self.assertEqual(final["queue"]["current_chunks"], 0)
        self.assertGreaterEqual(final["counters"]["cleared_chunks"], 1)
        self.assertTrue(final["conservation"]["frames_balanced"])
        self.assertTrue(final["conservation"]["source_frames_balanced"])
        self.assertTrue(revoked.close(timeout_ms=5000)["cleanup_ok"])

    def test_exception_after_actual_render_cleans_pcm_and_resume_is_clean(
        self,
    ) -> None:
        clock = _FakeClock(9000.0)
        _pool, device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=16,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = self._start_playback(runtime, "t-exception")
        self._tick_auto(runtime, clock, 3)
        # Queue has unconsumed old PCM; next tick actually renders a frame
        # then raises so both queued old frames and the partially captured
        # rendered frame must be discarded, never delivered or fabricated.
        original_advance = device.advance_output
        fired = {"done": False}

        def flaky_advance(ms: object, **kwargs: object) -> object:
            if not fired["done"] and runtime._counters[
                "auto_ticks_executed"
            ] >= 3:
                fired["done"] = True
                original_advance(ms, **kwargs)  # type: ignore[arg-type]
                raise RuntimeError("v17_forced_after_render")
            return original_advance(ms, **kwargs)  # type: ignore[arg-type]

        device.advance_output = flaky_advance  # type: ignore[method-assign]
        try:
            clock.advance_ms(10)
            self.assertTrue(
                self._wait_until(
                    lambda: fired["done"]
                    and runtime.auto_state == "suspended",
                    2.0,
                )
            )
        finally:
            device.advance_output = original_advance  # type: ignore[method-assign]
        self.assertTrue(fired["done"])
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=8), [])
        items = self._poll_output_until(
            runtime,
            lambda collected: any(
                r.get("playback_id") == handle.playback_id
                for r in self._flatten_receipts(collected)
            ),
        )
        receipts = self._flatten_receipts(items)
        matched = [
            r
            for r in receipts
            if r.get("playback_id") == handle.playback_id
        ]
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["state"], "cancelled")
        self.assertTrue(
            str(matched[0]["reason"]).startswith("auto_fault_")
        )
        self.assertGreater(int(matched[0]["consumed_frames"]), 0)
        diag = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertEqual(diag["queue"]["current_chunks"], 0)
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped_capture"], 1
        )
        self.assertGreaterEqual(diag["counters"]["cleared_chunks"], 1)
        self.assertEqual(diag["counters"]["observer_errors"], 0)
        self.assertTrue(diag["conservation"]["frames_balanced"])
        self.assertTrue(diag["conservation"]["source_frames_balanced"])
        self.assertTrue(diag["conservation"]["silence_frames_balanced"])
        self.assertGreaterEqual(
            diag["conservation"]["dropped_frames"],
            3 * 240 + 240,
        )
        self.assertEqual(runtime.resume_auto()["state"], "running")
        self._tick_auto(runtime, clock, 2)
        resumed = consumer.poll(timeout_ms=0, max_items=8)
        self.assertTrue(resumed)
        # No old active-source bytes leak into resumed idle output.
        self.assertEqual(resumed[0].pcm, b"\x00" * 480)
        self.assertEqual(resumed[0].source_frames, 0)
        self.assertTrue(
            resumed[0].discontinuity
            or resumed[0].dropped_before_chunks > 0
        )
        final = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertTrue(final["conservation"]["frames_balanced"])
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])


    def test_vad_barge_interrupt_clears_old_queued_pcm_and_links_receipt(
        self,
    ) -> None:
        from test_voice_session import utterance_pcm

        clock = _FakeClock(10500.0)
        options = _options()
        options.update(
            {
                "barge_in_enabled": True,
                "echo_enabled": True,
                "startup_fill_samples": 160,
                "max_queue_samples": 6000,
                "max_events": 256,
            }
        )
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=16,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            monotonic_fn=clock,
            options=options,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = runtime.start_text_turn(
            "v17-vad", arm_barge_in=True, timeout_ms=3000
        )
        runtime.append_text_segment(
            "SYNTH_V17_VAD", "seg-vad", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 160, timeout_ms=3000)
        self._tick_auto(runtime, clock, 2)
        self.assertGreater(runtime.current_mouth, 0.0)
        first = consumer.poll(timeout_ms=0, max_items=1)
        self.assertEqual(len(first), 1)
        old_seq = first[0].seq
        old_pending = runtime.pcm_pending_chunks
        self.assertGreater(old_pending, 0)
        runtime.push_input(utterance_pcm(), timeout_ms=3000)
        items: List[Dict[str, object]] = []
        for _ in range(20):
            self._tick_auto(runtime, clock, 1)
            items.extend(runtime.poll_output(timeout_ms=0, max_items=64))
            if runtime.current_handle is None:
                break
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        barge_receipts = [
            r
            for r in self._flatten_receipts(items)
            if r.get("reason") == "barge_in"
        ]
        self.assertEqual(len(barge_receipts), 1)
        barge = barge_receipts[0]
        self.assertEqual(barge["state"], "interrupted")
        self.assertEqual(barge["playback_id"], handle.playback_id)
        self.assertGreater(int(barge["consumed_frames"]), 0)
        critical_barge = [
            item
            for item in items
            if item.get("critical")
            and any(
                r.get("reason") == "barge_in"
                for r in item.get("terminal_receipts", [])
            )
        ]
        self.assertEqual(len(critical_barge), 1)
        # Requirement: the barge tick's captured batch is discarded too, so
        # immediately after the barge tick no old/current PCM is deliverable.
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=8), [])
        diag = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertGreaterEqual(
            diag["counters"]["cleared_chunks"], old_pending
        )
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped_stale"], old_pending
        )
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped_capture"], 1
        )
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped"], old_pending + 1
        )
        self.assertTrue(diag["conservation"]["frames_balanced"])
        self.assertTrue(diag["conservation"]["chunks_balanced"])
        # Next post-barge tick renders new silence only; no old active bytes;
        # accumulated dropped count includes old queue + barge captured batch.
        self._tick_auto(runtime, clock, 1)
        frames = consumer.poll(timeout_ms=0, max_items=8)
        self.assertEqual(len(frames), 1)
        self.assertTrue(frames[0].discontinuity)
        self.assertGreaterEqual(
            frames[0].dropped_before_chunks, old_pending + 1
        )
        self.assertEqual(frames[0].source_frames, 0)
        self.assertEqual(frames[0].pcm, b"\x00" * 480)
        self.assertFalse(frames[0].terminal)
        self.assertGreater(frames[0].seq, old_seq + old_pending)
        later_items = runtime.poll_output(timeout_ms=0, max_items=64)
        all_receipts = self._flatten_receipts(items + later_items)
        self.assertEqual(
            sum(
                1
                for r in all_receipts
                if r.get("reason") == "barge_in"
                and r.get("playback_id") == handle.playback_id
            ),
            1,
        )
        final = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertTrue(final["conservation"]["frames_balanced"])
        self.assertTrue(final["conservation"]["source_frames_balanced"])
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_direct_start_text_turn_replacement_clears_old_pcm_and_receipt_immediate_unique(
        self,
    ) -> None:
        clock = _FakeClock(12000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=16,
            max_output_pending=64,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        old_handle = self._start_playback(runtime, "v17-reuse-turn")
        self._tick_auto(runtime, clock, 3)
        old_first = consumer.poll(timeout_ms=0, max_items=1)
        self.assertEqual(len(old_first), 1)
        old_seq = old_first[0].seq
        old_pending = runtime.pcm_pending_chunks
        self.assertGreater(old_pending, 0)
        # Direct start_text_turn while old turn is still actively playing,
        # reusing the same business turn_id.
        new_handle = runtime.start_text_turn(
            "v17-reuse-turn", timeout_ms=3000
        )
        self.assertNotEqual(new_handle.playback_id, old_handle.playback_id)
        self.assertEqual(new_handle.turn_id, old_handle.turn_id)
        immediate = runtime.poll_output(timeout_ms=0, max_items=128)
        old_receipts = [
            r
            for r in self._flatten_receipts(immediate)
            if r.get("playback_id") == old_handle.playback_id
            and r.get("state") == "interrupted"
        ]
        self.assertEqual(len(old_receipts), 1)
        self.assertEqual(old_receipts[0]["reason"], "superseded")
        critical = [
            item
            for item in immediate
            if item.get("critical")
            and item.get("kind") == "terminal"
            and any(
                r.get("playback_id") == old_handle.playback_id
                and r.get("reason") == "superseded"
                for r in item.get("terminal_receipts", [])
            )
        ]
        self.assertEqual(len(critical), 1)
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=8), [])
        diag_rep = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertGreaterEqual(
            diag_rep["counters"]["cleared_chunks"], old_pending
        )
        self.assertGreaterEqual(
            diag_rep["counters"]["chunks_dropped_stale"], old_pending
        )
        self.assertTrue(diag_rep["conservation"]["frames_balanced"])
        # New turn on same turn_id produces new playback_id frames; old PCM
        # is not delivered; first new frame carries drop/discontinuity gap.
        runtime.append_text_segment(
            "SYNTH_V17_REPLACE", "seg-new", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime, clock, 3)
        new_pending = runtime.pcm_pending_chunks
        self.assertGreater(new_pending, 0)
        # Old handle controls must not affect the new playback or new PCM.
        self.assertFalse(
            runtime.cancel_playback(
                reason="old_handle", handle=old_handle, timeout_ms=3000
            )
        )
        self.assertFalse(
            runtime.interrupt_playback(
                reason="old_handle", handle=old_handle, timeout_ms=3000
            )
        )
        self.assertEqual(runtime.pcm_pending_chunks, new_pending)
        self.assertIsNotNone(runtime.current_handle)
        self.assertEqual(
            runtime.current_handle.playback_id, new_handle.playback_id
        )
        later = runtime.poll_output(timeout_ms=0, max_items=128)
        all_items = immediate + later
        all_old = [
            r
            for r in self._flatten_receipts(all_items)
            if r.get("playback_id") == old_handle.playback_id
        ]
        self.assertEqual(len(all_old), 1)
        frames = consumer.poll(timeout_ms=0, max_items=32)
        self.assertGreaterEqual(len(frames), 3)
        self.assertEqual(frames[0].seq, old_seq + old_pending + 1)
        self.assertTrue(frames[0].discontinuity)
        self.assertEqual(frames[0].dropped_before_chunks, old_pending)
        for frame in frames:
            self.assertEqual(frame.generation, new_handle.generation)
            self.assertEqual(frame.playback_id, new_handle.playback_id)
            self.assertEqual(frame.turn_id, new_handle.turn_id)
            self.assertNotEqual(frame.playback_id, old_handle.playback_id)
        self.assertTrue(any(f.source_frames > 0 for f in frames))
        self.assertEqual(frames[-1].terminal_output_seq is None, True)
        self._tick_auto(runtime, clock, 2)
        more = runtime.poll_output(timeout_ms=0, max_items=128)
        final_receipts = self._flatten_receipts(all_items + more)
        self.assertEqual(
            sum(
                1
                for r in final_receipts
                if r.get("playback_id") == old_handle.playback_id
                and r.get("reason") == "superseded"
            ),
            1,
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_non_tick_failed_playback_clears_old_pcm_and_preserves_failed_receipt(
        self,
    ) -> None:
        clock = _FakeClock(12500.0)
        pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=16,
            max_output_pending=64,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = runtime.start_text_turn("v17-fail", timeout_ms=3000)
        runtime.append_text_segment(
            "SYNTH_V17_FAIL_OLD", "seg-1", timeout_ms=3000
        )
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime, clock, 3)
        old_pending = runtime.pcm_pending_chunks
        self.assertGreater(old_pending, 0)
        transport = pool.tts[-1]

        def fail_append(*_args: object, **_kwargs: object) -> None:
            raise RuntimeError("synthetic_v17_tts_append_failure")

        transport.append_segment = fail_append  # type: ignore[method-assign]
        with self.assertRaises(Exception):
            runtime.append_text_segment(
                "SYNTH_V17_FAIL_NEW", "seg-2", timeout_ms=3000
            )
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=8), [])
        failed_items = runtime.poll_output(timeout_ms=0, max_items=128)
        failed = [
            r
            for r in self._flatten_receipts(failed_items)
            if r.get("playback_id") == handle.playback_id
            and r.get("state") == "failed"
        ]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["reason"], "transport_append_failed")
        critical = [
            item
            for item in failed_items
            if item.get("critical")
            and item.get("kind") == "terminal"
            and any(
                r.get("playback_id") == handle.playback_id
                and r.get("state") == "failed"
                for r in item.get("terminal_receipts", [])
            )
        ]
        self.assertEqual(len(critical), 1)
        diag = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertEqual(diag["queue"]["current_chunks"], 0)
        self.assertGreaterEqual(
            diag["counters"]["cleared_chunks"], old_pending
        )
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped_stale"], old_pending
        )
        self.assertTrue(diag["conservation"]["frames_balanced"])
        self.assertTrue(diag["conservation"]["source_frames_balanced"])
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_long_tick_vad_barge_discards_whole_captured_batch_no_delivery(
        self,
    ) -> None:
        from test_voice_session import utterance_pcm

        clock = _FakeClock(13000.0)
        options = _options()
        options.update(
            {
                "barge_in_enabled": True,
                "echo_enabled": True,
                "startup_fill_samples": 160,
                "max_queue_samples": 6000,
                "max_events": 256,
            }
        )
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=20,
            max_pcm_pending=32,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            monotonic_fn=clock,
            options=options,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = runtime.start_text_turn(
            "v17-vad-long", arm_barge_in=True, timeout_ms=3000
        )
        runtime.append_text_segment(
            "SYNTH_V17_VAD_LONG", "seg-vad", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 160, timeout_ms=3000)
        self._tick_auto_ms(runtime, clock, 20, 2)
        self.assertGreater(runtime.current_mouth, 0.0)
        old_pending = runtime.pcm_pending_chunks
        self.assertGreater(old_pending, 0)
        runtime.push_input(utterance_pcm(), timeout_ms=3000)
        items: List[Dict[str, object]] = []
        for _ in range(20):
            self._tick_auto_ms(runtime, clock, 20, 1)
            items.extend(runtime.poll_output(timeout_ms=0, max_items=64))
            if runtime.current_handle is None:
                break
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        barge_receipts = [
            r
            for r in self._flatten_receipts(items)
            if r.get("reason") == "barge_in"
        ]
        self.assertEqual(len(barge_receipts), 1)
        self.assertEqual(barge_receipts[0]["state"], "interrupted")
        self.assertEqual(barge_receipts[0]["playback_id"], handle.playback_id)
        critical = [
            item
            for item in items
            if item.get("critical")
            and any(
                r.get("reason") == "barge_in"
                for r in item.get("terminal_receipts", [])
            )
        ]
        self.assertEqual(len(critical), 1)
        # Long tick captured both 10 ms frames; batch must be discarded with
        # old queue, not delivered, and accounted in conservation/drops.
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=8), [])
        diag = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped_stale"], old_pending
        )
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped_capture"], 2
        )
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped"], old_pending + 2
        )
        self.assertGreaterEqual(
            diag["counters"]["cleared_chunks"], old_pending
        )
        self.assertTrue(diag["conservation"]["frames_balanced"])
        self.assertTrue(diag["conservation"]["source_frames_balanced"])
        self.assertTrue(diag["conservation"]["silence_frames_balanced"])
        self.assertTrue(diag["conservation"]["chunks_balanced"])
        # Next 20 ms tick renders two new silence frames only (V11 remains
        # started after barge), both zero and marked discontinuous.
        self._tick_auto_ms(runtime, clock, 20, 1)
        frames = consumer.poll(timeout_ms=0, max_items=8)
        self.assertGreaterEqual(len(frames), 1)
        self.assertTrue(frames[0].discontinuity)
        self.assertGreaterEqual(
            frames[0].dropped_before_chunks, old_pending + 2
        )
        for frame in frames:
            self.assertEqual(frame.source_frames, 0)
            self.assertEqual(frame.pcm, b"\x00" * 480)
            self.assertFalse(frame.terminal)
        final = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertTrue(final["conservation"]["frames_balanced"])
        self.assertTrue(final["conservation"]["source_frames_balanced"])
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_long_tick_natural_completion_preserves_tail_and_terminal_frames(
        self,
    ) -> None:
        clock = _FakeClock(13500.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=20,
            max_pcm_pending=32,
            max_output_pending=64,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = self._start_playback(runtime, "v17-long-complete")
        items: List[Dict[str, object]] = []
        for _ in range(12):
            self._tick_auto_ms(runtime, clock, 20, 1)
            items.extend(runtime.poll_output(timeout_ms=0, max_items=64))
            if any(
                r.get("turn_id") == handle.turn_id
                and r.get("state") == "completed"
                for r in self._flatten_receipts(items)
            ):
                break
        completed = [
            r
            for r in self._flatten_receipts(items)
            if r.get("turn_id") == handle.turn_id
            and r.get("state") == "completed"
        ]
        self.assertEqual(len(completed), 1)
        receipt = completed[0]
        self.assertEqual(int(receipt["consumed_frames"]), 2400)
        self.assertGreater(runtime.pcm_pending_chunks, 0)
        diag_before = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertEqual(diag_before["counters"]["chunks_dropped"], 0)
        frames = consumer.poll(timeout_ms=0, max_items=64)
        self.assertGreaterEqual(len(frames), 10)
        total_source = sum(
            f.source_frames
            for f in frames
            if f.playback_id == handle.playback_id
        )
        self.assertEqual(total_source, 2400)
        terminal_frames = [f for f in frames if f.terminal]
        self.assertGreaterEqual(len(terminal_frames), 1)
        terminal_items = [
            item
            for item in items
            if item.get("kind") == "terminal"
            and item.get("critical")
        ]
        terminal_by_seq = {
            int(item["seq"]): item for item in terminal_items
        }
        for frame in terminal_frames:
            self.assertIsNotNone(frame.terminal_output_seq)
            linked = terminal_by_seq[frame.terminal_output_seq]
            self.assertTrue(
                any(
                    r.get("playback_id") == handle.playback_id
                    and r.get("state") == "completed"
                    for r in linked["terminal_receipts"]
                )
            )
        for left, right in zip(frames, frames[1:]):
            self.assertEqual(
                left.sample_time_after, right.sample_time_before
            )
        final = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertEqual(final["counters"]["chunks_dropped"], 0)
        self.assertTrue(final["conservation"]["frames_balanced"])
        self.assertTrue(final["conservation"]["source_frames_balanced"])
        self.assertTrue(final["conservation"]["silence_frames_balanced"])
        self.assertEqual(final["queue"]["current_chunks"], 0)
        later = runtime.poll_output(timeout_ms=0, max_items=64)
        self.assertEqual(
            sum(
                1
                for r in self._flatten_receipts(items + later)
                if r.get("playback_id") == handle.playback_id
            ),
            1,
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_pcm_consumer_original_object_identity_and_close_before_start(
        self,
    ) -> None:
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            max_pcm_pending=8,
            monotonic_fn=_FakeClock(14000.0),
        )
        real = runtime.acquire_pcm_consumer()
        self.assertTrue(real.active)
        fake_token = RuntimePcmConsumer(runtime, 1)
        fake_none_token = RuntimePcmConsumer(runtime, None)
        fake_no_runtime = RuntimePcmConsumer(None, None)
        for fake in (fake_token, fake_none_token):
            self.assertFalse(fake.active)
            with self.assertRaises(VoiceRuntimeError) as ctx:
                fake.poll(timeout_ms=0)
            self.assertEqual(
                ctx.exception.code, "runtime_pcm_consumer_released"
            )
            fake.release()
            self.assertTrue(real.active)
            self.assertTrue(runtime.pcm_consumer_active)
        self.assertFalse(fake_no_runtime.active)
        with self.assertRaises(VoiceRuntimeError) as ctx_none:
            fake_no_runtime.poll(timeout_ms=0)
        self.assertEqual(
            ctx_none.exception.code, "runtime_pcm_consumer_released"
        )
        fake_no_runtime.release()
        clone = copy.copy(real)
        self.assertIsNot(clone, real)
        self.assertFalse(clone.active)
        with self.assertRaises(VoiceRuntimeError) as ctx_clone:
            clone.poll(timeout_ms=0)
        self.assertEqual(
            ctx_clone.exception.code, "runtime_pcm_consumer_released"
        )
        clone.release()
        self.assertTrue(real.active)
        # Cross-runtime handle must be rejected and must not affect owner.
        _pool2, _device2, runtime2 = self._make(
            auto_pcm_output=True,
            max_pcm_pending=8,
            monotonic_fn=_FakeClock(14100.0),
        )
        cross = RuntimePcmConsumer(runtime2, real._token)
        self.assertFalse(cross.active)
        with self.assertRaises(VoiceRuntimeError) as ctx_cross:
            cross.poll(timeout_ms=0)
        self.assertEqual(
            ctx_cross.exception.code, "runtime_pcm_consumer_released"
        )
        cross.release()
        self.assertTrue(real.active)
        # Close before start must release an acquired consumer too.
        self.assertEqual(runtime.state, "created")
        closed = runtime.close(timeout_ms=1000)
        self.assertTrue(closed["closed"])
        self.assertFalse(real.active)
        with self.assertRaises(VoiceRuntimeError) as ctx_closed:
            real.poll(timeout_ms=0)
        self.assertEqual(
            ctx_closed.exception.code, "runtime_pcm_consumer_released"
        )
        diag = runtime.diagnostics()
        self.assertFalse(diag["pcm"]["consumer"]["active"])
        self.assertGreaterEqual(
            diag["pcm"]["consumer"]["releases_total"], 1
        )
        self.assertEqual(diag["pcm"]["queue"]["current_chunks"], 0)
        # Reacquire/release identity: old handle release cannot affect new.
        _pool3, _device3, runtime3 = self._make(
            auto_pcm_output=True,
            max_pcm_pending=8,
            monotonic_fn=_FakeClock(14200.0),
        )
        first_owner = runtime3.acquire_pcm_consumer()
        first_owner.release()
        second_owner = runtime3.acquire_pcm_consumer()
        self.assertTrue(second_owner.active)
        first_owner.release()
        self.assertTrue(second_owner.active)
        with self.assertRaises(VoiceRuntimeError):
            first_owner.poll(timeout_ms=0)
        second_owner.release()
        self.assertFalse(second_owner.active)

    def test_auto_pcm_observer_exclusive_claim_no_overwrite_or_foreign_detach(
        self,
    ) -> None:
        # Host observer already installed on an adopted running device:
        # runtime start must fail explicitly and never overwrite/detach it.
        pool = _TransportPool(options=_options(), segment_ms=100)
        device = pool.device(
            device_id="v17-claim-host-device",
            session_id="v17-claim-host-session",
            scope_id="v17-claim-host-scope",
        )
        host_frames: List[bytes] = []

        def host_observer(meta: Dict[str, object]) -> None:
            pcm = meta.get("pcm")
            if isinstance(pcm, bytes):
                host_frames.append(pcm)

        device.set_rendered_pcm_observer(host_observer)
        device.start()
        token = device.token
        host_handle = device.start_text_turn(
            "v17-host-turn", token=token
        )
        device.append_text_segment(
            "SYNTH_V17_HOST", "seg-host", handle=host_handle
        )
        device.end_text_input(handle=host_handle)
        device.push_input(b"\x00\x00" * 320, token=token)
        device.advance_output(10, token=token)
        self.assertEqual(len(host_frames), 1)
        runtime = DeviceVoiceRuntime(
            device,
            auto_advance=True,
            auto_pcm_output=True,
            idle_poll_ms=1,
        )
        self.addCleanup(
            lambda: runtime.close(timeout_ms=1000)
            if not runtime.closed
            else None
        )
        with self.assertRaises(VoiceRuntimeError) as ctx:
            runtime.start(timeout_ms=2000)
        self.assertEqual(
            ctx.exception.code, "runtime_pcm_observer_owned"
        )
        self.assertEqual(runtime.state, "failed")
        self.assertEqual(device.state, "running")
        self.assertTrue(
            device.diagnostics()["rendered_pcm_observer_installed"]
        )
        device.advance_output(10, token=token)
        self.assertEqual(len(host_frames), 2)
        runtime.close(timeout_ms=1000)
        self.assertEqual(device.state, "running")
        self.assertTrue(
            device.diagnostics()["rendered_pcm_observer_installed"]
        )
        device.advance_output(10, token=token)
        self.assertEqual(len(host_frames), 3)
        device.close()

        # Active runtime claim blocks host setter AND host clear; runtime
        # still captures actual PCM; close releases only its own claim.
        clock = _FakeClock(15000.0)
        _pool2, device2, runtime2 = self._make(
            auto_pcm_output=True,
            max_pcm_pending=16,
            monotonic_fn=clock,
        )
        consumer2 = runtime2.acquire_pcm_consumer()
        runtime2.start(timeout_ms=5000)
        self._wait_running(runtime2)
        host2_frames: List[bytes] = []

        def host2_observer(meta: Dict[str, object]) -> None:
            pcm = meta.get("pcm")
            if isinstance(pcm, bytes):
                host2_frames.append(pcm)

        for attempted in (host2_observer, None):
            with self.assertRaises(DeviceVoiceError) as host_ctx:
                device2.set_rendered_pcm_observer(attempted)
            self.assertEqual(host_ctx.exception.code, "pcm_observer_owned")
        self._start_playback(runtime2, "v17-claim-runtime")
        self._tick_auto(runtime2, clock, 1)
        frames = consumer2.poll(timeout_ms=0, max_items=4)
        self.assertEqual(len(frames), 1)
        self.assertEqual(host2_frames, [])
        runtime2.close(timeout_ms=5000)
        self.assertFalse(
            device2.diagnostics()["rendered_pcm_observer_installed"]
        )

        # Foreign/stale claim cannot detach a current claim or host observer.
        pool3 = _TransportPool(options=_options(), segment_ms=100)
        device3 = pool3.device(
            device_id="v17-claim-direct-device",
            session_id="v17-claim-direct-session",
            scope_id="v17-claim-direct-scope",
        )
        device3.start()
        claim = device3.claim_rendered_pcm_observer(lambda meta: None)
        self.assertFalse(device3.release_rendered_pcm_observer(object()))
        self.assertFalse(device3.release_rendered_pcm_observer(None))
        self.assertTrue(
            device3.diagnostics()["rendered_pcm_observer_installed"]
        )
        self.assertTrue(device3.release_rendered_pcm_observer(claim))
        self.assertFalse(
            device3.diagnostics()["rendered_pcm_observer_installed"]
        )
        host3_frames: List[bytes] = []
        device3.set_rendered_pcm_observer(
            lambda meta: host3_frames.append(meta["pcm"])  # type: ignore[arg-type]
        )
        self.assertFalse(device3.release_rendered_pcm_observer(claim))
        self.assertTrue(
            device3.diagnostics()["rendered_pcm_observer_installed"]
        )
        device3.close()

    def test_poll_clock_read_error_drops_queued_pcm_without_stale_delivery(
        self,
    ) -> None:
        clock = _FakeClock(16000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=16,
            max_pcm_latency_ms=40,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime, clock, 4)
        old_pending = runtime.pcm_pending_chunks
        self.assertGreater(old_pending, 0)
        with runtime._cond:
            # Hold runtime lock so worker cannot concurrently fault while we
            # inject a monotonic read failure on the consumer poll path.
            clock.set_error(RuntimeError("v17_clock_read_failure"))
            frames = consumer.poll(timeout_ms=0, max_items=16)
            clocks_off = True
            clock.set_error(None)
        self.assertTrue(clocks_off)
        self.assertEqual(frames, [])
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        diag = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertEqual(diag["queue"]["current_chunks"], 0)
        self.assertGreaterEqual(diag["counters"]["clock_read_errors"], 1)
        self.assertGreaterEqual(
            diag["counters"]["chunks_dropped_expired"], old_pending
        )
        self.assertTrue(diag["conservation"]["frames_balanced"])
        self.assertTrue(diag["conservation"]["source_frames_balanced"])
        # Next valid clock tick delivers only a fresh frame with drop gap.
        self._tick_auto(runtime, clock, 1)
        fresh = consumer.poll(timeout_ms=0, max_items=4)
        self.assertEqual(len(fresh), 1)
        self.assertTrue(fresh[0].discontinuity)
        self.assertGreaterEqual(
            fresh[0].dropped_before_chunks, old_pending
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_v10_default_observer_none_no_metadata_or_lip_read_and_step_drain_shared(
        self,
    ) -> None:
        from test_duplex_voice import _SILENCE, _make_session

        lip_reads = {"count": 0}

        def fail_lip(_self: object) -> float:
            lip_reads["count"] += 1
            raise AssertionError("v10_default_observed_lip_read")

        session, _asr, _tts = _make_session(
            echo_enabled=False,
            barge_in_enabled=False,
        )
        try:
            with patch.object(
                DuplexVoiceSession, "current_mouth", property(fail_lip)
            ):
                session.step(_SILENCE)
                session.step(_SILENCE)
                session.finish_input()
                session.drain(10)
            self.assertEqual(lip_reads["count"], 0)
            diag = session.duplex_diagnostics()
            self.assertEqual(diag["steps_completed"], 2)
            self.assertEqual(diag["drain_ticks_completed"], 1)
            self.assertEqual(diag["rendered_pcm_observer_errors"], 0)
        finally:
            session.close()

        received: List[Dict[str, object]] = []
        session2, _asr2, _tts2 = _make_session(
            echo_enabled=False,
            barge_in_enabled=False,
        )
        session2.set_rendered_pcm_observer(
            lambda meta: received.append(dict(meta))
        )
        try:
            session2.step(_SILENCE)
            session2.finish_input()
            session2.drain(10)
        finally:
            session2.close()
        self.assertEqual(len(received), 2)
        self.assertEqual(
            [meta["kind"] for meta in received], ["step", "drain"]
        )
        for meta in received:
            self.assertEqual(meta["frames"], 240)
            self.assertEqual(len(meta["pcm"]), 480)  # type: ignore[arg-type]
            self.assertIn("lip_value", meta)
            self.assertIn("sample_time_before", meta)
            self.assertEqual(meta["render_backend"], "python_silent")

    def test_native_synthetic_route_notification_clears_old_pcm_and_new_generation(
        self,
    ) -> None:
        clock = _FakeClock(10000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_pcm_pending=16,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        old_handle = self._start_playback(runtime, "t-route-old")
        self._tick_auto(runtime, clock, 3)
        first = consumer.poll(timeout_ms=0, max_items=1)
        self.assertEqual(len(first), 1)
        self.assertTrue(any(first[0].pcm))
        old_seq = first[0].seq
        self.assertGreater(runtime.pcm_pending_chunks, 0)
        helper = runtime.bridge._helper
        self.assertIsNotNone(helper)
        assert helper is not None and helper.stdin is not None
        raw = _raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-v17-native-route",
            deviceName="Synthetic V17 Output",
            alive=True,
            streamActive=True,
            sequence=21,
            observedMs=210,
        )
        helper.stdin.write(
            (json.dumps({"op": "inject_synthetic", "raw": raw}) + "\n").encode(
                "utf-8"
            )
        )
        helper.stdin.flush()
        readable, _, _ = select.select([helper.stdout], [], [], 1.0)
        self.assertTrue(bool(readable))
        clock.advance_ms(10)
        self.assertTrue(
            self._wait_until(
                lambda: str(runtime.route_id).startswith("route-"), 2.0
            )
        )
        # Old generation PCM is cleared; poll cannot deliver it.
        self.assertEqual(runtime.pcm_pending_chunks, 0)
        self.assertEqual(consumer.poll(timeout_ms=0, max_items=8), [])
        transition_items = self._poll_output_until(
            runtime,
            lambda items: any(
                item.get("kind") == "transition"
                and item.get("generation", 0) >= 2
                for item in items
            ),
        )
        self.assertTrue(
            any(
                item.get("kind") == "transition"
                and item.get("critical")
                and item.get("generation") == 2
                for item in transition_items
            )
        )
        transition_receipts = self._flatten_receipts(transition_items)
        self.assertTrue(
            any(
                r.get("playback_id") == old_handle.playback_id
                and r.get("state") == "interrupted"
                for r in transition_receipts
            )
        )
        # New generation playback (host explicitly supplies new turn/input;
        # runtime never fabricates input) produces only new-generation
        # active PCM, never old bytes; the cleared old gap is observable.
        new_handle = self._start_playback(runtime, "t-route-new")
        for _ in range(2):
            self._tick_auto(runtime, clock, 1)
        new_frames = consumer.poll(timeout_ms=0, max_items=8)
        self.assertGreaterEqual(len(new_frames), 1)
        # Old generation had 3 ticks: 1 consumed (old_seq), 2 still queued
        # when cleared; new generation's first new frame is old_seq + 3.
        self.assertEqual(new_frames[0].seq, old_seq + 3)
        for frame in new_frames:
            self.assertEqual(frame.generation, 2)
            self.assertGreater(frame.seq, old_seq)
            self.assertEqual(frame.playback_id, new_handle.playback_id)
            self.assertEqual(frame.turn_id, new_handle.turn_id)
        self.assertTrue(new_frames[0].discontinuity)
        self.assertEqual(new_frames[0].dropped_before_chunks, 2)
        self.assertTrue(any(new_frames[0].pcm))
        diag = runtime.diagnostics(timeout_ms=2000)["pcm"]
        self.assertGreaterEqual(diag["counters"]["chunks_dropped_stale"], 2)
        self.assertEqual(diag["counters"]["observer_errors"], 0)
        self.assertTrue(diag["conservation"]["frames_balanced"])
        self.assertTrue(diag["conservation"]["source_frames_balanced"])
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])


    def test_pcm_max_queue_age_covers_deliveries_drops_and_reliable_clear(
        self,
    ) -> None:
        # 1) Normal deliveries with zero drops: max_queue_age_s must be
        # nonzero and cover the delivered residence age.
        clock = _FakeClock(20000.0)
        _pool, _device, runtime = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=8,
            max_pcm_latency_ms=500,
            monotonic_fn=clock,
        )
        consumer = runtime.acquire_pcm_consumer()
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime, clock, 1)
        with runtime._cond:
            clock.advance_ms(25)
            delivered = consumer.poll(timeout_ms=0, max_items=8)
            diag = runtime._v17_pcm_diagnostics_locked()
        self.assertEqual(len(delivered), 1)
        self.assertAlmostEqual(delivered[0].age_s, 0.025, places=6)
        latency = diag["latency"]
        self.assertEqual(diag["counters"]["chunks_dropped"], 0)
        self.assertEqual(diag["counters"]["chunks_consumed"], 1)
        self.assertGreater(latency["max_delivered_age_s"], 0.0)
        self.assertAlmostEqual(
            latency["max_delivered_age_s"], 0.025, places=6
        )
        self.assertAlmostEqual(
            latency["max_queue_age_s"], 0.025, places=6
        )
        self.assertGreaterEqual(
            latency["max_queue_age_s"],
            latency["max_delivered_age_s"],
        )
        self.assertEqual(latency["max_dropped_age_s"], 0.0)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

        # 2) Both overflow drops and delivered frames: max_queue_age_s is the
        # max over all leaving queued frames (delivered + dropped), and
        # max_delivered_age_s / max_dropped_age_s keep their subset meaning.
        clock2 = _FakeClock(21000.0)
        _pool2, _device2, runtime2 = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=4,
            max_pcm_latency_ms=500,
            monotonic_fn=clock2,
        )
        consumer2 = runtime2.acquire_pcm_consumer()
        runtime2.start(timeout_ms=5000)
        self._wait_running(runtime2)
        runtime2.diagnostics(timeout_ms=2000)
        runtime2.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime2, clock2, 5)
        with runtime2._cond:
            clock2.advance_ms(70)
            batch = consumer2.poll(timeout_ms=0, max_items=8)
            diag2 = runtime2._v17_pcm_diagnostics_locked()
        self.assertEqual(len(batch), 4)
        self.assertTrue(batch[0].discontinuity)
        latency2 = diag2["latency"]
        self.assertEqual(diag2["counters"]["chunks_consumed"], 4)
        self.assertEqual(diag2["counters"]["chunks_dropped_overflow"], 1)
        self.assertEqual(diag2["counters"]["chunks_dropped"], 1)
        self.assertAlmostEqual(
            latency2["max_dropped_age_s"], 0.040, places=5
        )
        self.assertAlmostEqual(
            latency2["max_delivered_age_s"], 0.100, places=5
        )
        self.assertAlmostEqual(
            latency2["max_queue_age_s"], 0.100, places=5
        )
        self.assertGreaterEqual(
            latency2["max_queue_age_s"],
            latency2["max_delivered_age_s"],
        )
        self.assertGreaterEqual(
            latency2["max_queue_age_s"],
            latency2["max_dropped_age_s"],
        )
        self.assertTrue(runtime2.close(timeout_ms=5000)["cleanup_ok"])

        # 3) Reliable-time clear of queued frames updates queue/dropped age
        # without touching delivered age.
        clock3 = _FakeClock(22000.0)
        _pool3, _device3, runtime3 = self._make(
            auto_pcm_output=True,
            auto_tick_ms=10,
            max_pcm_pending=8,
            max_pcm_latency_ms=500,
            monotonic_fn=clock3,
        )
        consumer3 = runtime3.acquire_pcm_consumer()
        runtime3.start(timeout_ms=5000)
        self._wait_running(runtime3)
        runtime3.diagnostics(timeout_ms=2000)
        runtime3.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime3, clock3, 3)
        with runtime3._cond:
            clock3.advance_ms(50)
            cleared = runtime3._v17_clear_pcm_locked("test_clear")
            diag3 = runtime3._v17_pcm_diagnostics_locked()
        self.assertEqual(cleared, 3)
        latency3 = diag3["latency"]
        self.assertEqual(diag3["counters"]["chunks_consumed"], 0)
        self.assertEqual(diag3["counters"]["cleared_chunks"], 3)
        self.assertEqual(diag3["counters"]["chunks_dropped_stale"], 3)
        self.assertEqual(latency3["max_delivered_age_s"], 0.0)
        self.assertAlmostEqual(
            latency3["max_dropped_age_s"], 0.070, places=5
        )
        self.assertAlmostEqual(
            latency3["max_queue_age_s"], 0.070, places=5
        )
        self.assertGreaterEqual(
            latency3["max_queue_age_s"],
            latency3["max_dropped_age_s"],
        )
        self.assertTrue(runtime3.close(timeout_ms=5000)["cleanup_ok"])

    def _run_cli(
        self, args: List[str], *, timeout: float = 30.0
    ) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["PYTHONWARNINGS"] = "error"
        return subprocess.run(
            [sys.executable, *args],
            cwd=str(HERE),
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def test_demo_v17_cli_modes_and_missing_helper_sanitized(self) -> None:
        for flag in ("--offline-only", "--require-native"):
            proc = self._run_cli(
                [str(DEMO), flag, "--json"], timeout=30.0
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout.strip())
            self.assertTrue(report["ok"], report)
            self.assertEqual(
                report["schema"],
                "v17.voice-runtime-demo-report.v1",
            )
            summary = report["summary"]
            self.assertEqual(
                summary["schema"], "v17.voice-runtime-demo.v1"
            )
            self.assertTrue(all(summary["checks"].values()), summary)
            self.assertEqual(summary["runtime"]["hardware_playback"], False)
            self.assertTrue(summary["runtime"]["auto_pcm_output"])
            counts = summary["counts"]
            self.assertGreater(counts["pcm_chunks_consumed"], 0)
            self.assertEqual(
                counts["pcm_frames_consumed"],
                counts["pcm_chunks_consumed"] * PCM_FRAME_FRAMES,
            )
            self.assertEqual(
                counts["pcm_bytes_consumed"],
                counts["pcm_chunks_consumed"] * PCM_FRAME_BYTES,
            )
            self.assertEqual(
                counts["pcm_samples_consumed"],
                counts["pcm_frames_consumed"],
            )
            self.assertGreater(counts["pcm_terminal_frames"], 0)
            self.assertGreater(counts["pcm_receipt_consumed_frames"], 0)
            self.assertGreaterEqual(counts["pcm_discontinuities"], 1)
            self.assertGreaterEqual(
                counts["pcm_dropped_overflow_chunks"], 1
            )
            self.assertGreaterEqual(counts["pcm_cleared_chunks"], 1)
            pcm = summary["pcm"]
            self.assertTrue(pcm["conservation"]["frames_balanced"])
            self.assertTrue(pcm["conservation"]["source_frames_balanced"])
            self.assertTrue(pcm["conservation"]["frames_balanced"])
            self.assertEqual(pcm["queue"]["current_chunks"], 0)
            self.assertEqual(pcm["counters"]["observer_errors"], 0)
            self.assertEqual(pcm["policy"]["hardware_playback"], False)
            cleanup = summary["cleanup"]
            self.assertTrue(cleanup["cleanup_ok"])
            self.assertTrue(cleanup["worker_exited"])
            self.assertEqual(cleanup["helper_exit_code"], 0)
            self.assertTrue(cleanup["pipes_closed"])
            raw = json.dumps(report, sort_keys=True)
            for forbidden in (
                str(HERE),
                "/Volumes",
                "/Users",
                "/tmp",
                "SYNTH_V17_DEMO_SECRET",
                "DeviceToken",
                "owner_id",
            ):
                self.assertNotIn(forbidden, raw)
        missing_path = (
            HERE
            / ".build_v06"
            / "v17-20261217-190140"
            / "missing-v17-helper"
        )
        missing = self._run_cli(
            [
                str(DEMO),
                "--require-native",
                "--helper-path",
                str(missing_path),
                "--json",
            ],
            timeout=15.0,
        )
        self.assertEqual(missing.returncode, 3, missing.stdout)
        missing_report = json.loads(missing.stdout.strip())
        self.assertFalse(missing_report["ok"])
        self.assertEqual(missing_report["error"], "native_unavailable")
        self.assertIsNone(missing_report["summary"])
        self.assertNotIn("/Volumes", missing.stdout)
        self.assertNotIn("/tmp", missing.stdout)

    def test_stability_v17_short_fast_and_slow_consumer(self) -> None:
        report = run_v17_stability(
            seconds=1.2,
            cycle_seconds=0.5,
            auto_tick_ms=10,
            host_poll_ms=20,
            idle_poll_ms=3,
            max_output_pending=32,
            max_pcm_pending=16,
            pcm_slow_consumer_ms=0,
        )
        self.assertEqual(report["schema"], V17_STABILITY_SCHEMA)
        self.assertTrue(report["ok"], report.get("failed_conditions"))
        self.assertEqual(report["failed_conditions"], [])
        self.assertTrue(all(report["pass_conditions"].values()))
        self.assertEqual(report["errors"], [])
        pcm = report["pcm"]
        self.assertTrue(pcm["enabled"])
        self.assertEqual(pcm["schema"], PCM_DIAGNOSTICS_SCHEMA)
        self.assertEqual(pcm["format"]["sample_rate"], PCM_SAMPLE_RATE)
        self.assertEqual(pcm["format"]["channels"], 1)
        self.assertEqual(pcm["format"]["encoding"], "pcm_s16le")
        self.assertFalse(pcm["policy"]["hardware_playback"])
        self.assertFalse(pcm["policy"]["raw_pcm_in_diagnostics"])
        consumed = pcm["consumed"]
        self.assertGreater(consumed["frames"], 0)
        self.assertEqual(
            consumed["bytes"], consumed["frames"] * 2
        )
        self.assertEqual(consumed["samples"], consumed["frames"])
        self.assertEqual(
            consumed["source_frames"] + consumed["silence_frames"],
            consumed["frames"],
        )
        self.assertEqual(consumed["invalid_frames"], 0)
        self.assertEqual(consumed["tail_violations"], 0)
        self.assertEqual(consumed["sample_clock_violations"], 0)
        self.assertEqual(consumed["output_alignment_mismatches"], 0)
        self.assertGreater(consumed["terminal_frames"], 0)
        self.assertTrue(pcm["conservation"]["frames_balanced"])
        self.assertTrue(pcm["conservation"]["source_frames_balanced"])
        self.assertTrue(pcm["conservation"]["silence_frames_balanced"])
        self.assertEqual(pcm["queue"]["current_chunks"], 0)
        self.assertEqual(pcm["counters"]["observer_errors"], 0)
        self.assertFalse(pcm["consumer"]["active"])
        links = pcm["terminal_links"]
        self.assertGreater(links["entries"], 0)
        self.assertEqual(links["aligned"], links["entries"])
        self.assertEqual(links["missing"], 0)
        self.assertEqual(links["mismatched"], 0)
        self.assertTrue(links["bounded"])
        self.assertFalse(links["overflowed"])
        receipts = report["receipts"]
        self.assertGreater(receipts["expected_unique"], 0)
        self.assertEqual(
            receipts["matched"], receipts["expected_unique"]
        )
        self.assertEqual(receipts["missing_count"], 0)
        self.assertEqual(receipts["unexpected_count"], 0)
        self.assertTrue(report["cleanup"]["child_process_cleanup_ok"])
        raw = json.dumps(report, sort_keys=True)
        for forbidden in (
            str(HERE),
            "/Volumes",
            "/tmp",
            "SYNTH_V17",
            "DeviceToken",
            "owner_id",
        ):
            self.assertNotIn(forbidden, raw)

        proc = self._run_cli(
            [
                str(STABILITY),
                "--seconds",
                "1.2",
                "--cycle-seconds",
                "0.5",
                "--auto-tick-ms",
                "10",
                "--host-poll-ms",
                "20",
                "--idle-poll-ms",
                "3",
                "--max-output-pending",
                "32",
                "--pcm-slow-consumer-ms",
                "80",
                "--max-pcm-pending",
                "8",
                "--json",
            ],
            timeout=30.0,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_report = json.loads(proc.stdout.strip())
        self.assertEqual(cli_report["schema"], V17_STABILITY_SCHEMA)
        self.assertTrue(
            cli_report["ok"], cli_report.get("failed_conditions")
        )
        self.assertEqual(cli_report["failed_conditions"], [])
        self.assertTrue(all(cli_report["pass_conditions"].values()))
        self.assertEqual(cli_report["errors"], [])
        cli_pcm = cli_report["pcm"]
        self.assertEqual(cli_pcm["config"]["pcm_slow_consumer_ms"], 80)
        self.assertGreater(cli_pcm["consumed"]["frames"], 0)
        self.assertGreater(cli_pcm["consumed"]["discontinuities"], 0)
        self.assertGreaterEqual(
            cli_pcm["counters"]["chunks_dropped_overflow"], 1
        )
        self.assertGreaterEqual(
            cli_pcm["counters"]["chunks_dropped"], 1
        )
        self.assertLessEqual(
            cli_pcm["queue"]["peak_chunks"],
            cli_pcm["queue"]["capacity_chunks"],
        )
        self.assertEqual(cli_pcm["queue"]["capacity_chunks"], 8)
        self.assertFalse(cli_pcm["consumer"]["active"])
        self.assertEqual(cli_pcm["counters"]["observer_errors"], 0)
        self.assertTrue(
            cli_pcm["conservation"]["frames_balanced"]
        )
        self.assertTrue(
            cli_pcm["conservation"]["source_frames_balanced"]
        )
        self.assertTrue(
            cli_pcm["conservation"]["silence_frames_balanced"]
        )
        self.assertTrue(cli_report["cleanup"]["close_cleanup_ok"])
        self.assertTrue(
            cli_report["cleanup"]["child_process_cleanup_ok"]
        )
        self.assertFalse(
            cli_report["cleanup"]["worker_thread_alive_after"]
        )
        self.assertLessEqual(
            cli_report["resources"]["thread_count_delta"], 0
        )
        self.assertTrue(
            all(
                cli_report["pass_conditions"].get(name) is True
                for name in (
                    "pcm_output_consuming_valid_frames",
                    "pcm_consumer_single_owner_and_closed",
                    "pcm_frame_sample_conservation",
                    "pcm_slow_consumer_drop_discontinuity",
                    "pcm_terminal_receipt_alignment",
                )
            )
        )
        raw_cli = json.dumps(cli_report, sort_keys=True)
        for forbidden in (
            str(HERE),
            "/Volumes",
            "/tmp",
            "SYNTH_V17",
            "DeviceToken",
            "owner_id",
        ):
            self.assertNotIn(forbidden, raw_cli)

    def test_readme_v17_example_runs_offline_and_closes(self) -> None:
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        marker = "## 22. V17 自动循环离线实际渲染 PCM 输出流"
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
        for next_marker in ("## 23.", "## 24."):
            if next_marker in section:
                section = section.split(next_marker, 1)[0]
                break
        blocks: List[str] = []
        search_from = 0
        while True:
            try:
                fence = section.index("```python", search_from)
            except ValueError:
                break
            start = section.index("\n", fence) + 1
            end = section.index("```", start)
            blocks.append(section[start:end])
            search_from = end + 3
        code = next(
            block
            for block in blocks
            if "auto_pcm_output=True" in block
            and "device = DeviceVoiceSession(" in block
        )
        namespace = {"__name__": "__readme_v17_example__"}
        exec(compile(code, "README.md#v17", "exec"), namespace)
        device = namespace.get("device")
        runtime = namespace.get("runtime")
        consumer = namespace.get("consumer")
        frames = namespace.get("frames", [])
        items = namespace.get("items", [])
        self.assertIsInstance(device, DeviceVoiceSession)
        self.assertIsInstance(runtime, DeviceVoiceRuntime)
        self.assertIsInstance(consumer, RuntimePcmConsumer)
        self.assertTrue(device.closed)
        self.assertTrue(runtime.closed)
        self.assertTrue(runtime.auto_enabled)
        self.assertTrue(runtime.auto_pcm_output)
        self.assertEqual(runtime.auto_state, "closed")
        self.assertFalse(runtime.worker_thread_alive)
        self.assertFalse(consumer.active)
        self.assertGreater(len(frames), 0)
        self.assertGreater(len(items), 0)
        self.assertTrue(
            all(isinstance(frame, RuntimePcmFrame) for frame in frames)
        )
        self.assertTrue(any(frame.source_frames > 0 for frame in frames))
        self.assertTrue(
            all(len(frame.pcm) == PCM_FRAME_BYTES for frame in frames)
        )
        self.assertTrue(
            all(
                frame.offline_rendered
                and not frame.hardware_playback
                and not frame.simulated
                for frame in frames
            )
        )
        diag = runtime.diagnostics()
        self.assertEqual(diag["schema"], RUNTIME_DIAGNOSTICS_SCHEMA)
        self.assertFalse(diag["auto"]["manual_advance_allowed"])
        pcm_diag = diag["pcm"]
        self.assertTrue(pcm_diag["enabled"])
        self.assertEqual(pcm_diag["schema"], PCM_DIAGNOSTICS_SCHEMA)
        self.assertTrue(pcm_diag["conservation"]["frames_balanced"])
        self.assertTrue(
            pcm_diag["conservation"]["source_frames_balanced"]
        )
        self.assertTrue(
            pcm_diag["conservation"]["silence_frames_balanced"]
        )
        self.assertEqual(pcm_diag["queue"]["current_chunks"], 0)
        self.assertFalse(pcm_diag["policy"]["hardware_playback"])
        self.assertFalse(pcm_diag["policy"]["raw_pcm_in_diagnostics"])
        serialized = json.dumps(diag, sort_keys=True)
        self.assertNotIn(frames[0].pcm[:8].hex(), serialized)
        self.assertNotIn("SYNTH_README", serialized)
        device_diag = diag["device"]
        self.assertEqual(device_diag["counters"]["cleanup_errors"], 0)
        bridge_diag = diag["bridge"]
        self.assertTrue(bridge_diag["helper"]["pipes_closed"])
        self.assertTrue(bridge_diag["helper"]["cleanup_ok"])
        self.assertEqual(bridge_diag["helper"]["helper_exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
