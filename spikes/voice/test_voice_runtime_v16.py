from __future__ import annotations

import json
from pathlib import Path
import select
import subprocess
import sys
import threading
import time
import unittest
from typing import Callable, Dict, List, Optional, Tuple

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DeviceEventBridgeError,
)
from device_voice import DeviceVoiceError, DeviceVoiceSession
from device_voice_runtime import (
    AUTO_DIAGNOSTICS_SCHEMA,
    RUNTIME_DIAGNOSTICS_SCHEMA,
    OUTPUT_DIAGNOSTICS_SCHEMA,
    OUTPUT_ITEM_SCHEMA,
    DeviceVoiceRuntime,
    VoiceRuntimeError,
)
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from stability_v16 import (
    V16_STABILITY_SCHEMA,
    run_v16_stability,
    v16_progress_requirements,
)
from streaming_asr import AsrConfig
from native_scene import V06_VAD_CONFIG
from test_device_lifecycle import _TransportPool
from test_voice_runtime import _RawSeq, _options, _raw


HELPER_READY = __import__("os").access(
    DEFAULT_DEVICE_EVENT_HELPER_PATH, __import__("os").X_OK
)


class _FakeClock:
    def __init__(self, start_s: float = 1000.0) -> None:
        self.value = float(start_s)
        self.lock = threading.Lock()
        self.error: Optional[BaseException] = None

    def __call__(self) -> float:
        with self.lock:
            if self.error is not None:
                raise self.error
            return self.value

    def advance_ms(self, ms: float) -> float:
        with self.lock:
            self.value += ms / 1000.0
            return self.value

    def set_ms(self, value_ms: float) -> float:
        with self.lock:
            self.value = value_ms / 1000.0
            return self.value

    def set_error(self, error: Optional[BaseException]) -> None:
        with self.lock:
            self.error = error


@unittest.skipUnless(HELPER_READY, "V14 offline Swift helper not built")
class DeviceVoiceRuntimeV16Tests(unittest.TestCase):
    def _make(
        self,
        *,
        auto_advance: bool = True,
        auto_tick_ms: int = 10,
        auto_max_catchup_ticks: int = 4,
        auto_long_pause_ms: int = 1000,
        max_output_pending: int = 32,
        idle_poll_ms: int = 2,
        max_pending_commands: int = 32,
        monotonic_fn: Optional[Callable[[], float]] = None,
        helper_path: Optional[str] = None,
        options: Optional[Dict[str, object]] = None,
    ) -> Tuple[_TransportPool, DeviceVoiceSession, DeviceVoiceRuntime]:
        pool = _TransportPool(
            options=dict(options) if options is not None else _options(),
            segment_ms=100,
        )
        device = pool.device(
            device_id="v16-test-device",
            session_id="v16-test-session",
            scope_id="v16-test-scope",
        )
        runtime = DeviceVoiceRuntime(
            device,
            helper_path=helper_path,
            auto_advance=auto_advance,
            auto_tick_ms=auto_tick_ms,
            auto_max_catchup_ticks=auto_max_catchup_ticks,
            auto_long_pause_ms=auto_long_pause_ms,
            max_output_pending=max_output_pending,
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

    def _collect_until(
        self,
        runtime: DeviceVoiceRuntime,
        count: int,
        *,
        timeout_ms: int = 2000,
    ) -> List[Dict[str, object]]:
        items: List[Dict[str, object]] = []
        deadline = time.monotonic() + timeout_ms / 1000.0
        while len(items) < count and time.monotonic() < deadline:
            items.extend(
                runtime.poll_output(timeout_ms=20, max_items=count - len(items))
            )
        self.assertGreaterEqual(len(items), count)
        return items

    def _start_playback(
        self, runtime: DeviceVoiceRuntime, turn_id: str = "v16-turn"
    ) -> object:
        handle = runtime.start_text_turn(turn_id, timeout_ms=3000)
        runtime.append_text_segment(
            "SYNTH_V16_TEXT", "seg-1", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        return handle

    def _tick_auto(
        self, runtime: DeviceVoiceRuntime, clock: _FakeClock, count: int = 1
    ) -> None:
        for _ in range(count):
            target = runtime._counters["auto_ticks_executed"] + 1
            clock.advance_ms(10)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime._counters["auto_ticks_executed"]
                    >= target,
                    1.0,
                )
            )
            time.sleep(0.002)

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

    def test_default_manual_compatibility_and_manual_advance_forbidden(
        self,
    ) -> None:
        _pool, _device, manual = self._make(auto_advance=False)
        self.assertFalse(manual.auto_enabled)
        self.assertEqual(manual.auto_state, "disabled")
        self.assertTrue(manual._auto_enabled is False)
        with self.assertRaises(VoiceRuntimeError) as poll_ctx:
            manual.poll_output(timeout_ms=0)
        self.assertEqual(poll_ctx.exception.code, "runtime_auto_disabled")
        with self.assertRaises(VoiceRuntimeError) as resume_ctx:
            manual.resume_auto()
        self.assertEqual(resume_ctx.exception.code, "runtime_auto_disabled")
        manual.start(timeout_ms=5000)
        handle = manual.start_text_turn("manual", timeout_ms=3000)
        manual.append_text_segment("SYNTH_V16", "seg-1", timeout_ms=3000)
        manual.end_text_input(timeout_ms=3000)
        manual.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        events = manual.advance_output(10, timeout_ms=3000)
        self.assertIsInstance(events, list)
        self.assertGreater(manual.current_mouth, 0.0)
        diag = manual.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["state"], "disabled")
        self.assertFalse(diag["auto"]["active"])
        self.assertTrue(diag["auto"]["manual_advance_allowed"])
        self.assertEqual(diag["output"]["schema"], OUTPUT_DIAGNOSTICS_SCHEMA)
        self.assertEqual(diag["output"]["emitted"], 0)
        self.assertTrue(manual.wait_until_idle(timeout_ms=1000))
        self.assertTrue(manual.close(timeout_ms=5000)["cleanup_ok"])
        self.assertIsNotNone(handle)

        _pool2, _device2, auto = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            monotonic_fn=_FakeClock(),
            idle_poll_ms=1,
        )
        auto.start(timeout_ms=5000)
        for call in (
            lambda: auto.advance_output(10, timeout_ms=1000),
            lambda: auto.submit_advance_output(10, timeout_ms=1000),
            lambda: auto.submit("advance_output", 10, timeout_ms=1000),
        ):
            with self.assertRaises(VoiceRuntimeError) as ctx:
                call()
            self.assertEqual(
                ctx.exception.code, "runtime_auto_advance_enabled"
            )
        diag_auto = auto.diagnostics(timeout_ms=2000)
        self.assertTrue(diag_auto["auto"]["enabled"])
        self.assertFalse(diag_auto["auto"]["manual_advance_allowed"])
        self.assertFalse(
            diag_auto["policy"]["manual_advance_allowed"]
        )
        self.assertEqual(diag_auto["auto"]["manual_advance_rejected"], 3)
        self.assertTrue(
            auto.close(timeout_ms=5000)["cleanup_ok"]
        )

    def test_auto_ticks_output_fields_no_auto_playback_or_input_fake(
        self,
    ) -> None:
        clock = _FakeClock(1000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            max_output_pending=16,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        diag0 = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag0["auto"]["baseline_monotonic_s"], 1000.0)
        self.assertEqual(
            diag0["auto"]["next_deadline_monotonic_s"], 1000.01
        )
        self.assertEqual(runtime.current_handle, None)
        self.assertEqual(runtime.buffered_samples, 0)
        # No auto advance occurs while the injected monotonic clock is frozen.
        self.assertEqual(runtime.poll_output(timeout_ms=30), [])
        tick_before = runtime.diagnostics(timeout_ms=2000)["auto"][
            "ticks_executed"
        ]
        self.assertEqual(tick_before, 0)

        clock.advance_ms(10)
        items = self._collect_until(runtime, 1)
        item = items[0]
        self.assertEqual(item["schema"], OUTPUT_ITEM_SCHEMA)
        self.assertEqual(item["kind"], "advance")
        self.assertFalse(item["critical"])
        self.assertEqual(item["seq"], 1)
        self.assertEqual(item["generation"], 1)
        self.assertEqual(item["token_generation"], 1)
        self.assertEqual(item["device_clock_ms"], 10)
        self.assertEqual(item["rendered_ms"], 10)
        self.assertEqual(item["rendered_frames_24k_delta"], 0)
        self.assertEqual(item["mapped_source_frames_delta"], 0)
        self.assertEqual(item["lip_value"], 0.0)
        self.assertEqual(item["events"], [])
        self.assertAlmostEqual(
            item["monotonic_time_s"], 1000.01, places=5
        )
        self.assertEqual(runtime.current_handle, None)
        diag_after = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag_after["auto"]["ticks_executed"], 1)
        self.assertEqual(diag_after["device"]["generation"], 1)
        # Auto drive alone never starts playback/input or accepts input.
        self.assertEqual(
            diag_after["device"]["counters"].get("turns_started", 0), 0
        )
        self.assertEqual(
            diag_after["device"]["metrics"].get(
                "accepted_samples_pushed_total", 0
            ),
            0,
        )

        _pool2, _device2, runtime2 = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=_FakeClock(2000.0),
        )
        clock2 = runtime2._monotonic_fn
        self.assertIsInstance(clock2, _FakeClock)
        runtime2.start(timeout_ms=5000)
        self._wait_running(runtime2)
        runtime2.diagnostics(timeout_ms=2000)
        # No host advance_output is called anywhere here.
        handle = runtime2.start_text_turn("v16-auto", timeout_ms=3000)
        runtime2.append_text_segment(
            "SYNTH_V16_TEXT", "seg-1", timeout_ms=3000
        )
        runtime2.end_text_input(timeout_ms=3000)
        runtime2.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self.assertIsNotNone(handle)
        collected: List[Dict[str, object]] = []
        terminal_receipt: Optional[Dict[str, object]] = None
        for _ in range(24):
            clock2.advance_ms(10)
            collected.extend(
                runtime2.poll_output(timeout_ms=100, max_items=16)
            )
            for item in collected:
                if item.get("kind") == "terminal":
                    receipts = item.get("terminal_receipts")
                    if isinstance(receipts, list) and receipts:
                        terminal_receipt = receipts[0]  # type: ignore[assignment]
            if terminal_receipt is not None:
                break
        self.assertIsNotNone(terminal_receipt)
        self.assertIsNotNone(terminal_receipt)
        self.assertEqual(terminal_receipt["state"], "completed")
        self.assertGreater(int(terminal_receipt["consumed_frames"]), 0)
        advances = [i for i in collected if i["kind"] == "advance"]
        self.assertGreater(len(advances), 0)
        self.assertTrue(any(i["lip_value"] > 0.0 for i in advances))
        self.assertTrue(
            any(i["rendered_frames_24k_delta"] > 0 for i in advances)
        )
        terminal_items = [
            i for i in collected if i["kind"] == "terminal"
        ]
        self.assertEqual(terminal_items[0]["lip_value"], 0.0)
        self.assertTrue(terminal_items[0]["critical"])
        self.assertEqual(runtime2.current_handle, None)
        diag_terminal = runtime2.diagnostics(timeout_ms=2000)
        self.assertEqual(
            diag_terminal["device"]["counters"].get("turns_started", 0), 1
        )
        self.assertEqual(
            diag_terminal["device"]["counters"].get("turns_completed", 0), 1
        )
        # After natural completion, auto ticks continue idle clock but never
        # auto-start/replay another turn.
        clock2.advance_ms(10)
        follow = self._collect_until(runtime2, 1)
        self.assertEqual(follow[0]["kind"], "advance")
        self.assertEqual(follow[0]["lip_value"], 0.0)
        self.assertEqual(
            runtime2.diagnostics(timeout_ms=2000)["device"]["counters"].get(
                "turns_started", 0
            ),
            1,
        )
        self.assertTrue(runtime2.close(timeout_ms=5000)["cleanup_ok"])
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_fake_clock_jitter_catchup_resync_long_pause_and_clock_faults(
        self,
    ) -> None:
        clock = _FakeClock(1000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["next_deadline_monotonic_s"], 1000.01)

        # Short jitter (25 ms): finite catch-up using absolute deadlines.
        clock.advance_ms(25)
        items = self._collect_until(runtime, 2)
        clocks = [i["device_clock_ms"] for i in items if i["kind"] == "advance"]
        self.assertEqual(clocks, [10, 20])
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag["auto"]["catchup_ticks"], 1)
        self.assertEqual(diag["auto"]["ticks_executed"], 2)
        self.assertEqual(diag["auto"]["next_deadline_monotonic_s"], 1000.03)

        # Medium gap beyond finite catch-up: no burst; resync skips deadline.
        clock.advance_ms(40)  # now 1065ms; deadline 1030ms overdue 35ms
        self.assertEqual(runtime.poll_output(timeout_ms=40), [])
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag["auto"]["resync_skipped_ticks"], 3)
        self.assertEqual(diag["auto"]["ticks_executed"], 2)
        self.assertEqual(diag["auto"]["next_deadline_monotonic_s"], 1000.075)
        self.assertEqual(diag["auto"]["state"], "running")
        clock.advance_ms(10)  # tick at 1085ms, deadline 1075 -> deadline 1085? wait
        # Next deadline 1075; now 1075 exactly -> one tick.
        item = self._collect_until(runtime, 1)[0]
        self.assertEqual(item["device_clock_ms"], 30)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["next_deadline_monotonic_s"], 1000.085)
        self.assertEqual(diag["auto"]["ticks_executed"], 3)

        # Long pause (> auto_long_pause_ms): explicit suspension, no ticks.
        clock.advance_ms(120)  # overdue > 100 ms
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state == "suspended", 2.0
            )
        )
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["fault_code"], "auto_long_pause")
        self.assertTrue(diag["auto"]["resume_required"])
        self.assertEqual(runtime.poll_output(timeout_ms=30), [])
        clock.advance_ms(50)
        self.assertEqual(runtime.poll_output(timeout_ms=30), [])
        self.assertEqual(
            runtime.diagnostics(timeout_ms=2000)["auto"]["ticks_executed"], 3
        )
        resumed = runtime.resume_auto()
        self.assertTrue(resumed["ok"])
        self.assertEqual(resumed["fault_cleared"], "auto_long_pause")
        self.assertTrue(
            self._wait_until(lambda: runtime.auto_state == "running", 1.0)
        )
        # No burst on resume: tick only after one full new interval.
        self.assertEqual(runtime.poll_output(timeout_ms=20), [])
        baseline = resumed["baseline_monotonic_s"]
        with clock.lock:
            clock.value = baseline + 0.01
        tick = self._collect_until(runtime, 1)[0]
        self.assertEqual(tick["device_clock_ms"], 40)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["ticks_executed"], 4)

        # Monotonic clock regression: suspend and require explicit resume.
        clock.advance_ms(-5)
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state == "suspended", 2.0
            )
        )
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["fault_code"], "auto_clock_regression")
        self.assertEqual(runtime.poll_output(timeout_ms=20), [])
        self.assertTrue(runtime.resume_auto()["ok"])
        self.assertTrue(
            self._wait_until(lambda: runtime.auto_state == "running", 1.0)
        )
        clock.advance_ms(10)
        tick = self._collect_until(runtime, 1)[0]
        self.assertEqual(tick["device_clock_ms"], 50)

        # Invalid monotonic clock read: suspend; resume_auto rejects until
        # the injected clock is valid again.
        clock.set_error(ValueError("bad clock"))
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state == "suspended", 2.0
            )
        )
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["fault_code"], "auto_clock_invalid")
        with self.assertRaises(VoiceRuntimeError) as invalid_ctx:
            runtime.resume_auto()
        self.assertEqual(invalid_ctx.exception.code, "auto_clock_invalid")
        clock.set_error(None)
        with clock.lock:
            clock.value = 1050.0
        self.assertTrue(runtime.resume_auto()["ok"])
        self.assertTrue(
            self._wait_until(lambda: runtime.auto_state == "running", 1.0)
        )
        clock.advance_ms(10)
        tick = self._collect_until(runtime, 1)[0]
        self.assertEqual(tick["device_clock_ms"], 60)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_slow_consumer_bounded_drop_critical_preservation_and_backpressure(
        self,
    ) -> None:
        clock = _FakeClock(3000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=2,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        for _ in range(4):
            ticks_before = runtime.diagnostics(timeout_ms=2000)["auto"][
                "ticks_executed"
            ]
            clock.advance_ms(10)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime.diagnostics(timeout_ms=1000)["auto"][
                        "ticks_executed"
                    ]
                    > ticks_before,
                    1.0,
                )
            )
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["ticks_executed"], 4)
        queue_diag = diag["output"]["queue"]
        self.assertEqual(queue_diag["current"], 2)
        self.assertEqual(queue_diag["peak"], 2)
        self.assertGreaterEqual(diag["output"]["dropped_oldest_normal"], 2)

        # Terminal receipt becomes a critical item and survives normal drops.
        handle = runtime.start_text_turn("v16-slow", timeout_ms=3000)
        runtime.append_text_segment(
            "SYNTH_V16_TEXT", "seg-1", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        terminal_seen = False
        last_ticks = runtime.diagnostics(timeout_ms=2000)["auto"][
            "ticks_executed"
        ]
        for _ in range(20):
            clock.advance_ms(10)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime.diagnostics(timeout_ms=1000)["auto"][
                        "ticks_executed"
                    ]
                    > last_ticks,
                    1.0,
                )
            )
            diag = runtime.diagnostics(timeout_ms=2000)
            last_ticks = diag["auto"]["ticks_executed"]
            if diag["output"]["queue"]["critical_current"] >= 1:
                terminal_seen = True
                break
        self.assertTrue(terminal_seen)
        # Advance more ticks after completion; critical must not be evicted.
        for _ in range(3):
            clock.advance_ms(10)
            time.sleep(0.01)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag["output"]["queue"]["critical_current"], 1)
        self.assertLessEqual(diag["output"]["queue"]["current"], 2)
        items = runtime.poll_output(timeout_ms=0, max_items=16)
        terminals = [i for i in items if i["kind"] == "terminal"]
        self.assertGreaterEqual(len(terminals), 1)
        receipt = terminals[-1]["terminal_receipts"][0]
        self.assertEqual(receipt["state"], "completed")
        self.assertGreater(int(receipt["consumed_frames"]), 0)
        self.assertEqual(terminals[-1]["lip_value"], 0.0)
        self.assertIsNotNone(handle)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

        # All-critical queue full pauses auto without dropping critical.
        clock2 = _FakeClock(4000.0)
        _pool2, _device2, runtime2 = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=1,
            idle_poll_ms=1,
            monotonic_fn=clock2,
        )
        runtime2.start(timeout_ms=5000)
        self._wait_running(runtime2)
        runtime2.diagnostics(timeout_ms=2000)
        seq = _RawSeq()
        route = runtime2.native_event(
            _raw(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="synthetic-v16-backpressure",
                deviceName="Synthetic V16 Output",
                alive=True,
                streamActive=True,
                sequence=1,
                observedMs=10,
            ),
            timeout_ms=3000,
        )
        self.assertEqual(route[0]["outcome"], "applied")
        # Queue has exactly one critical transition item now.
        self.assertEqual(runtime2.output_pending, 1)
        clock2.advance_ms(10)
        self.assertTrue(
            self._wait_until(
                lambda: runtime2.auto_state == "paused_output_backpressure",
                2.0,
            )
        )
        diag2 = runtime2.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(
            diag2["auto"]["backpressure_skipped_ticks"], 1
        )
        self.assertEqual(diag2["output"]["queue"]["critical_current"], 1)
        ticks_paused = diag2["auto"]["ticks_executed"]
        self.assertEqual(ticks_paused, 0)
        clock2.advance_ms(10)
        time.sleep(0.02)
        self.assertEqual(
            runtime2.diagnostics(timeout_ms=2000)["auto"]["ticks_executed"],
            ticks_paused,
        )
        critical = runtime2.poll_output(timeout_ms=0, max_items=4)
        self.assertEqual(len(critical), 1)
        self.assertTrue(critical[0]["critical"])
        self.assertTrue(
            self._wait_until(
                lambda: runtime2.auto_state == "running", 1.0
            )
        )
        clock2.advance_ms(10)
        resumed_item = self._collect_until(runtime2, 1)[0]
        self.assertEqual(resumed_item["kind"], "advance")
        self.assertEqual(resumed_item["generation"], 2)
        self.assertTrue(runtime2.close(timeout_ms=5000)["cleanup_ok"])

    def test_generation_cancel_revoke_close_invalidate_old_audio_only(
        self,
    ) -> None:
        # Generation change via native route event.
        clock = _FakeClock(5000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        self._start_playback(runtime, "v16-route")
        for _ in range(4):
            clock.advance_ms(10)
            time.sleep(0.01)
        # Accumulate queued old-generation normal advance items.
        self.assertTrue(
            self._wait_until(lambda: runtime.output_pending >= 3, 1.0)
        )
        old_pending = runtime.output_pending
        self.assertGreaterEqual(old_pending, 3)
        seq = _RawSeq()
        route = runtime.native_event(
            _raw(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="synthetic-v16-route-1",
                deviceName="Synthetic V16 Output",
                alive=True,
                streamActive=True,
                sequence=1,
                observedMs=10,
            ),
            timeout_ms=3000,
        )
        self.assertEqual(route[0]["outcome"], "applied")
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag["output"]["stale_dropped"], 1)
        self.assertGreaterEqual(diag["auto"]["generation_resets"], 1)
        self.assertEqual(diag["snapshot"]["generation"], 2)
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        items = runtime.poll_output(timeout_ms=0, max_items=64)
        self.assertGreaterEqual(len(items), 1)
        self.assertTrue(all(i["generation"] == 2 for i in items))
        self.assertFalse(
            any(i["kind"] == "advance" and i["generation"] == 1 for i in items)
        )
        critical_transitions = [
            i for i in items if i["kind"] == "transition"
        ]
        self.assertGreaterEqual(len(critical_transitions), 1)
        receipts: List[Dict[str, object]] = []
        for item in items:
            for receipt in item.get("terminal_receipts", []):
                if isinstance(receipt, dict):
                    receipts.append(receipt)
        self.assertTrue(
            any(int(r.get("consumed_frames", 0)) > 0 for r in receipts)
        )
        # New generation baseline resets, then advances independently.
        clock.advance_ms(10)
        new_item = self._collect_until(runtime, 1)[0]
        self.assertEqual(new_item["generation"], 2)
        self.assertEqual(new_item["device_clock_ms"], 10)
        self.assertLess(new_item["seq"], items[-1]["seq"] + 1000)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

        # Same-generation cancel purges old normal audio/lip items, emits
        # critical cancelled receipt and keeps auto idle output clean.
        clock2 = _FakeClock(6000.0)
        _pool2, _device2, runtime2 = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock2,
        )
        runtime2.start(timeout_ms=5000)
        self._wait_running(runtime2)
        runtime2.diagnostics(timeout_ms=2000)
        self._start_playback(runtime2, "v16-cancel")
        for _ in range(4):
            clock2.advance_ms(10)
            time.sleep(0.01)
        self.assertTrue(
            self._wait_until(lambda: runtime2.output_pending >= 3, 1.0)
        )
        self.assertTrue(runtime2.cancel_playback(timeout_ms=3000))
        diag2 = runtime2.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag2["output"]["stale_dropped"], 1)
        self.assertEqual(diag2["output"]["queue"]["normal_current"], 0)
        cancelled_items = runtime2.poll_output(timeout_ms=0, max_items=64)
        self.assertEqual(
            [i["kind"] for i in cancelled_items if i["kind"] == "advance"], []
        )
        cancelled_terminals = [
            i for i in cancelled_items if i["kind"] == "terminal"
        ]
        self.assertGreaterEqual(len(cancelled_terminals), 1)
        self.assertEqual(
            cancelled_terminals[-1]["terminal_receipts"][0]["state"],
            "cancelled",
        )
        self.assertEqual(cancelled_terminals[-1]["lip_value"], 0.0)
        self.assertGreater(
            int(
                cancelled_terminals[-1]["terminal_receipts"][0][
                    "consumed_frames"
                ]
            ),
            0,
        )
        self.assertTrue(runtime2.close(timeout_ms=5000)["cleanup_ok"])

        # Revoke/close purge queued normal items but retain critical state.
        clock3 = _FakeClock(7000.0)
        _pool3, _device3, runtime3 = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock3,
        )
        runtime3.start(timeout_ms=5000)
        self._wait_running(runtime3)
        runtime3.diagnostics(timeout_ms=2000)
        self._start_playback(runtime3, "v16-revoke")
        for _ in range(3):
            clock3.advance_ms(10)
            time.sleep(0.01)
        self.assertTrue(
            self._wait_until(lambda: runtime3.output_pending >= 2, 1.0)
        )
        revoked = runtime3.revoke("v16_test_revoke", timeout_ms=3000)
        self.assertEqual(revoked["state"], "revoked")
        poll_revoked = runtime3.poll_output(timeout_ms=0, max_items=64)
        self.assertEqual(
            [i for i in poll_revoked if i["kind"] == "advance"], []
        )
        self.assertTrue(
            any(i["kind"] in ("terminal", "transition") for i in poll_revoked)
        )
        self.assertTrue(runtime3.close(timeout_ms=5000)["cleanup_ok"])
        self.assertEqual(
            runtime3.poll_output(timeout_ms=0, max_items=16), []
        )
        self.assertTrue(runtime3.diagnostics()["auto"]["state"] == "closed")

    def test_native_reliability_interrupt_hold_and_recover_with_auto(
        self,
    ) -> None:
        clock = _FakeClock(8000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        seq = _RawSeq()
        # Ordinary interrupt hold: auto pauses, recover refused, resubscribe
        # + resume event creates new running generation and resets baseline.
        self._start_playback(runtime, "v16-hold")
        for _ in range(3):
            clock.advance_ms(10)
            time.sleep(0.01)
        self.assertGreaterEqual(runtime.output_pending, 2)
        irq = runtime.native_event(
            seq.next(source="appkit", kind="will_sleep"), timeout_ms=3000
        )
        self.assertEqual(irq[0]["kind"], "system_interrupt")
        self.assertEqual(irq[0]["outcome"], "applied")
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state in (
                    "paused_device", "paused_bridge_failure"
                ),
                1.0,
            )
        )
        items = runtime.poll_output(timeout_ms=0, max_items=64)
        self.assertEqual(
            [i for i in items if i["kind"] == "advance"], []
        )
        self.assertTrue(
            any(i["kind"] == "transition" for i in items)
        )
        diag = runtime.diagnostics(timeout_ms=2000)
        ticks_paused = diag["auto"]["ticks_executed"]
        clock.advance_ms(50)
        time.sleep(0.03)
        self.assertEqual(
            runtime.diagnostics(timeout_ms=2000)["auto"]["ticks_executed"],
            ticks_paused,
        )
        with self.assertRaises(DeviceEventBridgeError) as hold_ctx:
            runtime.recover(timeout_ms=3000)
        self.assertEqual(hold_ctx.exception.code, "device_interrupted")
        runtime.resubscribe_native(timeout_ms=3000)
        wake = runtime.native_event(
            seq.next(source="appkit", kind="did_wake"), timeout_ms=3000
        )
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertTrue(
            self._wait_until(lambda: runtime.auto_state == "running", 1.0)
        )
        diag_wake = runtime.diagnostics(timeout_ms=2000)
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertGreaterEqual(
            diag_wake["auto"]["baseline_resets"], 3
        )
        wake_items = runtime.poll_output(timeout_ms=0, max_items=64)
        self.assertTrue(
            any(i["kind"] == "transition" for i in wake_items)
        )
        # No stale old audio items; new gen advances only after full interval.
        clock.advance_ms(10)
        new_item = self._collect_until(runtime, 1)[0]
        self.assertEqual(new_item["kind"], "advance")
        self.assertGreaterEqual(new_item["generation"], 3)
        self.assertEqual(new_item["lip_value"], 0.0)
        runtime.poll_output(timeout_ms=0, max_items=64)

        # Helper reliability loss fail-closed with auto: safety terminal
        # receipt preserved, old normal output purged, explicit recover
        # resets baseline for a new generation without auto playback replay.
        self._start_playback(runtime, "v16-loss")
        for _ in range(3):
            clock.advance_ms(10)
            time.sleep(0.01)
        self.assertTrue(
            self._wait_until(lambda: runtime.output_pending >= 2, 1.0)
        )
        with self.assertRaises(DeviceEventBridgeError) as loss_ctx:
            runtime.native_event(
                seq.next(
                    source="synthetic_lifecycle",
                    kind="reliability_lost",
                    reason="v16_loss_fixture",
                ),
                timeout_ms=2000,
            )
        self.assertEqual(
            loss_ctx.exception.code, "event_reliability_lost"
        )
        self.assertTrue(runtime.bridge_failed)
        self.assertEqual(runtime.device_state, "interrupted")
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertNotEqual(runtime.auto_state, "running")
        loss_items = runtime.poll_output(timeout_ms=0, max_items=64)
        self.assertEqual(
            [i for i in loss_items if i["kind"] == "advance"], []
        )
        critical_receipts: List[Dict[str, object]] = []
        for item in loss_items:
            for receipt in item.get("terminal_receipts", []):
                if isinstance(receipt, dict):
                    critical_receipts.append(receipt)
        self.assertTrue(
            any(
                int(r.get("consumed_frames", 0)) > 0
                and r.get("state") == "interrupted"
                for r in critical_receipts
            )
        )
        recovered = runtime.recover(timeout_ms=3000)
        self.assertEqual(recovered["state"], "running")
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertTrue(
            self._wait_until(lambda: runtime.auto_state == "running", 1.0)
        )
        recovered_gen = runtime.diagnostics(timeout_ms=2000)["snapshot"][
            "generation"
        ]
        recovered_items = runtime.poll_output(timeout_ms=0, max_items=64)
        self.assertTrue(
            any(
                i["kind"] == "transition"
                and i["generation"] == recovered_gen
                for i in recovered_items
            )
        )
        clock.advance_ms(10)
        resumed = self._collect_until(runtime, 1)[0]
        self.assertEqual(resumed["generation"], recovered_gen)
        self.assertEqual(resumed["device_clock_ms"], 10)
        self.assertEqual(resumed["kind"], "advance")
        self.assertEqual(resumed["lip_value"], 0.0)
        self.assertIsNone(runtime.current_handle)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_native_notification_priority_and_command_pressure_fairness(
        self,
    ) -> None:
        # Native notification arriving while auto is due is processed first
        # (generation reset prevents an old-generation auto burst).
        clock = _FakeClock(9000.0)
        _pool, device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        helper = runtime.bridge._helper
        self.assertIsNotNone(helper)
        assert helper is not None and helper.stdin is not None
        entered = threading.Event()
        release = threading.Event()
        original_set_voice = device.set_voice_enabled

        def blocking_set_voice(enabled: object, **kwargs: object) -> object:
            entered.set()
            release.wait(2.0)
            return original_set_voice(enabled, **kwargs)  # type: ignore[arg-type]

        device.set_voice_enabled = blocking_set_voice  # type: ignore[method-assign]
        try:
            blocked = runtime.submit_set_voice_enabled(True, timeout_ms=3000)
            self.assertTrue(entered.wait(1.0))
            raw = _raw(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="synthetic-v16-native-priority",
                deviceName="Synthetic V16 Output",
                alive=True,
                streamActive=True,
                sequence=7,
                observedMs=70,
            )
            helper.stdin.write(
                (
                    json.dumps({"op": "inject_synthetic", "raw": raw})
                    + "\n"
                ).encode("utf-8")
            )
            helper.stdin.flush()
            readable, _, _ = select.select(
                [helper.stdout], [], [], 1.0
            )
            self.assertTrue(bool(readable))
            clock.advance_ms(10)
            release.set()
            blocked.result(timeout_ms=3000)
            device.set_voice_enabled = original_set_voice  # type: ignore[method-assign]
            self.assertTrue(
                self._wait_until(
                    lambda: str(runtime.route_id).startswith("route-"), 2.0
                )
            )
            items = self._collect_until(runtime, 1)
            self.assertEqual(items[0]["kind"], "transition")
            self.assertTrue(items[0]["critical"])
            self.assertEqual(items[0]["generation"], 2)
            self.assertNotEqual(items[0]["outcome"], "stale_generation")
            diag = runtime.diagnostics(timeout_ms=2000)
            self.assertEqual(diag["auto"]["ticks_executed"], 0)
            self.assertGreaterEqual(diag["auto"]["generation_resets"], 1)
            # New generation advances after its fresh baseline interval.
            clock.advance_ms(10)
            new_tick = self._collect_until(runtime, 1)[-1]
            self.assertEqual(new_tick["kind"], "advance")
            self.assertEqual(new_tick["generation"], 2)
            self.assertEqual(new_tick["device_clock_ms"], 10)
        finally:
            release.set()
            device.set_voice_enabled = original_set_voice  # type: ignore[method-assign]
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

        # Sustained normal-command pressure real wall clock: auto progresses,
        # commands progress, and close preempts promptly.
        clock2 = _FakeClock(10000.0)
        _pool2, _device2, runtime2 = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=4,
            auto_long_pause_ms=1000,
            max_output_pending=64,
            idle_poll_ms=1,
            max_pending_commands=64,
            monotonic_fn=clock2,
        )
        runtime2.start(timeout_ms=5000)
        self._wait_running(runtime2)
        runtime2.diagnostics(timeout_ms=2000)
        flood_stop = threading.Event()
        submitted: List[object] = []
        errors: List[BaseException] = []

        def producer() -> None:
            while not flood_stop.is_set():
                try:
                    task = runtime2.submit_set_voice_enabled(
                        True, timeout_ms=1000
                    )
                    submitted.append(task)
                except VoiceRuntimeError as exc:
                    if exc.code not in (
                        "runtime_queue_full",
                        "runtime_closed",
                        "runtime_stopped",
                        "runtime_revoked",
                    ):
                        errors.append(exc)
                        break
                except BaseException as exc:
                    errors.append(exc)
                    break
                # Advance fake clock in pairs; worker fairness must let auto
                # and normal commands both progress.
                clock2.advance_ms(10)
                time.sleep(0.001)

        thread = threading.Thread(target=producer)
        thread.start()
        time.sleep(0.12)
        before_close = runtime2.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(before_close["auto"]["ticks_executed"], 2)
        self.assertGreaterEqual(
            before_close["counters"]["normal_processed"], 1
        )
        flood_stop.set()
        close_started = time.monotonic()
        closed = runtime2.close(timeout_ms=3000)
        close_elapsed = time.monotonic() - close_started
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertTrue(closed["closed"])
        self.assertTrue(closed["cleanup_ok"])
        self.assertTrue(closed["worker_exited"])
        self.assertLess(close_elapsed, 1.5)
        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(submitted), 1)

    def test_short_real_wall_clock_autonomous_progress_and_cleanup(
        self,
    ) -> None:
        _pool, device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=4,
            auto_long_pause_ms=1000,
            max_output_pending=128,
            idle_poll_ms=2,
        )
        runtime.start(timeout_ms=5000)
        self.assertEqual(
            runtime.diagnostics(timeout_ms=2000)["auto"]["clock_source"],
            "time.monotonic",
        )
        self._start_playback(runtime, "v16-wall")
        items: List[Dict[str, object]] = []
        terminal_receipt: Optional[Dict[str, object]] = None
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            batch = runtime.poll_output(timeout_ms=50, max_items=64)
            items.extend(batch)
            for item in batch:
                if item.get("kind") == "terminal":
                    receipts = item.get("terminal_receipts")
                    if isinstance(receipts, list) and receipts:
                        terminal_receipt = receipts[0]  # type: ignore[assignment]
            if terminal_receipt is not None and len(items) >= 8:
                break
        self.assertIsNotNone(terminal_receipt)
        self.assertIsNotNone(terminal_receipt)
        self.assertEqual(terminal_receipt["state"], "completed")
        self.assertGreater(int(terminal_receipt["consumed_frames"]), 0)
        advances = [i for i in items if i["kind"] == "advance"]
        self.assertGreaterEqual(len(advances), 5)
        self.assertTrue(any(i["lip_value"] > 0.0 for i in advances))
        self.assertTrue(
            any(i["rendered_frames_24k_delta"] > 0 for i in advances)
        )
        clocks = [int(i["device_clock_ms"]) for i in advances]
        self.assertEqual(clocks, sorted(clocks))
        self.assertEqual(clocks[-1] - clocks[0], 10 * (len(clocks) - 1))
        times = [float(i["monotonic_time_s"]) for i in advances]
        self.assertEqual(times, sorted(times))
        terminal_items = [i for i in items if i["kind"] == "terminal"]
        self.assertEqual(terminal_items[-1]["lip_value"], 0.0)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["fault_code"], None)
        self.assertGreaterEqual(diag["auto"]["ticks_executed"], 5)
        self.assertLess(diag["auto"]["max_lateness_s"], 1.0)
        self.assertEqual(runtime.current_handle, None)
        close_result = runtime.close(timeout_ms=5000)
        self.assertTrue(close_result["cleanup_ok"])
        self.assertTrue(close_result["worker_exited"])
        self.assertFalse(runtime.worker_thread_alive)
        self.assertTrue(device.closed)
        bridge_close = close_result["bridge_close"]
        self.assertTrue(bridge_close["helper_exited"])
        self.assertEqual(bridge_close["helper_exit_code"], 0)
        self.assertTrue(bridge_close["pipes_closed"])
        self.assertFalse(bridge_close["helper_forced_kill"])

    def test_stop_and_close_purge_old_normal_output_only(self) -> None:
        clock = _FakeClock(12000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        self._start_playback(runtime, "v16-stop")
        for _ in range(3):
            clock.advance_ms(10)
            time.sleep(0.01)
        self.assertTrue(
            self._wait_until(lambda: runtime.output_pending >= 2, 1.0)
        )
        stopped = runtime.stop(timeout_ms=3000)
        self.assertEqual(stopped["state"], "stopped")
        self.assertTrue(stopped["cleanup_ok"])
        self.assertEqual(runtime.auto_state, "stopped")
        stopped_items = runtime.poll_output(timeout_ms=0, max_items=64)
        # No old normal advance item may be returned at or after stop;
        # retained critical terminal/transition receipts are allowed.
        self.assertEqual(
            [i for i in stopped_items if i["kind"] == "advance"], []
        )
        self.assertTrue(
            any(
                i["kind"] in ("terminal", "transition")
                and i["critical"]
                for i in stopped_items
            )
        )
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag["output"]["stale_dropped"], 1)
        close_result = runtime.close(timeout_ms=5000)
        self.assertTrue(close_result["cleanup_ok"])
        self.assertTrue(close_result["worker_exited"])
        self.assertEqual(runtime.auto_state, "closed")
        self.assertEqual(runtime.poll_output(timeout_ms=0, max_items=64), [])

    def test_auto_constructor_validation_and_reentrant_callbacks(self) -> None:
        pool = _TransportPool(options=_options(), segment_ms=100)
        device = pool.device(
            device_id="v16-validate-device",
            session_id="v16-validate-session",
            scope_id="v16-validate-scope",
        )
        invalid_kwargs: List[Dict[str, object]] = [
            {"auto_advance": 1},
            {"auto_tick_ms": 0},
            {"auto_tick_ms": 1001},
            {"auto_tick_ms": True},
            {"auto_max_catchup_ticks": -1},
            {"auto_max_catchup_ticks": 65},
            {"auto_max_catchup_ticks": True},
            {"auto_long_pause_ms": 0},
            {"auto_long_pause_ms": 600001},
            {"max_output_pending": 0},
            {"max_output_pending": 4097},
            {"monotonic_fn": 3},
        ]
        for kwargs in invalid_kwargs:
            with self.assertRaises((TypeError, ValueError)):
                DeviceVoiceRuntime(device, **kwargs)
        self.assertFalse(device.closed)

        clock = _FakeClock(14000.0)
        reentrant_codes: List[str] = []
        runtime_holder: List[DeviceVoiceRuntime] = []
        attempted: List[str] = []

        def observer(_frame: object, _meta: object) -> None:
            if len(attempted) >= 2 or not runtime_holder:
                return
            runtime = runtime_holder[0]
            for operation, call in (
                (
                    "poll_output",
                    lambda: runtime.poll_output(
                        timeout_ms=0, max_items=1
                    ),
                ),
                ("resume_auto", lambda: runtime.resume_auto()),
            ):
                if operation in attempted:
                    continue
                attempted.append(operation)
                try:
                    call()
                except VoiceRuntimeError as exc:
                    reentrant_codes.append(exc.code)

        options = _options(observer)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=16,
            idle_poll_ms=1,
            monotonic_fn=clock,
            options=options,
        )
        runtime_holder.append(runtime)
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        self._start_playback(runtime, "v16-reentrant")
        clock.advance_ms(10)
        self.assertTrue(
            self._wait_until(
                lambda: len(reentrant_codes) >= 2, timeout_s=2.0
            )
        )
        self.assertEqual(reentrant_codes, ["runtime_reentrant", "runtime_reentrant"])
        self.assertEqual(sorted(attempted), ["poll_output", "resume_auto"])
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(
            diag["auto"]["ticks_executed"], 1
        )
        self.assertEqual(diag["auto"]["fault_code"], None)
        self.assertGreaterEqual(
            diag["counters"]["rejected_reentrant"], 2
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_auto_tick_exception_suspends_until_explicit_resume(self) -> None:
        clock = _FakeClock(15000.0)
        _pool, device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=16,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        original_advance = device.advance_output
        fail_once = {"armed": True}

        def flaky_advance(*args: object, **kwargs: object) -> object:
            if fail_once["armed"]:
                fail_once["armed"] = False
                raise RuntimeError("synthetic_auto_tick_failure")
            return original_advance(*args, **kwargs)  # type: ignore[arg-type]

        device.advance_output = flaky_advance  # type: ignore[method-assign]
        try:
            runtime.start(timeout_ms=5000)
            self._wait_running(runtime)
            runtime.diagnostics(timeout_ms=2000)
            clock.advance_ms(10)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime.auto_state == "suspended", 2.0
                )
            )
            faulted = runtime.diagnostics(timeout_ms=2000)
            self.assertEqual(
                faulted["auto"]["fault_code"], "auto_advance_failed"
            )
            self.assertEqual(faulted["auto"]["tick_errors"], 1)
            self.assertGreaterEqual(faulted["auto"]["faults"], 1)
            self.assertTrue(faulted["auto"]["resume_required"])
            self.assertEqual(runtime.output_pending, 0)
            # Suspended auto does not advance even when the clock moves.
            clock.advance_ms(30)
            time.sleep(0.02)
            self.assertEqual(
                runtime.diagnostics(timeout_ms=2000)["auto"][
                    "ticks_executed"
                ],
                0,
            )
            resumed = runtime.resume_auto()
            self.assertTrue(resumed["ok"])
            self.assertEqual(resumed["state"], "running")
            self.assertTrue(resumed["fault_cleared"])
            self.assertTrue(
                self._wait_until(
                    lambda: runtime.auto_state == "running", 1.0
                )
            )
            clock.advance_ms(10)
            items = self._collect_until(runtime, 1)
            advance_item = next(
                item for item in items if item["kind"] == "advance"
            )
            self.assertEqual(advance_item["device_clock_ms"], 10)
            self.assertEqual(advance_item["generation"], 1)
            final_diag = runtime.diagnostics(timeout_ms=2000)
            self.assertEqual(final_diag["auto"]["fault_code"], None)
            self.assertEqual(final_diag["auto"]["ticks_executed"], 1)
        finally:
            device.advance_output = original_advance  # type: ignore[method-assign]
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_v13_per_tick_consumed_frames_actual_and_cross_playback_isolated(
        self,
    ) -> None:
        clock = _FakeClock(200.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)

        # Silence-only rendered tick (no playback): actual source consumed=0.
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime, clock)
        silence_items = runtime.poll_output(timeout_ms=200, max_items=16)
        silence_adv = [
            item for item in silence_items if item["kind"] == "advance"
        ]
        self.assertGreaterEqual(len(silence_adv), 1)
        silence = silence_adv[-1]
        self.assertGreater(silence["rendered_frames_24k_delta"], 0)
        self.assertEqual(silence["consumed_frames_delta"], 0)
        self.assertEqual(silence["terminal_consumed_frames_total"], 0)
        self.assertEqual(silence["lip_value"], 0.0)

        # Active playback: per tick actual consumed source frames are nonzero,
        # bounded by that tick's rendered frame budget and sum to the receipt.
        handle_a = runtime.start_text_turn(
            "consume-a", timeout_ms=3000
        )
        runtime.append_text_segment(
            "SYNTH_V16_CONSUME", "seg-a", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        active_items: List[Dict[str, object]] = []
        for _ in range(16):
            self._tick_auto(runtime, clock, 1)
            active_items.extend(
                runtime.poll_output(timeout_ms=100, max_items=64)
            )
            if any(
                item["kind"] == "terminal" for item in active_items
            ):
                break
        self.assertIsNotNone(handle_a)
        advance_items = [
            item for item in active_items if item["kind"] == "advance"
        ]
        terminal_items = [
            item for item in active_items if item["kind"] == "terminal"
        ]
        self.assertGreaterEqual(len(advance_items), 5)
        self.assertGreaterEqual(len(terminal_items), 1)
        for item in advance_items:
            consumed = int(item["consumed_frames_delta"])
            rendered = int(item["rendered_frames_24k_delta"])
            self.assertGreaterEqual(consumed, 0)
            self.assertLessEqual(consumed, rendered)
            self.assertLessEqual(rendered, 240)
        self.assertTrue(
            any(int(item["consumed_frames_delta"]) > 0 for item in advance_items)
        )
        receipt_a = terminal_items[-1]["terminal_receipts"][0]
        self.assertEqual(receipt_a["state"], "completed")
        self.assertEqual(receipt_a["generation"], handle_a.generation)
        self.assertEqual(receipt_a["playback_id"], handle_a.playback_id)
        self.assertEqual(
            sum(
                int(item["consumed_frames_delta"])
                for item in advance_items
            ),
            int(receipt_a["consumed_frames"]),
        )
        self.assertEqual(terminal_items[-1]["lip_value"], 0.0)
        self.assertEqual(
            advance_items[-1]["terminal_consumed_frames_total"],
            int(receipt_a["consumed_frames"]),
        )
        self.assertTrue(
            all(
                item["terminal_consumed_frames_total"] == 0
                for item in advance_items[:-1]
            )
        )

        # Cancelled playback: its consumed frames sum to its cancelled
        # receipt and must not leak into the next playback's first tick.
        handle_b = runtime.start_text_turn(
            "consume-b", timeout_ms=3000
        )
        runtime.append_text_segment(
            "SYNTH_V16_CONSUME", "seg-b", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        b_items: List[Dict[str, object]] = []
        for _ in range(2):
            self._tick_auto(runtime, clock, 1)
            b_items.extend(
                runtime.poll_output(timeout_ms=100, max_items=64)
            )
        b_consumed = sum(
            int(item["consumed_frames_delta"])
            for item in b_items
            if item["kind"] == "advance"
        )
        self.assertGreater(b_consumed, 0)
        self.assertTrue(
            runtime.cancel_playback(
                reason="consume_cancel", timeout_ms=3000
            )
        )
        cancel_items = runtime.poll_output(
            timeout_ms=200, max_items=64
        )
        cancel_receipts = self._flatten_receipts(cancel_items)
        cancel_receipt = next(
            r
            for r in cancel_receipts
            if r.get("playback_id") == handle_b.playback_id
            and r.get("generation") == handle_b.generation
        )
        self.assertEqual(cancel_receipt["state"], "cancelled")
        self.assertEqual(
            int(cancel_receipt["consumed_frames"]), b_consumed
        )
        self.assertEqual(
            [i for i in cancel_items if i["kind"] == "advance"], []
        )

        # Start next playback immediately (no idle tick between cancel and
        # new playback); its first tick reports only its own actual fetch.
        handle_c = runtime.start_text_turn(
            "consume-c", timeout_ms=3000
        )
        runtime.append_text_segment(
            "SYNTH_V16_CONSUME", "seg-c", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        self._tick_auto(runtime, clock, 1)
        c_items = runtime.poll_output(timeout_ms=200, max_items=64)
        c_adv = [
            item for item in c_items if item["kind"] == "advance"
        ]
        self.assertGreaterEqual(len(c_adv), 1)
        c_first = c_adv[-1]
        self.assertGreater(int(c_first["consumed_frames_delta"]), 0)
        self.assertLessEqual(int(c_first["consumed_frames_delta"]), 240)
        self.assertLessEqual(
            int(c_first["consumed_frames_delta"]),
            int(c_first["rendered_frames_24k_delta"]),
        )
        self.assertNotEqual(
            int(c_first["consumed_frames_delta"]),
            b_consumed + int(c_first["consumed_frames_delta"]),
        )
        self.assertIsNotNone(handle_c)

        diag = runtime.diagnostics(timeout_ms=2000)
        consumption = diag["device"]["consumption"]
        self.assertIn(
            "terminal_receipt_consumed_frames_total", consumption
        )
        self.assertEqual(
            consumption["terminal_receipt_consumed_frames_by_state"][
                "completed"
            ],
            int(receipt_a["consumed_frames"]),
        )
        self.assertEqual(
            consumption["terminal_receipt_consumed_frames_by_state"][
                "cancelled"
            ],
            b_consumed,
        )
        self.assertEqual(
            consumption["terminal_receipt_consumed_frames_total"],
            int(receipt_a["consumed_frames"]) + b_consumed,
        )
        current = diag["device"]["current_session"]["duplex"]
        self.assertGreaterEqual(
            current["rendered_source_frames_total"], b_consumed
        )
        self.assertIsNotNone(current["last_step"])
        self.assertLessEqual(
            current["last_step"]["source_frames_24k"], 240
        )
        self.assertTrue(
            runtime.close(timeout_ms=5000)["cleanup_ok"]
        )

    def test_consecutive_lifecycle_unread_receipts_preserved_and_unique(
        self,
    ) -> None:
        options = _options()
        options["max_turn_receipts"] = 32
        clock = _FakeClock(3000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=256,
            idle_poll_ms=1,
            monotonic_fn=clock,
            options=options,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        seq = _RawSeq()

        def active(turn_id: str) -> object:
            handle = self._start_playback(runtime, turn_id)
            self._tick_auto(runtime, clock, 2)
            self.assertGreater(runtime.current_mouth, 0.0)
            return handle

        expected: List[Tuple[object, str, str]] = []
        # 1) Route switch while active.
        h1 = active("life-route")
        route = runtime.native_event(
            _raw(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="synthetic-life-a",
                deviceName="Synthetic Life Output",
                alive=True,
                streamActive=True,
            ),
            timeout_ms=3000,
        )
        self.assertEqual(route[0]["outcome"], "applied")
        expected.append((h1, "interrupted", "route_switch"))
        # 2) Same-name reconnect while active.
        h2 = active("life-reconnect")
        reconnect = runtime.native_event(
            _raw(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="synthetic-life-a2",
                deviceName="Synthetic Life Output",
                alive=True,
                streamActive=True,
            ),
            timeout_ms=3000,
        )
        self.assertEqual(reconnect[0]["kind"], "same_name_reconnect")
        self.assertEqual(reconnect[0]["outcome"], "applied")
        expected.append((h2, "interrupted", "same_id_reconnect"))
        # 3) System interrupt hold + resubscribe/wake creates new generation.
        h3 = active("life-interrupt")
        irq = runtime.native_event(
            seq.next(source="appkit", kind="will_sleep"),
            timeout_ms=3000,
        )
        self.assertEqual(irq[0]["kind"], "system_interrupt")
        expected.append((h3, "interrupted", "macos_will_sleep"))
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state in (
                    "paused_device", "paused_bridge_failure"
                ),
                1.0,
            )
        )
        runtime.resubscribe_native(timeout_ms=3000)
        wake = runtime.native_event(
            seq.next(source="appkit", kind="did_wake"),
            timeout_ms=3000,
        )
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state == "running", 1.0
            )
        )
        # 4) Explicit cancel in new generation.
        h4 = active("life-cancel")
        self.assertTrue(
            runtime.cancel_playback(
                reason="life_cancel", timeout_ms=3000
            )
        )
        expected.append((h4, "cancelled", "life_cancel"))
        # 5) Natural completion in same generation.
        h5 = self._start_playback(runtime, "life-complete")
        for _ in range(24):
            self._tick_auto(runtime, clock, 1)
            if runtime.current_handle is None:
                break
        self.assertIsNone(runtime.current_handle)
        expected.append((h5, "completed", "completed"))
        # 6) Close while a playback is active.
        h6 = active("life-close")
        close_result = runtime.close(timeout_ms=5000)
        self.assertTrue(close_result["cleanup_ok"])
        expected.append((h6, "cancelled", "device_closed"))

        items = runtime.poll_output(timeout_ms=0, max_items=256)
        self.assertGreaterEqual(len(items), len(expected))
        self.assertTrue(all(bool(item["critical"]) for item in items))
        self.assertFalse(
            any(item["kind"] == "advance" for item in items)
        )
        for item in items:
            receipts = item.get("terminal_receipts")
            if isinstance(receipts, list):
                self.assertLessEqual(len(receipts), 1)
        receipts = self._flatten_receipts(items)
        keys = [
            (int(r["generation"]), int(r["playback_id"]))
            for r in receipts
        ]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(len(receipts), len(expected))
        by_key = {
            (int(r["generation"]), int(r["playback_id"])): r
            for r in receipts
        }
        for handle, state, reason in expected:
            key = (handle.generation, handle.playback_id)
            self.assertIn(key, by_key)
            receipt = by_key[key]
            self.assertEqual(receipt["state"], state)
            self.assertEqual(receipt["reason"], reason)
            self.assertEqual(receipt["turn_id"], handle.turn_id)
            self.assertEqual(receipt["terminal"], True)
            self.assertGreater(int(receipt["consumed_frames"]), 0)
            self.assertEqual(
                by_key[key],
                receipt,
            )
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(diag["auto"]["fault_code"], None)
        self.assertGreaterEqual(
            diag["output"]["stale_dropped"], 1
        )
        self.assertGreaterEqual(
            diag["output"]["receipts"]["preserved_total"], 1
        )
        self.assertEqual(diag["output"]["critical_evicted"], 0)
        self.assertEqual(runtime.auto_state, "closed")

    def test_non_tick_receipt_paths_vad_voice_disable_bridge_and_commands(
        self,
    ) -> None:
        clock = _FakeClock(4000.0)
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
        _pool, _device, vad_runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
            options=options,
        )
        from test_voice_session import utterance_pcm

        vad_runtime.start(timeout_ms=5000)
        self._wait_running(vad_runtime)
        vad_runtime.diagnostics(timeout_ms=2000)
        vad_handle = vad_runtime.start_text_turn(
            "vad-barge", arm_barge_in=True, timeout_ms=3000
        )
        vad_runtime.append_text_segment(
            "SYNTH_V16_VAD", "seg-vad", timeout_ms=3000
        )
        vad_runtime.end_text_input(timeout_ms=3000)
        vad_runtime.push_input(b"\x00\x00" * 160, timeout_ms=3000)
        self._tick_auto(vad_runtime, clock, 2)
        self.assertGreater(vad_runtime.current_mouth, 0.0)
        vad_runtime.push_input(utterance_pcm(), timeout_ms=3000)
        for _ in range(20):
            self._tick_auto(vad_runtime, clock, 1)
            if vad_runtime.current_handle is None:
                break
        self.assertIsNone(vad_runtime.current_handle)
        vad_items = vad_runtime.poll_output(
            timeout_ms=100, max_items=64
        )
        vad_receipts = self._flatten_receipts(vad_items)
        barge = next(
            r for r in vad_receipts if r.get("reason") == "barge_in"
        )
        self.assertEqual(barge["state"], "interrupted")
        self.assertEqual(barge["generation"], vad_handle.generation)
        self.assertEqual(barge["playback_id"], vad_handle.playback_id)
        self.assertEqual(barge["turn_id"], vad_handle.turn_id)
        self.assertGreater(int(barge["consumed_frames"]), 0)
        self.assertEqual(vad_runtime.current_mouth, 0.0)
        self.assertTrue(vad_runtime.close(timeout_ms=5000)["cleanup_ok"])

        # Voice disable terminates active playback safely with a receipt.
        clock2 = _FakeClock(4500.0)
        _pool2, _device2, voice_runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock2,
        )
        voice_runtime.start(timeout_ms=5000)
        self._wait_running(voice_runtime)
        voice_runtime.diagnostics(timeout_ms=2000)
        voice_handle = self._start_playback(voice_runtime, "voice-disable")
        self._tick_auto(voice_runtime, clock2, 2)
        voice_runtime.set_voice_enabled(False, timeout_ms=3000)
        self.assertIsNone(voice_runtime.current_handle)
        self.assertEqual(voice_runtime.current_mouth, 0.0)
        voice_items = voice_runtime.poll_output(
            timeout_ms=0, max_items=64
        )
        self.assertFalse(
            any(item["kind"] == "advance" for item in voice_items)
        )
        voice_receipts = self._flatten_receipts(voice_items)
        self.assertEqual(len(voice_receipts), 1)
        disabled_receipt = voice_receipts[0]
        self.assertEqual(disabled_receipt["state"], "cancelled")
        self.assertEqual(disabled_receipt["reason"], "voice_disabled")
        self.assertEqual(
            disabled_receipt["generation"], voice_handle.generation
        )
        self.assertEqual(
            disabled_receipt["playback_id"], voice_handle.playback_id
        )
        self.assertGreater(
            int(disabled_receipt["consumed_frames"]), 0
        )
        clock2.advance_ms(10)
        self.assertTrue(
            self._wait_until(
                lambda: voice_runtime.auto_state == "suspended", 1.0
            )
        )
        self.assertEqual(
            voice_runtime.diagnostics(timeout_ms=2000)["auto"][
                "fault_code"
            ],
            "auto_advance_failed",
        )
        after_fault_items = voice_runtime.poll_output(
            timeout_ms=0, max_items=64
        )
        self.assertEqual(self._flatten_receipts(after_fault_items), [])
        voice_runtime.set_voice_enabled(True, timeout_ms=3000)
        self.assertEqual(
            voice_runtime.resume_auto()["state"], "running"
        )
        self.assertTrue(voice_runtime.close(timeout_ms=5000)["cleanup_ok"])

        # Bridge reliability loss (non-auto-tick terminal end).
        clock3 = _FakeClock(5000.0)
        _pool3, _device3, bridge_runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock3,
        )
        bridge_runtime.start(timeout_ms=5000)
        self._wait_running(bridge_runtime)
        bridge_runtime.diagnostics(timeout_ms=2000)
        bridge_handle = self._start_playback(
            bridge_runtime, "bridge-loss"
        )
        self._tick_auto(bridge_runtime, clock3, 2)
        seq = _RawSeq()
        with self.assertRaises(DeviceEventBridgeError) as loss_ctx:
            bridge_runtime.native_event(
                seq.next(
                    source="synthetic_lifecycle",
                    kind="reliability_lost",
                    reason="synthetic_loss",
                ),
                timeout_ms=3000,
            )
        self.assertEqual(
            loss_ctx.exception.code, "event_reliability_lost"
        )
        bridge_items = bridge_runtime.poll_output(
            timeout_ms=0, max_items=64
        )
        self.assertFalse(
            any(item["kind"] == "advance" for item in bridge_items)
        )
        bridge_receipts = self._flatten_receipts(bridge_items)
        self.assertEqual(len(bridge_receipts), 1)
        loss_receipt = bridge_receipts[0]
        self.assertEqual(loss_receipt["state"], "interrupted")
        self.assertEqual(
            loss_receipt["generation"], bridge_handle.generation
        )
        self.assertEqual(
            loss_receipt["playback_id"], bridge_handle.playback_id
        )
        self.assertIn("reliability_lost", loss_receipt["reason"])
        self.assertGreater(int(loss_receipt["consumed_frames"]), 0)
        self.assertNotEqual(bridge_runtime.auto_state, "running")
        self.assertEqual(bridge_runtime.current_mouth, 0.0)
        self.assertTrue(
            bridge_runtime.close(timeout_ms=5000)["cleanup_ok"]
        )

        # Explicit terminal commands stop / revoke / close with active
        # playback each produce their own cancelled receipt.
        for index, operation in enumerate(("stop", "revoke", "close")):
            command_clock = _FakeClock(6000.0 + index * 100.0)
            _p, _d, command_runtime = self._make(
                auto_advance=True,
                auto_tick_ms=10,
                auto_max_catchup_ticks=2,
                auto_long_pause_ms=100,
                max_output_pending=64,
                idle_poll_ms=1,
                monotonic_fn=command_clock,
            )
            command_runtime.start(timeout_ms=5000)
            self._wait_running(command_runtime)
            command_runtime.diagnostics(timeout_ms=2000)
            command_handle = self._start_playback(
                command_runtime, "cmd-" + operation
            )
            self._tick_auto(command_runtime, command_clock, 2)
            if operation == "stop":
                result = command_runtime.stop(timeout_ms=3000)
                expected_reason = "device_stopped"
            elif operation == "revoke":
                result = command_runtime.revoke(
                    "v16_command_revoke", timeout_ms=3000
                )
                expected_reason = "v16_command_revoke"
            else:
                result = command_runtime.close(timeout_ms=5000)
                expected_reason = "device_closed"
            self.assertEqual(result.get("cleanup_ok"), True)
            command_items = command_runtime.poll_output(
                timeout_ms=0, max_items=64
            )
            self.assertFalse(
                any(item["kind"] == "advance" for item in command_items)
            )
            command_receipts = self._flatten_receipts(command_items)
            self.assertEqual(len(command_receipts), 1)
            receipt = command_receipts[0]
            self.assertEqual(receipt["state"], "cancelled")
            self.assertEqual(receipt["reason"], expected_reason)
            self.assertEqual(
                receipt["generation"], command_handle.generation
            )
            self.assertEqual(
                receipt["playback_id"], command_handle.playback_id
            )
            self.assertGreater(int(receipt["consumed_frames"]), 0)
            if not command_runtime.closed:
                closed = command_runtime.close(timeout_ms=5000)
                self.assertTrue(closed["cleanup_ok"])
                self.assertEqual(
                    command_runtime.poll_output(
                        timeout_ms=0, max_items=16
                    ),
                    [],
                )

    def test_unconsumed_critical_hard_cap_bounded_and_explicit_failure(
        self,
    ) -> None:
        clock = _FakeClock(7000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=2,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        for index in range(5):
            if runtime.auto_state == "suspended":
                break
            self._start_playback(runtime, "cap-%d" % index)
            if runtime.output_pending < 2:
                self._tick_auto(runtime, clock, 1)
            runtime.native_event(
                _raw(
                    source="coreaudio",
                    kind="property_changed",
                    selector="default_output",
                    deviceUID="synthetic-cap-%d" % index,
                    deviceName="Synthetic Cap %d" % index,
                    alive=True,
                    streamActive=True,
                ),
                timeout_ms=3000,
            )
        self.assertTrue(
            self._wait_until(
                lambda: runtime.auto_state == "suspended", 1.0
            )
        )
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertEqual(
            diag["auto"]["fault_code"], "output_critical_overflow"
        )
        self.assertGreaterEqual(diag["auto"]["faults"], 1)
        self.assertGreaterEqual(
            diag["output"]["critical_evicted"], 1
        )
        self.assertGreaterEqual(diag["output"]["faults"], 1)
        self.assertLessEqual(
            diag["output"]["queue"]["current"], 2
        )
        self.assertLessEqual(diag["output"]["queue"]["peak"], 2)
        self.assertGreaterEqual(
            diag["output"]["receipts"]["dropped_overflow_total"], 1
        )
        self.assertGreaterEqual(
            diag["output"]["receipts"]["dropped"], 1
        )
        items = runtime.poll_output(timeout_ms=0, max_items=64)
        self.assertLessEqual(len(items), 2)
        self.assertTrue(
            all(bool(item["critical"]) for item in items)
        )
        receipts = self._flatten_receipts(items)
        keys = [
            (int(r["generation"]), int(r["playback_id"]))
            for r in receipts
        ]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(runtime.resume_auto()["state"], "running")
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])
        self.assertEqual(runtime.auto_state, "closed")

    def test_active_playback_faults_end_playback_clear_old_output_and_resume_idle(
        self,
    ) -> None:
        cases = (
            ("long_pause", "auto_long_pause"),
            ("regression", "auto_clock_regression"),
            ("invalid_clock", "auto_clock_invalid"),
            ("advance_exception", "auto_advance_failed"),
        )
        for index, (kind, expected_fault) in enumerate(cases):
            clock = _FakeClock(8000.0 + index * 100.0)
            _pool, device, runtime = self._make(
                auto_advance=True,
                auto_tick_ms=10,
                auto_max_catchup_ticks=2,
                auto_long_pause_ms=100,
                max_output_pending=64,
                idle_poll_ms=1,
                monotonic_fn=clock,
            )
            original_advance = device.advance_output
            runtime.start(timeout_ms=5000)
            self._wait_running(runtime)
            runtime.diagnostics(timeout_ms=2000)
            handle = self._start_playback(
                runtime, "fault-" + kind
            )
            self._tick_auto(runtime, clock, 2)
            self.assertGreater(runtime.current_mouth, 0.0)
            if kind == "long_pause":
                clock.advance_ms(150.0)
            elif kind == "regression":
                clock.set_ms(clock.value - 0.005)
            elif kind == "invalid_clock":
                clock.set_error(ValueError("synthetic_clock_fault"))
            else:
                fail_once = {"armed": True}

                def flaky_advance(
                    *args: object, **kwargs: object
                ) -> object:
                    if fail_once["armed"]:
                        fail_once["armed"] = False
                        raise RuntimeError("synthetic_advance_failure")
                    return original_advance(*args, **kwargs)  # type: ignore[arg-type]

                device.advance_output = flaky_advance  # type: ignore[method-assign]
                clock.advance_ms(10.0)
            try:
                self.assertTrue(
                    self._wait_until(
                        lambda: runtime.auto_state == "suspended"
                        and runtime.current_handle is None
                        and runtime.current_mouth == 0.0,
                        2.0,
                    ),
                    (kind, runtime.diagnostics(timeout_ms=1000)),
                )
                diag = runtime.diagnostics(timeout_ms=2000)
                self.assertEqual(
                    diag["auto"]["fault_code"], expected_fault
                )
                self.assertEqual(
                    diag["auto"]["state"], "suspended"
                )
                self.assertGreaterEqual(diag["auto"]["faults"], 1)
                self.assertGreaterEqual(
                    diag["output"]["stale_dropped"], 1
                )
                items = runtime.poll_output(
                    timeout_ms=0, max_items=64
                )
                self.assertFalse(
                    any(
                        item["kind"] == "advance" for item in items
                    )
                )
                receipts = self._flatten_receipts(items)
                self.assertEqual(len(receipts), 1)
                receipt = receipts[0]
                self.assertEqual(receipt["state"], "cancelled")
                self.assertTrue(
                    str(receipt["reason"]).startswith(
                        "auto_fault_"
                    )
                )
                self.assertEqual(
                    receipt["generation"], handle.generation
                )
                self.assertEqual(
                    receipt["playback_id"], handle.playback_id
                )
                self.assertEqual(
                    receipt["turn_id"], handle.turn_id
                )
                self.assertGreater(
                    int(receipt["consumed_frames"]), 0
                )
                for item in items:
                    if item["kind"] == "terminal":
                        self.assertEqual(item["lip_value"], 0.0)
                self.assertEqual(runtime.current_mouth, 0.0)
                if kind == "invalid_clock":
                    clock.set_error(None)
                if kind == "advance_exception":
                    device.advance_output = original_advance  # type: ignore[method-assign]
                resumed = runtime.resume_auto()
                self.assertTrue(resumed["ok"])
                self.assertEqual(resumed["fault_cleared"], expected_fault)
                self.assertTrue(
                    self._wait_until(
                        lambda: runtime.auto_state == "running",
                        1.0,
                    )
                )
                self._tick_auto(runtime, clock, 1)
                resumed_items = runtime.poll_output(
                    timeout_ms=100, max_items=32
                )
                adv = [
                    item
                    for item in resumed_items
                    if item["kind"] == "advance"
                ]
                self.assertGreaterEqual(len(adv), 1)
                self.assertEqual(adv[-1]["lip_value"], 0.0)
                self.assertEqual(
                    int(adv[-1]["consumed_frames_delta"]), 0
                )
                self.assertIsNone(runtime.current_handle)
                self.assertEqual(runtime.current_mouth, 0.0)
                self.assertEqual(
                    self._flatten_receipts(resumed_items), []
                )
            finally:
                device.advance_output = original_advance  # type: ignore[method-assign]
                if clock.error is not None:
                    clock.set_error(None)
                self.assertTrue(
                    runtime.close(timeout_ms=5000)["cleanup_ok"]
                )
                self.assertEqual(runtime.auto_state, "closed")

    def test_fault_safe_end_runs_outside_runtime_lock(self) -> None:
        clock = _FakeClock(9000.0)
        _pool, device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=2,
            auto_long_pause_ms=100,
            max_output_pending=32,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = self._start_playback(runtime, "fault-lock")
        self._tick_auto(runtime, clock, 2)
        original_cancel = device.cancel_playback
        entered = threading.Event()
        release = threading.Event()
        threads: List[str] = []

        def blocking_cancel(*args: object, **kwargs: object) -> object:
            entered.set()
            threads.append(threading.current_thread().name)
            release.wait(2.0)
            return original_cancel(*args, **kwargs)  # type: ignore[arg-type]

        device.cancel_playback = blocking_cancel  # type: ignore[method-assign]
        try:
            clock.advance_ms(150.0)
            self.assertTrue(entered.wait(2.0))
            self.assertEqual(threads, ["v15.voice-runtime"])
            polled: List[List[Dict[str, object]]] = []
            poll_thread = threading.Thread(
                target=lambda: polled.append(
                    runtime.poll_output(timeout_ms=0, max_items=4)
                )
            )
            poll_thread.start()
            poll_thread.join(0.5)
            returned_while_cancel_blocked = not poll_thread.is_alive()
            release.set()
            poll_thread.join(1.0)
            self.assertTrue(returned_while_cancel_blocked)
            self.assertEqual(len(polled), 1)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime.auto_state == "suspended"
                    and runtime.current_handle is None
                    and runtime.current_mouth == 0.0,
                    2.0,
                )
            )
            items = runtime.poll_output(timeout_ms=0, max_items=32)
            receipts = self._flatten_receipts(items)
            self.assertEqual(len(receipts), 1)
            self.assertEqual(receipts[0]["state"], "cancelled")
            self.assertEqual(
                receipts[0]["playback_id"], handle.playback_id
            )
            self.assertEqual(runtime.current_mouth, 0.0)
        finally:
            release.set()
            device.cancel_playback = original_cancel  # type: ignore[method-assign]
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_output_items_diagnostics_sanitized_no_raw_content(self) -> None:
        secret = "SYNTH_V16_RAW_SECRET_SHOULD_NOT_APPEAR_12345"
        clock = _FakeClock(11000.0)
        _pool, _device, runtime = self._make(
            auto_advance=True,
            auto_tick_ms=10,
            auto_max_catchup_ticks=4,
            auto_long_pause_ms=1000,
            max_output_pending=64,
            idle_poll_ms=1,
            monotonic_fn=clock,
        )
        runtime.start(timeout_ms=5000)
        self._wait_running(runtime)
        runtime.diagnostics(timeout_ms=2000)
        handle = runtime.start_text_turn("v16-sanitize", timeout_ms=3000)
        runtime.append_text_segment(secret, "seg-secret", timeout_ms=3000)
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        items: List[Dict[str, object]] = []
        for _ in range(24):
            clock.advance_ms(10)
            items.extend(runtime.poll_output(timeout_ms=50, max_items=16))
            if any(i["kind"] == "terminal" for i in items):
                break
        self.assertIsNotNone(handle)
        self.assertTrue(any(i["kind"] == "terminal" for i in items))
        diag = runtime.diagnostics(timeout_ms=2000)
        blob = json.dumps({"items": items, "diag": diag}, sort_keys=True)
        self.assertNotIn(secret, blob)
        self.assertNotIn("seg-secret", json.dumps(
            [i for i in items if i["kind"] == "terminal"]
        ))
        for item in items:
            self.assertNotIn("pcm", item)
            self.assertNotIn("raw", item)
            self.assertNotIn("text", item)
            self.assertEqual(item["schema"], OUTPUT_ITEM_SCHEMA)
            for event in item.get("events", []):
                if isinstance(event, dict):
                    self.assertNotIn("text", event)
        self.assertFalse(diag["output"]["policy"]["raw_content_stored"])
        self.assertFalse(
            diag["config"]["raw_content_stored_in_diagnostics"]
        )
        self.assertEqual(diag["auto"]["schema"], AUTO_DIAGNOSTICS_SCHEMA)
        self.assertEqual(diag["output"]["schema"], OUTPUT_DIAGNOSTICS_SCHEMA)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])


@unittest.skipUnless(HELPER_READY, "V14 offline Swift helper not built")
class DeviceVoiceRuntimeV16CliTests(unittest.TestCase):
    HERE = Path(__file__).resolve().parent
    DEMO = HERE / "demo_v16_voice_runtime.py"
    STABILITY = HERE / "stability_v16.py"

    def _run(
        self, args: List[str], timeout: float = 20.0
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, *args],
            cwd=str(self.HERE),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env={
                "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
                "LC_ALL": "C",
            },
        )

    def test_demo_v16_cli_modes_and_missing_helper_sanitized(self) -> None:
        for flag in ("--offline-only", "--require-native"):
            proc = self._run(
                [str(self.DEMO), flag, "--json"], timeout=20.0
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(proc.stdout.strip())
            self.assertTrue(report["ok"], report)
            self.assertEqual(
                report["schema"], "v16.voice-runtime-demo-report.v1"
            )
            summary = report["summary"]
            self.assertEqual(
                summary["schema"], "v16.voice-runtime-demo.v1"
            )
            self.assertTrue(all(summary["checks"].values()))
            self.assertGreater(
                summary["counts"]["terminal_receipts_with_consumed_frames"],
                0,
            )
            self.assertGreater(
                summary["counts"]["consumed_frames_receipt_total"], 0
            )
            self.assertGreater(
                summary["counts"]["advance_items_consumed"], 0
            )
            self.assertEqual(
                summary["counts"]["manual_advance_rejected"], 3
            )
            self.assertTrue(summary["cleanup"]["cleanup_ok"])
            self.assertEqual(
                summary["cleanup"]["helper_exit_code"], 0
            )
            raw = json.dumps(report, sort_keys=True)
            for forbidden in (
                str(self.HERE),
                "/Volumes",
                "/tmp",
                "SYNTH_V16_DEMO_SECRET",
                "DeviceToken",
                "owner_id",
            ):
                self.assertNotIn(forbidden, raw)
        missing = self._run(
            [
                str(self.DEMO),
                "--require-native",
                "--helper-path",
                "/tmp/v16-missing-voice-runtime-helper",
                "--json",
            ],
            timeout=10.0,
        )
        self.assertEqual(missing.returncode, 3, missing.stdout)
        missing_report = json.loads(missing.stdout.strip())
        self.assertFalse(missing_report["ok"])
        self.assertEqual(missing_report["error"], "native_unavailable")
        self.assertIsNone(missing_report["summary"])
        self.assertNotIn("/tmp", missing.stdout)

    def test_stability_v16_short_api_and_cli(self) -> None:
        report = run_v16_stability(
            seconds=1.2,
            cycle_seconds=0.5,
            auto_tick_ms=10,
            host_poll_ms=20,
            slow_consumer_ms=0,
            idle_poll_ms=3,
            max_output_pending=32,
        )
        self.assertEqual(report["schema"], V16_STABILITY_SCHEMA)
        self.assertTrue(report["ok"], report.get("failed_conditions"))
        self.assertEqual(report["failed_conditions"], [])
        self.assertTrue(all(report["pass_conditions"].values()))
        self.assertGreaterEqual(report["monotonic_elapsed_s"], 1.2)
        self.assertEqual(report["errors"], [])
        self.assertGreater(report["progress"]["auto_ticks_executed"], 0)
        self.assertGreater(
            report["progress"]["advance_items_consumed"], 0
        )
        self.assertGreater(
            report["progress"]["action_receipts_consuming"], 0
        )
        self.assertEqual(
            report["progress"]["action_receipt_expected_zero"], 0
        )
        self.assertEqual(
            report["progress"]["terminal_lip_nonzero"], 0
        )
        self.assertTrue(report["cleanup"]["runtime_closed"])
        self.assertTrue(report["cleanup"]["child_process_cleanup_ok"])
        self.assertFalse(report["cleanup"]["worker_thread_alive_after"])
        self.assertLessEqual(
            report["resources"]["thread_count_delta"], 0
        )
        self.assertEqual(report["config"]["host_manual_advance_calls"], 0)
        self.assertFalse(report["output"]["raw_content_stored"])
        receipts = report["receipts"]
        self.assertEqual(receipts["identity"], "(generation, playback_id)")
        self.assertGreater(receipts["expected_unique"], 0)
        self.assertEqual(
            receipts["expected_unique"],
            receipts["observed_unique"],
        )
        self.assertEqual(
            receipts["expected_unique"],
            receipts["observed_entries"],
        )
        self.assertEqual(
            receipts["expected_unique"],
            receipts["device_terminal_receipts_total"],
        )
        self.assertEqual(
            receipts["matched"], receipts["expected_unique"]
        )
        self.assertEqual(receipts["missing_count"], 0)
        self.assertEqual(receipts["unexpected_count"], 0)
        self.assertEqual(receipts["duplicate_observed"], 0)
        self.assertEqual(receipts["field_mismatch_count"], 0)
        self.assertEqual(receipts["conflicts"], 0)
        self.assertGreater(receipts["action_expected"], 0)
        self.assertEqual(
            receipts["action_matched"], receipts["action_expected"]
        )
        self.assertEqual(receipts["action_unresolved"], 0)
        self.assertGreater(receipts["completed_expected"], 0)
        self.assertEqual(
            receipts["completed_matched"],
            receipts["completed_expected"],
        )
        self.assertGreaterEqual(receipts["close_expected"], 1)
        self.assertEqual(
            receipts["close_matched"], receipts["close_expected"]
        )
        self.assertTrue(receipts["bounded"])
        self.assertFalse(receipts["overflowed"])
        progress = report["progress"]
        self.assertEqual(progress["progress_regime"], "short")
        self.assertTrue(progress["advance_ms_matches_ticks"])
        self.assertGreater(progress["device_advance_ms_total"], 0)
        self.assertEqual(
            progress["device_advance_ms_total"],
            progress["expected_advance_ms_from_ticks"],
        )
        short_req = v16_progress_requirements(1.2)
        self.assertEqual(short_req["regime"], "short")
        self.assertGreaterEqual(
            float(short_req["required_ratio"]), 0.60
        )
        self.assertGreaterEqual(
            progress["tick_wall_ratio"],
            progress["required_progress_ratio"],
        )
        self.assertGreaterEqual(
            progress["auto_advance_wall_ratio"],
            progress["required_progress_ratio"],
        )
        self.assertLessEqual(
            progress["skipped_ticks_ratio"],
            progress["max_skip_loss_ratio"],
        )
        self.assertEqual(
            progress["min_auto_ticks_required"],
            int(progress["nominal_loop_ticks"] * 0.60),
        )
        long_req = v16_progress_requirements(1800.0)
        self.assertEqual(long_req["regime"], "long")
        self.assertGreaterEqual(
            float(long_req["required_ratio"]), 0.85
        )
        self.assertLessEqual(
            float(long_req["max_skip_loss_ratio"]), 0.02
        )
        raw = json.dumps(report, sort_keys=True)
        for forbidden in (
            str(self.HERE),
            "/Volumes",
            "/tmp",
            "SYNTH_V16_STABILITY",
            "DeviceToken",
            "owner_id",
        ):
            self.assertNotIn(forbidden, raw)
        proc = self._run(
            [
                str(self.STABILITY),
                "--seconds",
                "1.2",
                "--cycle-seconds",
                "0.8",
                "--auto-tick-ms",
                "10",
                "--host-poll-ms",
                "20",
                "--slow-consumer-ms",
                "150",
                "--max-output-pending",
                "8",
                "--idle-poll-ms",
                "3",
                "--json",
            ],
            timeout=15.0,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_report = json.loads(proc.stdout.strip())
        self.assertEqual(cli_report["schema"], V16_STABILITY_SCHEMA)
        self.assertTrue(
            cli_report["ok"], cli_report.get("failed_conditions")
        )
        self.assertGreater(
            cli_report["output"]["dropped_oldest_normal"], 0
        )
        self.assertEqual(
            cli_report["output"]["critical_evicted"], 0
        )
        self.assertLessEqual(
            cli_report["output"]["peak"],
            cli_report["output"]["capacity"],
        )
        self.assertGreaterEqual(
            cli_report["progress"]["auto_ticks_executed"],
            cli_report["progress"]["min_auto_ticks_required"],
        )
        cli_receipts = cli_report["receipts"]
        self.assertGreater(cli_receipts["expected_unique"], 0)
        self.assertEqual(
            cli_receipts["expected_unique"],
            cli_receipts["observed_entries"],
        )
        self.assertEqual(
            cli_receipts["matched"], cli_receipts["expected_unique"]
        )
        self.assertEqual(cli_receipts["missing_count"], 0)
        self.assertEqual(cli_receipts["unexpected_count"], 0)
        self.assertEqual(cli_receipts["duplicate_observed"], 0)
        self.assertEqual(cli_receipts["field_mismatch_count"], 0)
        self.assertEqual(cli_receipts["close_expected"], 1)
        self.assertEqual(cli_receipts["close_matched"], 1)
        self.assertGreaterEqual(
            cli_report["progress"]["tick_wall_ratio"],
            cli_report["progress"]["required_progress_ratio"],
        )
        self.assertGreaterEqual(
            cli_report["progress"]["auto_advance_wall_ratio"],
            cli_report["progress"]["required_progress_ratio"],
        )
        self.assertTrue(cli_report["progress"]["advance_ms_matches_ticks"])

    def test_readme_v16_example_runs_offline_and_closes(self) -> None:
        readme = (self.HERE / "README.md").read_text(encoding="utf-8")
        marker = "## 21. V16 单调墙钟自动驱动与有界输出消费"
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
        # Stop at the following top-level section if present.
        for next_marker in ("## 22.", "## 23."):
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
        self.assertGreaterEqual(len(blocks), 1)
        code = next(
            block
            for block in blocks
            if "auto_advance=True" in block
            and "device = DeviceVoiceSession(" in block
        )
        namespace = {"__name__": "__readme_v16_example__"}
        exec(compile(code, "README.md#v16", "exec"), namespace)
        device = namespace.get("device")
        runtime = namespace.get("runtime")
        self.assertIsInstance(device, DeviceVoiceSession)
        self.assertIsInstance(runtime, DeviceVoiceRuntime)
        self.assertTrue(device.closed)
        self.assertTrue(runtime.closed)
        self.assertTrue(runtime.auto_enabled)
        self.assertEqual(runtime.auto_state, "closed")
        self.assertFalse(runtime.worker_thread_alive)
        self.assertGreater(
            len(namespace.get("items", [])), 0
        )
        diag = runtime.diagnostics()
        self.assertEqual(diag["schema"], RUNTIME_DIAGNOSTICS_SCHEMA)
        self.assertFalse(diag["auto"]["manual_advance_allowed"])
        self.assertFalse(diag["output"]["policy"]["raw_content_stored"])
        device_diag = diag["device"]
        self.assertEqual(device_diag["counters"]["cleanup_errors"], 0)
        bridge_diag = diag["bridge"]
        self.assertTrue(bridge_diag["helper"]["pipes_closed"])
        self.assertTrue(bridge_diag["helper"]["cleanup_ok"])
        self.assertEqual(bridge_diag["helper"]["helper_exit_code"], 0)


if __name__ == "__main__":
    unittest.main()
