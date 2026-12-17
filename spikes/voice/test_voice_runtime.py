from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from typing import Callable, Dict, List, Optional, Tuple

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DEVICE_EVENT_RAW_SCHEMA,
    DeviceEventBridgeError,
    NativeDeviceEventBridge,
)
from device_voice import (
    DevicePlaybackHandle,
    DeviceToken,
    DeviceVoiceError,
    DeviceVoiceSession,
)
from device_voice_runtime import (
    DEFAULT_DEVICE_VOICE_RUNTIME_ENABLED,
    RUNTIME_DIAGNOSTICS_SCHEMA,
    RUNTIME_RESULT_SCHEMA,
    WORKER_THREAD_NAME,
    DeviceVoiceRuntime,
    RuntimeTask,
    VoiceRuntimeError,
)
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from stability_v15 import V15_STABILITY_SCHEMA, run_v15_stability
from streaming_asr import AsrConfig
from test_device_lifecycle import _TransportPool


HERE = Path(__file__).resolve().parent
DEMO_PATH = HERE / "demo_v15_voice_runtime.py"
STABILITY_PATH = HERE / "stability_v15.py"
HELPER_READY = os.access(DEFAULT_DEVICE_EVENT_HELPER_PATH, os.X_OK)


def _raw(**fields: object) -> Dict[str, object]:
    result: Dict[str, object] = {"schema": DEVICE_EVENT_RAW_SCHEMA}
    result.update(fields)
    return result


class _FatalBaseException(BaseException):
    pass


class _BlockingStartBridge(NativeDeviceEventBridge):
    def __init__(self, device: DeviceVoiceSession) -> None:
        super().__init__(device)
        self.enter_event = threading.Event()
        self.release_event = threading.Event()

    def start(self) -> Dict[str, object]:
        self.enter_event.set()
        self.release_event.wait(3.0)
        return super().start()


class _FatalInitBridge(NativeDeviceEventBridge):
    def start(self) -> Dict[str, object]:
        raise _FatalBaseException("fatal bridge init")


def _options(observer: Optional[Callable[..., None]] = None) -> Dict[str, object]:
    opts: Dict[str, object] = {
        "render_backend": "python",
        "echo_enabled": False,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": False,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "input_clock_ppm": 0,
        "startup_fill_samples": 320,
        "max_queue_samples": 640,
        "max_events": 128,
        "max_lipsync_history": 64,
        "max_segment_receipts": 32,
        "max_turn_receipts": 8,
        "max_asr_results": 8,
    }
    if observer is not None:
        opts["frame_observer"] = observer
    return opts


class _RawSeq:
    def __init__(self) -> None:
        self.sequence = 0
        self.observed = 0

    def next(self, **fields: object) -> Dict[str, object]:
        self.sequence += 1
        self.observed += 10
        fields.setdefault("sequence", self.sequence)
        fields.setdefault("observedMs", self.observed)
        return _raw(**fields)


class _RuntimeMixin:
    def _make(
        self,
        *,
        observer: Optional[Callable[..., None]] = None,
        device_id: str = "v15-test-device",
        max_pending_commands: int = 8,
        idle_poll_ms: int = 5,
        event_timeout_ms: int = 1500,
        event_burst_limit: int = 8,
        max_control_pending: int = 4,
    ) -> Tuple[_TransportPool, DeviceVoiceSession, DeviceVoiceRuntime]:
        pool = _TransportPool(options=_options(observer))
        device = pool.device(
            device_id=device_id,
            session_id=device_id + "-session",
            scope_id=device_id + "-scope",
        )
        runtime = DeviceVoiceRuntime(
            device,
            max_pending_commands=max_pending_commands,
            idle_poll_ms=idle_poll_ms,
            event_timeout_ms=event_timeout_ms,
            event_burst_limit=event_burst_limit,
            max_control_pending=max_control_pending,
        )
        self.addCleanup(  # type: ignore[attr-defined]
            lambda: runtime.close(timeout_ms=3000)
            if not runtime.closed
            else None
        )
        return pool, device, runtime

    def _start_playback(
        self, runtime: DeviceVoiceRuntime, turn_id: str
    ) -> DevicePlaybackHandle:
        handle = runtime.start_text_turn(turn_id, timeout_ms=3000)
        runtime.append_text_segment(
            "SYNTH_V15_TEXT", "seg-1", timeout_ms=3000
        )
        runtime.end_text_input(handle=handle, timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        runtime.advance_output(10, timeout_ms=3000)
        runtime.advance_output(10, timeout_ms=3000)
        self.assertIs(runtime.current_handle, handle)  # type: ignore[attr-defined]
        self.assertGreater(runtime.current_mouth, 0.0)  # type: ignore[attr-defined]
        return handle

    def _route(
        self,
        seq: _RawSeq,
        uid: str,
        name: str = "Synthetic Output A",
    ) -> Dict[str, object]:
        return seq.next(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID=uid,
            deviceName=name,
            alive=True,
            streamActive=True,
        )

    def _terminal_consumed(self, result: object) -> int:
        if not isinstance(result, dict):
            return 0
        transition = result.get("transition")
        if not isinstance(transition, dict):
            return 0
        receipt = transition.get("terminal_receipt")
        if not isinstance(receipt, dict):
            return 0
        consumed = receipt.get("consumed_frames")
        return int(consumed) if isinstance(consumed, int) else 0

    def _wait_until(
        self,
        predicate: Callable[[], bool],
        timeout_s: float = 2.0,
    ) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.005)
        return bool(predicate())


@unittest.skipUnless(HELPER_READY, "V14 offline Swift helper not built")
class DeviceVoiceRuntimeCoreTests(
    _RuntimeMixin, unittest.TestCase
):
    def test_default_disabled_idle_event_auto_and_close_cleanup(self) -> None:
        pool, device, runtime = self._make()
        self.assertFalse(DEFAULT_DEVICE_VOICE_RUNTIME_ENABLED)
        self.assertFalse(runtime.enabled)
        self.assertEqual(runtime.state, "created")
        self.assertFalse(runtime.worker_thread_alive)
        self.assertFalse(
            any(t.name == WORKER_THREAD_NAME for t in threading.enumerate())
        )
        with self.assertRaises(VoiceRuntimeError) as ctx:
            runtime.push_input(b"\x00\x00", timeout_ms=100)
        self.assertEqual(ctx.exception.code, "runtime_not_started")
        with self.assertRaises(ValueError):
            DeviceVoiceRuntime(device, native_mode="live_macos")
        with self.assertRaises(ValueError):
            DeviceVoiceRuntime(device, max_pending_commands=0)
        with self.assertRaises(ValueError):
            DeviceVoiceRuntime(device, max_control_pending=0)
        with self.assertRaises(ValueError):
            DeviceVoiceRuntime(device, idle_poll_ms=0)
        with self.assertRaises(ValueError):
            DeviceVoiceRuntime(
                device, bridge=runtime.bridge, helper_path="/tmp/irrelevant"
            )
        with self.assertRaises(TypeError):
            DeviceVoiceRuntime(object())  # type: ignore[arg-type]

        start = runtime.start(timeout_ms=5000)
        self.assertEqual(start["schema"], RUNTIME_RESULT_SCHEMA)
        self.assertEqual(start["state"], "running")
        self.assertTrue(runtime.enabled)
        self.assertTrue(runtime.running)
        self.assertTrue(runtime.worker_thread_alive)
        self.assertIsNotNone(runtime.current_token)
        handshake = start["bridge_handshake"]
        self.assertEqual(handshake["mode"], "offline_synthetic_events")
        self.assertFalse(handshake["real_listeners_registered"])
        self.assertEqual(handshake["device_io"], "none")
        self.assertFalse(handshake["token_channel"])
        self.assertEqual(
            handshake["stream_mode"], "controlled_async_notification_stream"
        )
        self.assertFalse(handshake["edge_metadata"])

        self.assertTrue(runtime.wait_until_idle(timeout_ms=1000))
        seq = _RawSeq()
        raw = self._route(seq, "synthetic-v15-a")
        barrier = threading.Barrier(2)
        box: Dict[str, object] = {}

        def producer() -> None:
            barrier.wait(timeout=2)
            try:
                box["result"] = runtime.native_event(
                    raw, timeout_ms=3000
                )
                box["thread"] = threading.current_thread().name
            except Exception as exc:  # pragma: no cover - assertion path
                box["error"] = exc

        thread = threading.Thread(target=producer, name="v15-test-producer")
        thread.start()
        barrier.wait(timeout=2)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", box)
        results = box["result"]
        self.assertIsInstance(results, list)
        assert isinstance(results, list)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["kind"], "route_changed")
        self.assertEqual(results[0]["outcome"], "applied")
        self.assertTrue(str(runtime.route_id).startswith("route-"))
        self.assertEqual(runtime.device_state, "running")
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertNotEqual(box["thread"], threading.current_thread().name)
        self.assertTrue(runtime.wait_until_idle(timeout_ms=1000))

        close_result = runtime.close(timeout_ms=5000)
        self.assertTrue(close_result["closed"])
        self.assertTrue(close_result["cleanup_ok"])
        self.assertTrue(close_result["worker_exited"])
        self.assertFalse(runtime.worker_thread_alive)
        self.assertFalse(
            any(t.name == WORKER_THREAD_NAME for t in threading.enumerate())
        )
        bridge_close = close_result["bridge_close"]
        self.assertTrue(bridge_close["cleanup_ok"])
        self.assertTrue(bridge_close["helper_exited"])
        self.assertTrue(bridge_close["pipes_closed"])
        self.assertFalse(bridge_close["helper_forced_kill"])
        self.assertEqual(bridge_close["helper_exit_code"], 0)
        duplicate = runtime.close(timeout_ms=1000)
        self.assertTrue(duplicate["duplicate"])
        diag = runtime.diagnostics()
        self.assertEqual(diag["schema"], RUNTIME_DIAGNOSTICS_SCHEMA)
        self.assertEqual(diag["state"], "closed")
        self.assertFalse(diag["worker"]["alive"])
        self.assertEqual(diag["queue"]["current"], 0)
        self.assertTrue(diag["device"]["closed"])
        with self.assertRaises(VoiceRuntimeError) as late_ctx:
            runtime.native_event(
                self._route(seq, "synthetic-v15-b"), timeout_ms=500
            )
        self.assertEqual(late_ctx.exception.code, "runtime_closed")
        with self.assertRaises(VoiceRuntimeError):
            runtime.stop(timeout_ms=500)

    def test_idle_worker_polls_unsolicited_swift_async_stream_event(self) -> None:
        _pool, device, runtime = self._make(idle_poll_ms=5)
        runtime.start(timeout_ms=5000)
        helper = runtime.bridge._helper
        self.assertIsNotNone(helper)
        assert helper is not None and helper.stdin is not None
        raw = self._route(_RawSeq(), "synthetic-v15-idle")
        payload = json.dumps(
            {"op": "inject_synthetic", "raw": raw}
        ) + "\n"
        helper.stdin.write(payload.encode("utf-8"))
        helper.stdin.flush()
        self.assertTrue(
            self._wait_until(
                lambda: str(runtime.route_id).startswith("route-"),
                timeout_s=2.0,
            )
        )
        self.assertEqual(runtime.device_state, "running")
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertTrue(runtime.wait_until_idle(timeout_ms=500))
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag["counters"]["bridge_poll_events"], 1)
        self.assertGreaterEqual(
            diag["bridge"]["counters"]["native_events_accepted"], 1
        )
        close_result = runtime.close(timeout_ms=5000)
        self.assertTrue(close_result["cleanup_ok"])
        self.assertTrue(device.closed)

    def test_active_playback_route_interrupt_and_loss_recover(self) -> None:
        _pool, device, runtime = self._make()
        runtime.start(timeout_ms=5000)
        seq = _RawSeq()
        handle = self._start_playback(runtime, "v15-a")
        old_token = runtime.current_token
        self.assertIsNotNone(old_token)
        route = runtime.native_event(
            self._route(seq, "synthetic-v15-route-1"),
            timeout_ms=3000,
        )
        self.assertEqual(route[0]["kind"], "route_changed")
        self.assertEqual(route[0]["outcome"], "applied")
        self.assertGreater(self._terminal_consumed(route[0]), 0)
        self.assertEqual(runtime.device_state, "running")
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertEqual(runtime.buffered_samples, 0)
        new_token = runtime.current_token
        self.assertIsNotNone(new_token)
        self.assertIsNot(new_token, old_token)
        with self.assertRaises(DeviceVoiceError) as token_ctx:
            runtime.push_input(b"\x00\x00", token=old_token, timeout_ms=1000)
        self.assertEqual(token_ctx.exception.code, "stale_generation")
        with self.assertRaises(DeviceVoiceError) as handle_ctx:
            runtime.end_text_input(handle=handle, timeout_ms=1000)
        self.assertEqual(
            handle_ctx.exception.code, "stale_playback_handle"
        )

        self._start_playback(runtime, "v15-b")
        irq = runtime.native_event(
            seq.next(source="appkit", kind="will_sleep"), timeout_ms=3000
        )
        self.assertEqual(irq[0]["kind"], "system_interrupt")
        self.assertEqual(irq[0]["outcome"], "applied")
        self.assertGreater(self._terminal_consumed(irq[0]), 0)
        self.assertEqual(runtime.device_state, "interrupted")
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        irq_token = runtime.current_token
        self.assertIsNotNone(irq_token)
        wake = runtime.native_event(
            seq.next(source="appkit", kind="did_wake"), timeout_ms=3000
        )
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertEqual(runtime.device_state, "running")
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertIsNot(runtime.current_token, irq_token)

        self._start_playback(runtime, "v15-c")
        with self.assertRaises(DeviceEventBridgeError) as loss_ctx:
            runtime.native_event(
                seq.next(
                    source="synthetic_lifecycle",
                    kind="reliability_lost",
                    reason="v15_loss_fixture",
                ),
                timeout_ms=2000,
            )
        self.assertEqual(
            loss_ctx.exception.code, "event_reliability_lost"
        )
        self.assertTrue(runtime.bridge_failed)
        self.assertEqual(
            runtime.native_failure_code, "event_reliability_lost"
        )
        self.assertEqual(runtime.device_state, "interrupted")
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        loss_diag = runtime.diagnostics(timeout_ms=2000)
        receipts = loss_diag["device"]["terminal_receipts"]
        self.assertTrue(
            any(
                int(item.get("consumed_frames", 0) or 0) > 0
                for item in receipts
            )
        )
        with self.assertRaises(VoiceRuntimeError) as rejected_ctx:
            runtime.push_input(b"\x00\x00", timeout_ms=1000)
        self.assertEqual(
            rejected_ctx.exception.code, "event_reliability_lost"
        )
        recovered = runtime.recover(timeout_ms=3000)
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(runtime.device_state, "running")
        self.assertFalse(runtime.bridge_failed)
        self.assertIsNone(runtime.native_failure_code)
        self.assertIsNotNone(runtime.current_token)
        self._start_playback(runtime, "v15-d")
        self.assertIsNotNone(runtime.current_handle)
        self.assertGreater(runtime.current_mouth, 0.0)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])
        self.assertTrue(device.closed)

    def test_event_priority_before_queued_old_audio_and_order_boundary(self) -> None:
        block = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if block.is_set():
                entered.set()
                release.wait(timeout=3.0)

        _pool, _device, runtime = self._make(
            observer=observer, max_pending_commands=4
        )
        runtime.start(timeout_ms=5000)
        seq = _RawSeq()
        old_handle = self._start_playback(runtime, "v15-p")
        old_token = runtime.current_token
        self.assertIsNotNone(old_token)
        block.set()
        t_advance = runtime.submit_advance_output(10, timeout_ms=3000)
        self.assertTrue(entered.wait(timeout=2))
        old_audio = runtime.submit_push_input(
            b"\x11\x22" * 200, timeout_ms=3000
        )
        event_task = runtime.submit_native_event(
            self._route(
                seq, "synthetic-v15-priority", "Synthetic Output B"
            ),
            timeout_ms=3000,
        )
        release.set()
        self.assertIsInstance(t_advance.result(timeout_ms=3000), list)
        event_results = event_task.result(timeout_ms=3000)
        self.assertIsInstance(event_results, list)
        assert isinstance(event_results, list)
        self.assertEqual(event_results[0]["kind"], "route_changed")
        self.assertEqual(event_results[0]["outcome"], "applied")
        with self.assertRaises(DeviceVoiceError) as audio_ctx:
            old_audio.result(timeout_ms=3000)
        self.assertEqual(audio_ctx.exception.code, "stale_generation")
        self.assertTrue(runtime.wait_until_idle(timeout_ms=1000))
        diag = runtime.diagnostics(timeout_ms=2000)
        summaries = diag["recent_tasks"]
        event_index = next(
            i
            for i, item in enumerate(summaries)
            if item["task_id"] == event_task.task_id
        )
        old_index = next(
            i
            for i, item in enumerate(summaries)
            if item["task_id"] == old_audio.task_id
        )
        self.assertLess(event_index, old_index)
        self.assertIsNone(summaries[event_index]["error_code"])
        self.assertEqual(
            summaries[old_index]["error_code"], "stale_generation"
        )
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        self.assertEqual(runtime.buffered_samples, 0)
        with self.assertRaises(DeviceVoiceError) as old_handle_ctx:
            runtime.end_text_input(handle=old_handle, timeout_ms=1000)
        self.assertEqual(
            old_handle_ctx.exception.code, "stale_playback_handle"
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_bounded_queue_backpressure_cancel_and_timeout_no_late_effect(self) -> None:
        block = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if block.is_set():
                entered.set()
                release.wait(timeout=3.0)

        _pool, _device, runtime = self._make(
            observer=observer, max_pending_commands=2
        )
        runtime.start(timeout_ms=5000)
        self._start_playback(runtime, "v15-q")
        block.set()
        t_block = runtime.submit_advance_output(10, timeout_ms=3000)
        self.assertTrue(entered.wait(timeout=2))
        q1 = runtime.submit_push_input(b"\x01\x02\x03\x04", timeout_ms=3000)
        q2 = runtime.submit_push_input(b"\x05\x06\x07\x08", timeout_ms=3000)
        with self.assertRaises(VoiceRuntimeError) as full_ctx:
            runtime.submit_push_input(b"\x09\x0a\x0b\x0c", timeout_ms=3000)
        self.assertEqual(full_ctx.exception.code, "runtime_queue_full")
        self.assertTrue(q2.cancel())
        self.assertEqual(q2.status, "cancelled")
        self.assertEqual((q2._args, q2._kwargs), ((), {}))
        with self.assertRaises(VoiceRuntimeError) as cancel_ctx:
            q2.result(timeout_ms=200)
        self.assertEqual(cancel_ctx.exception.code, "runtime_cancelled")
        q_timeout = runtime.submit_push_input(
            b"\x44" * 400, timeout_ms=40
        )
        with self.assertRaises(VoiceRuntimeError) as timeout_ctx:
            q_timeout.result(timeout_ms=40)
        self.assertEqual(timeout_ctx.exception.code, "runtime_timeout")
        self.assertFalse(timeout_ctx.exception.dispatched)
        self.assertEqual(q_timeout.status, "timed_out")
        self.assertEqual((q_timeout._args, q_timeout._kwargs), ((), {}))
        q_expire = runtime.submit_push_input(
            b"\x55" * 400, timeout_ms=30
        )
        time.sleep(0.06)
        release.set()
        self.assertIsInstance(t_block.result(timeout_ms=3000), list)
        self.assertEqual(q1.result(timeout_ms=3000), 2)
        with self.assertRaises(VoiceRuntimeError) as expire_ctx:
            q_expire.result(timeout_ms=3000)
        self.assertEqual(expire_ctx.exception.code, "runtime_timeout")
        self.assertEqual(q_expire.status, "timed_out")
        self.assertEqual((q_expire._args, q_expire._kwargs), ((), {}))
        self.assertTrue(runtime.wait_until_idle(timeout_ms=1000))
        self.assertGreater(runtime.buffered_samples, 0)
        self.assertLessEqual(runtime.buffered_samples, 10)
        diag = runtime.diagnostics(timeout_ms=2000)
        counters = diag["counters"]
        self.assertGreaterEqual(counters["rejected_queue_full"], 1)
        self.assertGreaterEqual(counters["queue_full_backpressure"], 1)
        self.assertGreaterEqual(counters["cancelled"], 1)
        self.assertGreaterEqual(counters["timed_out_queued"], 2)
        self.assertGreaterEqual(counters["skipped_expired"], 1)
        self.assertGreaterEqual(diag["queue"]["peak"], 2)
        self.assertEqual(diag["queue"]["current"], 0)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_stop_idempotent_priority_pending_clear_and_cleanup(self) -> None:
        block = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if block.is_set():
                entered.set()
                release.wait(timeout=3.0)

        _pool, device, runtime = self._make(
            observer=observer, max_pending_commands=1
        )
        runtime.start(timeout_ms=5000)
        self._start_playback(runtime, "v15-s")
        block.set()
        t_block = runtime.submit_advance_output(10, timeout_ms=3000)
        self.assertTrue(entered.wait(timeout=2))
        pending = runtime.submit_push_input(
            b"\x66" * 200, timeout_ms=3000
        )
        stop_box: Dict[str, object] = {}
        stop_event = threading.Event()

        def stopper() -> None:
            try:
                stop_box["result"] = runtime.stop(timeout_ms=5000)
            except Exception as exc:  # pragma: no cover - assertion path
                stop_box["error"] = exc
            finally:
                stop_event.set()

        thread = threading.Thread(target=stopper, name="v15-test-stop")
        thread.start()
        self.assertTrue(self._wait_until(pending.done, timeout_s=1.0))
        self.assertEqual(pending.status, "rejected")
        with self.assertRaises(VoiceRuntimeError) as pending_ctx:
            pending.result(timeout_ms=500)
        self.assertEqual(pending_ctx.exception.code, "runtime_stopped")
        release.set()
        stop_event.wait(timeout=4)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", stop_box)
        self.assertIsInstance(t_block.result(timeout_ms=3000), list)
        result = stop_box["result"]
        assert isinstance(result, dict)
        self.assertEqual(result["state"], "stopped")
        self.assertTrue(result["cleanup_ok"])
        self.assertTrue(result["worker_exited"])
        self.assertFalse(result["duplicate"])
        self.assertGreaterEqual(result["pending_rejected"], 1)
        bridge_close = result["bridge_close"]
        self.assertTrue(bridge_close["cleanup_ok"])
        self.assertTrue(bridge_close["helper_exited"])
        self.assertTrue(bridge_close["pipes_closed"])
        self.assertEqual(bridge_close["helper_exit_code"], 0)
        self.assertEqual(device.state, "stopped")
        self.assertFalse(runtime.worker_thread_alive)
        self.assertFalse(
            any(t.name == WORKER_THREAD_NAME for t in threading.enumerate())
        )
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        with self.assertRaises(VoiceRuntimeError) as late_ctx:
            runtime.push_input(b"\x00\x00", timeout_ms=500)
        self.assertEqual(late_ctx.exception.code, "runtime_stopped")
        duplicate = runtime.stop(timeout_ms=1000)
        self.assertTrue(duplicate["duplicate"])
        close_result = runtime.close(timeout_ms=3000)
        self.assertTrue(close_result["closed"])
        self.assertTrue(close_result["cleanup_ok"])
        self.assertTrue(close_result["worker_exited"])
        self.assertTrue(runtime.close(timeout_ms=1000)["duplicate"])

    def test_close_priority_clears_pending_and_is_idempotent(self) -> None:
        block = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if block.is_set():
                entered.set()
                release.wait(timeout=3.0)

        _pool, device, runtime = self._make(
            observer=observer, max_pending_commands=1
        )
        runtime.start(timeout_ms=5000)
        self._start_playback(runtime, "v15-c")
        block.set()
        t_block = runtime.submit_advance_output(10, timeout_ms=3000)
        self.assertTrue(entered.wait(timeout=2))
        pending = runtime.submit_push_input(
            b"\x77" * 200, timeout_ms=3000
        )
        close_box: Dict[str, object] = {}
        close_event = threading.Event()

        def closer() -> None:
            try:
                close_box["result"] = runtime.close(timeout_ms=5000)
            except Exception as exc:  # pragma: no cover - assertion path
                close_box["error"] = exc
            finally:
                close_event.set()

        thread = threading.Thread(target=closer, name="v15-test-close")
        thread.start()
        self.assertTrue(self._wait_until(pending.done, timeout_s=1.0))
        self.assertEqual(pending.status, "rejected")
        with self.assertRaises(VoiceRuntimeError) as pending_ctx:
            pending.result(timeout_ms=500)
        self.assertEqual(pending_ctx.exception.code, "runtime_closed")
        release.set()
        close_event.wait(timeout=4)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", close_box)
        self.assertIsInstance(t_block.result(timeout_ms=3000), list)
        result = close_box["result"]
        assert isinstance(result, dict)
        self.assertTrue(result["closed"])
        self.assertTrue(result["cleanup_ok"])
        self.assertTrue(result["worker_exited"])
        self.assertFalse(result["duplicate"])
        self.assertGreaterEqual(result["pending_rejected"], 1)
        transition = result["device_transition"]
        receipt = transition.get("terminal_receipt") if isinstance(transition, dict) else None
        self.assertIsInstance(receipt, dict)
        assert isinstance(receipt, dict)
        self.assertGreater(int(receipt["consumed_frames"]), 0)
        bridge_close = result["bridge_close"]
        self.assertTrue(bridge_close["cleanup_ok"])
        self.assertTrue(bridge_close["helper_exited"])
        self.assertTrue(bridge_close["pipes_closed"])
        self.assertEqual(bridge_close["helper_exit_code"], 0)
        self.assertFalse(bridge_close["helper_forced_kill"])
        self.assertTrue(device.closed)
        self.assertFalse(runtime.worker_thread_alive)
        self.assertFalse(
            any(t.name == WORKER_THREAD_NAME for t in threading.enumerate())
        )
        duplicate = runtime.close(timeout_ms=1000)
        self.assertTrue(duplicate["duplicate"])
        with self.assertRaises(VoiceRuntimeError) as late_ctx:
            runtime.native_event(
                self._route(_RawSeq(), "synthetic-v15-late"),
                timeout_ms=500,
            )
        self.assertEqual(late_ctx.exception.code, "runtime_closed")
        with self.assertRaises(VoiceRuntimeError) as stop_ctx:
            runtime.stop(timeout_ms=500)
        self.assertEqual(stop_ctx.exception.code, "runtime_closed")
        final_diag = runtime.diagnostics()
        self.assertEqual(final_diag["state"], "closed")
        self.assertFalse(final_diag["worker"]["alive"])
        self.assertEqual(final_diag["queue"]["current"], 0)
        self.assertTrue(final_diag["device"]["closed"])

    def test_multi_producer_fairness_no_lost_tasks(self) -> None:
        _pool, _device, runtime = self._make(
            max_pending_commands=32, idle_poll_ms=5
        )
        runtime.start(timeout_ms=5000)
        self._start_playback(runtime, "v15-m")
        tasks_by_thread: List[List[RuntimeTask]] = []
        errors: List[BaseException] = []
        barrier = threading.Barrier(5)

        def producer(index: int) -> None:
            local: List[RuntimeTask] = []
            try:
                barrier.wait(timeout=2)
                for _ in range(5):
                    local.append(
                        runtime.submit_advance_output(1, timeout_ms=5000)
                    )
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)
            tasks_by_thread.append(local)

        threads = [
            threading.Thread(
                target=producer, args=(i,), name="v15-producer-%d" % i
            )
            for i in range(4)
        ]
        for thread in threads:
            thread.start()
        barrier.wait(timeout=2)
        for thread in threads:
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])
        self.assertEqual(len(tasks_by_thread), 4)
        all_tasks = [task for group in tasks_by_thread for task in group]
        self.assertEqual(len(all_tasks), 20)
        for task in all_tasks:
            result = task.result(timeout_ms=5000)
            self.assertIsInstance(result, list)
        self.assertTrue(runtime.wait_until_idle(timeout_ms=2000))
        diag = runtime.diagnostics(timeout_ms=2000)
        counters = diag["counters"]
        self.assertGreaterEqual(counters["completed"], 20)
        self.assertEqual(counters["failed"], 0)
        self.assertGreaterEqual(counters["normal_processed"], 20)
        self.assertLessEqual(diag["queue"]["peak"], 32)
        self.assertEqual(diag["queue"]["current"], 0)
        self.assertEqual(runtime.device_state, "running")
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_helper_abnormal_exit_cleanup_and_explicit_recovery(self) -> None:
        _pool, device, runtime = self._make(idle_poll_ms=5)
        runtime.start(timeout_ms=5000)
        self._start_playback(runtime, "v15-h")
        bridge = runtime.bridge
        helper = bridge._helper
        self.assertIsNotNone(helper)
        assert helper is not None
        helper.kill()
        helper.wait(timeout=2)
        self.assertTrue(
            self._wait_until(
                lambda: runtime.bridge_failed
                and runtime.device_state == "interrupted",
                timeout_s=2.0,
            )
        )
        self.assertEqual(runtime.native_failure_code, "native_helper_exited")
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        diag = runtime.diagnostics(timeout_ms=2000)
        bridge_diag = diag["bridge"]
        self.assertTrue(bridge_diag["helper"]["helper_exited"])
        self.assertTrue(bridge_diag["helper"]["pipes_closed"])
        self.assertTrue(bridge_diag["helper"]["cleanup_ok"])
        device_diag = diag["device"]
        self.assertTrue(
            any(
                int(item.get("consumed_frames", 0) or 0) > 0
                for item in device_diag["terminal_receipts"]
            )
        )
        with self.assertRaises(VoiceRuntimeError) as rejected_ctx:
            runtime.push_input(b"\x00\x00", timeout_ms=1000)
        self.assertEqual(
            rejected_ctx.exception.code, "native_helper_exited"
        )
        recovered = runtime.recover(timeout_ms=3000)
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(runtime.device_state, "running")
        self.assertFalse(runtime.bridge_failed)
        self.assertIsNone(runtime.native_failure_code)
        self._start_playback(runtime, "v15-h2")
        self.assertIsNotNone(runtime.current_handle)
        close_result = runtime.close(timeout_ms=5000)
        self.assertTrue(close_result["cleanup_ok"])
        self.assertEqual(close_result["bridge_close"]["helper_exit_code"], 0)
        self.assertTrue(device.closed)

    def test_revoke_priority_clears_pending_and_is_idempotent(self) -> None:
        block = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if block.is_set():
                entered.set()
                release.wait(timeout=3.0)

        _pool, device, runtime = self._make(
            observer=observer, max_pending_commands=1
        )
        runtime.start(timeout_ms=5000)
        self._start_playback(runtime, "v15-v")
        block.set()
        t_block = runtime.submit_advance_output(10, timeout_ms=3000)
        self.assertTrue(entered.wait(timeout=2))
        pending = runtime.submit_push_input(
            b"\x88" * 200, timeout_ms=3000
        )
        revoke_box: Dict[str, object] = {}
        revoke_event = threading.Event()

        def revoker() -> None:
            try:
                revoke_box["result"] = runtime.revoke(
                    "host_revoked", timeout_ms=5000
                )
            except Exception as exc:  # pragma: no cover - assertion path
                revoke_box["error"] = exc
            finally:
                revoke_event.set()

        thread = threading.Thread(target=revoker, name="v15-test-revoke")
        thread.start()
        self.assertTrue(self._wait_until(pending.done, timeout_s=1.0))
        self.assertEqual(pending.status, "rejected")
        with self.assertRaises(VoiceRuntimeError) as pending_ctx:
            pending.result(timeout_ms=500)
        self.assertEqual(pending_ctx.exception.code, "runtime_revoked")
        release.set()
        revoke_event.wait(timeout=4)
        thread.join(timeout=3)
        self.assertFalse(thread.is_alive())
        self.assertNotIn("error", revoke_box)
        self.assertIsInstance(t_block.result(timeout_ms=3000), list)
        result = revoke_box["result"]
        assert isinstance(result, dict)
        self.assertEqual(result["state"], "revoked")
        self.assertTrue(result["cleanup_ok"])
        self.assertTrue(result["worker_exited"])
        self.assertFalse(result["duplicate"])
        self.assertGreaterEqual(result["pending_rejected"], 1)
        transition = result["device_transition"]
        receipt = (
            transition.get("terminal_receipt")
            if isinstance(transition, dict)
            else None
        )
        self.assertIsInstance(receipt, dict)
        assert isinstance(receipt, dict)
        self.assertGreater(int(receipt["consumed_frames"]), 0)
        bridge_close = result["bridge_close"]
        self.assertTrue(bridge_close["cleanup_ok"])
        self.assertTrue(bridge_close["helper_exited"])
        self.assertTrue(bridge_close["pipes_closed"])
        self.assertEqual(bridge_close["helper_exit_code"], 0)
        self.assertTrue(device.revoked)
        self.assertFalse(runtime.worker_thread_alive)
        self.assertFalse(
            any(t.name == WORKER_THREAD_NAME for t in threading.enumerate())
        )
        self.assertIsNone(runtime.current_handle)
        self.assertEqual(runtime.current_mouth, 0.0)
        with self.assertRaises(VoiceRuntimeError) as late_ctx:
            runtime.push_input(b"\x00\x00", timeout_ms=500)
        self.assertEqual(late_ctx.exception.code, "runtime_revoked")
        duplicate = runtime.revoke("host_revoked", timeout_ms=1000)
        self.assertTrue(duplicate["duplicate"])
        close_result = runtime.close(timeout_ms=3000)
        self.assertTrue(close_result["closed"])
        self.assertTrue(close_result["cleanup_ok"])
        self.assertTrue(close_result["worker_exited"])
        self.assertTrue(runtime.close(timeout_ms=1000)["duplicate"])

    def test_ordinary_interrupt_hold_recover_refused_resubscribe_resumes(self) -> None:
        _pool, device, runtime = self._make(idle_poll_ms=5)
        runtime.start(timeout_ms=5000)
        seq = _RawSeq()
        self._start_playback(runtime, "v15-k")
        irq = runtime.native_event(
            seq.next(source="appkit", kind="will_sleep"), timeout_ms=3000
        )
        self.assertEqual(irq[0]["outcome"], "applied")
        self.assertEqual(runtime.device_state, "interrupted")
        token_irq = runtime.current_token
        self.assertIsNotNone(token_irq)
        bridge = runtime.bridge
        helper = bridge._helper
        self.assertIsNotNone(helper)
        assert helper is not None
        helper.kill()
        helper.wait(timeout=2)
        self.assertTrue(
            self._wait_until(
                lambda: runtime.bridge_failed
                and runtime.native_failure_code == "native_helper_exited",
                timeout_s=2.0,
            )
        )
        self.assertEqual(runtime.device_state, "interrupted")
        with self.assertRaises(DeviceEventBridgeError) as recover_ctx:
            runtime.recover(timeout_ms=3000)
        self.assertEqual(recover_ctx.exception.code, "device_interrupted")
        self.assertEqual(runtime.device_state, "interrupted")
        self.assertIs(runtime.current_token, token_irq)
        self.assertTrue(runtime.bridge_failed)
        resub = runtime.resubscribe_native(timeout_ms=3000)
        self.assertEqual(resub["state"], "interrupted")
        self.assertTrue(resub["resubscribed"])
        self.assertFalse(runtime.bridge_failed)
        self.assertIsNone(runtime.native_failure_code)
        self.assertEqual(runtime.device_state, "interrupted")
        self.assertIs(runtime.current_token, token_irq)
        wake = runtime.native_event(
            seq.next(source="appkit", kind="did_wake"), timeout_ms=3000
        )
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertEqual(runtime.device_state, "running")
        self.assertIsNot(runtime.current_token, token_irq)
        close_result = runtime.close(timeout_ms=5000)
        self.assertTrue(close_result["cleanup_ok"])
        self.assertEqual(close_result["bridge_close"]["helper_exit_code"], 0)

    def test_event_burst_fairness_allows_normal_task_progress(self) -> None:
        block = threading.Event()
        entered = threading.Event()
        release = threading.Event()

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if block.is_set():
                entered.set()
                release.wait(timeout=3.0)

        _pool, _device, runtime = self._make(
            observer=observer,
            max_pending_commands=4,
            event_burst_limit=1,
        )
        runtime.start(timeout_ms=5000)
        seq = _RawSeq()
        self._start_playback(runtime, "v15-f")
        block.set()
        t_block = runtime.submit_advance_output(10, timeout_ms=3000)
        self.assertTrue(entered.wait(timeout=2))
        event_tasks = [
            runtime.submit_native_event(
                self._route(
                    seq,
                    "synthetic-v15-fair-%d" % index,
                    "Synthetic V15 Fair %d" % index,
                ),
                timeout_ms=3000,
            )
            for index in range(3)
        ]
        normal_task = runtime.submit_advance_output(1, timeout_ms=3000)
        release.set()
        self.assertIsInstance(t_block.result(timeout_ms=3000), list)
        for task in event_tasks:
            results = task.result(timeout_ms=3000)
            self.assertIsInstance(results, list)
            assert isinstance(results, list)
            self.assertEqual(results[0]["outcome"], "applied")
        with self.assertRaises(DeviceVoiceError) as normal_ctx:
            normal_task.result(timeout_ms=3000)
        self.assertEqual(normal_ctx.exception.code, "stale_generation")
        self.assertTrue(runtime.wait_until_idle(timeout_ms=1000))
        diag = runtime.diagnostics(timeout_ms=2000)
        summaries = diag["recent_tasks"]
        summary_by_id = {item["task_id"]: item for item in summaries}
        ids = [
            item["task_id"]
            for item in summaries
            if item["task_id"]
            in {
                event_tasks[0].task_id,
                event_tasks[1].task_id,
                event_tasks[2].task_id,
                normal_task.task_id,
            }
        ]
        self.assertLess(ids.index(event_tasks[0].task_id), ids.index(normal_task.task_id))
        self.assertLess(ids.index(normal_task.task_id), ids.index(event_tasks[1].task_id))
        self.assertEqual(
            summary_by_id[normal_task.task_id]["error_code"],
            "stale_generation",
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

    def test_cross_instance_old_generation_and_reconstructed_token_isolation(self) -> None:
        _pool_a, _device_a, runtime_a = self._make(device_id="v15-device-a")
        _pool_b, _device_b, runtime_b = self._make(device_id="v15-device-b")
        runtime_a.start(timeout_ms=5000)
        runtime_b.start(timeout_ms=5000)
        self._start_playback(runtime_a, "v15-x")
        self._start_playback(runtime_b, "v15-y")
        token_a = runtime_a.current_token
        token_b = runtime_b.current_token
        handle_a = runtime_a.current_handle
        handle_b = runtime_b.current_handle
        self.assertIsNotNone(token_a)
        self.assertIsNotNone(token_b)
        self.assertIsNotNone(handle_a)
        self.assertIsNotNone(handle_b)
        with self.assertRaises(DeviceVoiceError) as foreign_token_ctx:
            runtime_b.push_input(b"\x00\x00", token=token_a, timeout_ms=1000)
        self.assertEqual(
            foreign_token_ctx.exception.code, "foreign_token"
        )
        with self.assertRaises(DeviceVoiceError) as foreign_handle_ctx:
            runtime_b.end_text_input(handle=handle_a, timeout_ms=1000)
        self.assertEqual(
            foreign_handle_ctx.exception.code, "foreign_playback_handle"
        )
        self.assertIs(runtime_b.current_handle, handle_b)
        self.assertIs(runtime_b.current_token, token_b)
        self.assertEqual(runtime_b.device_state, "running")
        seq = _RawSeq()
        route = runtime_a.native_event(
            self._route(seq, "synthetic-v15-route-a"),
            timeout_ms=3000,
        )
        self.assertEqual(route[0]["outcome"], "applied")
        self.assertIsNot(runtime_a.current_token, token_a)
        with self.assertRaises(DeviceVoiceError) as stale_ctx:
            runtime_a.push_input(b"\x00\x00", token=token_a, timeout_ms=1000)
        self.assertEqual(stale_ctx.exception.code, "stale_generation")
        with self.assertRaises(DeviceVoiceError) as stale_handle_ctx:
            runtime_a.end_text_input(handle=handle_a, timeout_ms=1000)
        self.assertEqual(
            stale_handle_ctx.exception.code, "stale_playback_handle"
        )
        reconstructed = dataclasses.replace(token_a)
        with self.assertRaises(DeviceVoiceError) as recon_ctx:
            runtime_a.push_input(
                b"\x00\x00", token=reconstructed, timeout_ms=1000
            )
        self.assertEqual(recon_ctx.exception.code, "stale_generation")
        self.assertIs(runtime_b.current_handle, handle_b)
        self.assertIs(runtime_b.current_token, token_b)
        self.assertGreater(runtime_b.current_mouth, 0.0)
        self.assertTrue(runtime_a.close(timeout_ms=5000)["cleanup_ok"])
        self.assertTrue(runtime_b.close(timeout_ms=5000)["cleanup_ok"])

    def test_reentrant_worker_callback_rejected_without_deadlock(self) -> None:
        holder: Dict[str, DeviceVoiceRuntime] = {}
        outcomes: List[str] = []
        fired = threading.Event()

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if fired.is_set():
                return
            fired.set()
            runtime = holder["rt"]
            try:
                runtime.push_input(b"\x00\x00", timeout_ms=100)
                outcomes.append("no_error_push")
            except Exception as exc:
                outcomes.append(str(getattr(exc, "code", type(exc).__name__)))
            try:
                runtime.close(timeout_ms=100)
                outcomes.append("no_error_close")
            except Exception as exc:
                outcomes.append(str(getattr(exc, "code", type(exc).__name__)))
            try:
                diag = runtime.diagnostics()
                outcomes.append(
                    "diag_ok" if isinstance(diag, dict) else "diag_bad"
                )
            except Exception as exc:
                outcomes.append(
                    "diag_" + str(getattr(exc, "code", type(exc).__name__))
                )

        _pool, _device, runtime = self._make(observer=observer)
        holder["rt"] = runtime
        runtime.start(timeout_ms=5000)
        handle = runtime.start_text_turn("v15-r", timeout_ms=3000)
        runtime.append_text_segment(
            "SYNTH_V15_TEXT", "seg-1", timeout_ms=3000
        )
        runtime.end_text_input(handle=handle, timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        runtime.advance_output(10, timeout_ms=3000)
        self.assertTrue(fired.is_set())
        self.assertEqual(
            outcomes.count("runtime_reentrant"), 2
        )
        self.assertIn("diag_ok", outcomes)
        self.assertTrue(runtime.running)
        self.assertTrue(runtime.wait_until_idle(timeout_ms=1000))
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(
            diag["counters"]["rejected_reentrant"], 2
        )
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])


    def test_shared_device_ownership_conflict_and_unowned_close_isolation(
        self,
    ) -> None:
        pool = _TransportPool(options=_options())
        device = pool.device(
            device_id="v15-owner-a",
            session_id="v15-owner-a-session",
            scope_id="v15-owner-a-scope",
        )
        other_device = pool.device(
            device_id="v15-owner-other",
            session_id="v15-owner-other-session",
            scope_id="v15-owner-other-scope",
        )
        wrong_bridge = NativeDeviceEventBridge(other_device)
        try:
            with self.assertRaises(ValueError):
                DeviceVoiceRuntime(device, bridge=wrong_bridge)
        finally:
            wrong_bridge.close()
            other_device.close()

        unowned_device = pool.device(
            device_id="v15-owner-unowned",
            session_id="v15-owner-unowned-session",
            scope_id="v15-owner-unowned-scope",
        )
        unowned_bridge = NativeDeviceEventBridge(unowned_device)
        unowned_runtime = DeviceVoiceRuntime(
            unowned_device, bridge=unowned_bridge, idle_poll_ms=5
        )
        unowned_close = unowned_runtime.close(timeout_ms=1000)
        self.assertTrue(unowned_close["closed"])
        self.assertTrue(unowned_close["cleanup_ok"])
        self.assertFalse(unowned_close["resources_owned"])
        self.assertFalse(unowned_close["device_touched"])
        self.assertFalse(unowned_device.closed)
        self.assertFalse(unowned_bridge.started)
        self.assertFalse(unowned_bridge.closed)
        unowned_bridge.close()
        unowned_device.close()

        # A pre-existing running device may be adopted by exactly one runtime.
        device.start()
        bridge_one = NativeDeviceEventBridge(device)
        bridge_two = NativeDeviceEventBridge(device)
        runtime_one = DeviceVoiceRuntime(
            device, bridge=bridge_one, idle_poll_ms=5
        )
        runtime_two = DeviceVoiceRuntime(
            device, bridge=bridge_two, idle_poll_ms=5
        )
        self.addCleanup(lambda: runtime_two.close(timeout_ms=1000))
        self.addCleanup(lambda: runtime_one.close(timeout_ms=3000))
        barrier = threading.Barrier(3)
        outcomes: Dict[str, object] = {}

        def starter(name: str, rt: DeviceVoiceRuntime) -> None:
            barrier.wait(timeout=2)
            try:
                outcomes[name] = rt.start(timeout_ms=5000)
            except BaseException as exc:
                outcomes[name] = exc

        thread_one = threading.Thread(
            target=starter, args=("one", runtime_one), name="v15-owner-one"
        )
        thread_two = threading.Thread(
            target=starter, args=("two", runtime_two), name="v15-owner-two"
        )
        thread_one.start()
        thread_two.start()
        barrier.wait(timeout=2)
        thread_one.join(timeout=3)
        thread_two.join(timeout=3)
        self.assertFalse(thread_one.is_alive())
        self.assertFalse(thread_two.is_alive())
        names = ("one", "two")
        winners = [name for name in names if isinstance(outcomes[name], dict)]
        losers = [name for name in names if isinstance(outcomes[name], BaseException)]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(losers), 1)
        winner_name = winners[0]
        loser_name = losers[0]
        winner = runtime_one if winner_name == "one" else runtime_two
        loser = runtime_two if winner_name == "one" else runtime_one
        loser_bridge = bridge_two if winner_name == "one" else bridge_one
        self.assertEqual(outcomes[winner_name]["state"], "running")
        self.assertTrue(outcomes[winner_name]["device_adopted"])
        loser_error = outcomes[loser_name]
        self.assertIsInstance(loser_error, VoiceRuntimeError)
        assert isinstance(loser_error, VoiceRuntimeError)
        self.assertEqual(loser_error.code, "runtime_ownership_conflict")
        self.assertEqual(loser.state, "created")
        loser_close = loser.close(timeout_ms=1000)
        self.assertTrue(loser_close["closed"])
        self.assertFalse(loser_close["resources_owned"])
        self.assertFalse(loser_close["device_touched"])
        self.assertFalse(device.closed)
        self.assertEqual(device.state, "running")
        self.assertTrue(winner.running)
        self.assertTrue(winner.bridge.started)
        self.assertFalse(winner.bridge.closed)
        self.assertFalse(loser_bridge.started)
        self.assertFalse(loser_bridge.closed)
        self.assertEqual(
            winner.push_input(b"\x00\x00" * 2, timeout_ms=3000), 2
        )
        close_result = winner.close(timeout_ms=5000)
        self.assertTrue(close_result["cleanup_ok"])
        self.assertTrue(close_result["worker_exited"])
        self.assertTrue(device.closed)
        self.assertTrue(winner.bridge.closed)
        loser_bridge.close()

    def test_control_queue_bounded_coalesced_fair_metrics_and_urgent_priority(
        self,
    ) -> None:
        _pool, device, runtime = self._make(
            max_pending_commands=8,
            max_control_pending=2,
            idle_poll_ms=5,
        )
        runtime.start(timeout_ms=5000)
        original_set_voice = device.set_voice_enabled
        entered = threading.Event()
        release = threading.Event()

        def blocking_set_voice(enabled: object, **kwargs: object) -> object:
            entered.set()
            release.wait(2.0)
            return original_set_voice(enabled, **kwargs)  # type: ignore[arg-type]

        device.set_voice_enabled = blocking_set_voice  # type: ignore[method-assign]
        try:
            blocked = runtime.submit_set_voice_enabled(
                True, timeout_ms=3000
            )
            self.assertTrue(entered.wait(1.0))
            normal_tasks = [
                runtime.submit_push_input(
                    b"\x00\x00" * 4, timeout_ms=3000
                )
                for _ in range(3)
            ]
            diag_results: List[object] = []
            diag_errors: List[BaseException] = []
            diag_threads: List[threading.Thread] = []

            def diag_call() -> None:
                try:
                    diag_results.append(
                        runtime.diagnostics(timeout_ms=3000)
                    )
                except BaseException as exc:
                    diag_errors.append(exc)

            for _ in range(4):
                th = threading.Thread(target=diag_call)
                th.start()
                diag_threads.append(th)
            self.assertTrue(
                self._wait_until(
                    lambda: runtime._counters["diagnostics_requests"] >= 4
                    and runtime._counters["diagnostics_coalesced"] >= 3,
                    2.0,
                )
            )
            self.assertEqual(len(runtime._aux_queue), 1)
            recover_task = runtime.submit_recover(timeout_ms=3000)
            self.assertEqual(len(runtime._aux_queue), 2)
            with self.assertRaises(VoiceRuntimeError) as in_progress:
                runtime.submit_recover(timeout_ms=3000)
            self.assertEqual(
                in_progress.exception.code,
                "runtime_control_in_progress",
            )
            with self.assertRaises(VoiceRuntimeError) as full:
                runtime.submit_resubscribe_native(timeout_ms=3000)
            self.assertEqual(
                full.exception.code, "runtime_control_queue_full"
            )
            release.set()
            blocked.result(timeout_ms=3000)
            for th in diag_threads:
                th.join(timeout=3)
                self.assertFalse(th.is_alive())
            self.assertEqual(diag_errors, [])
            self.assertEqual(len(diag_results), 4)
            with self.assertRaises(DeviceVoiceError) as rec_error:
                recover_task.result(timeout_ms=3000)
            self.assertEqual(rec_error.exception.code, "device_already_running")
            self.assertEqual(
                [task.result(timeout_ms=3000) for task in normal_tasks],
                [4, 4, 4],
            )
            self.assertTrue(runtime.wait_until_idle(timeout_ms=2000))
            diag = runtime.diagnostics(timeout_ms=2000)
            counters = diag["counters"]
            self.assertGreaterEqual(counters["control_queue_rejected"], 1)
            self.assertGreaterEqual(counters["control_coalesced"], 3)
            self.assertGreaterEqual(
                counters["control_in_progress_rejected"], 1
            )
            self.assertGreaterEqual(counters["diagnostics_coalesced"], 3)
            self.assertGreaterEqual(counters["normal_processed"], 3)
            self.assertGreaterEqual(counters["aux_processed"], 2)
            self.assertLessEqual(counters["control_peak"], 2)
            self.assertEqual(diag["queue"]["controls_current"], 0)
            self.assertEqual(diag["queue"]["aux_controls_current"], 0)

            # Under an active control flood, close still preempts and
            # terminates queues before normal/aux progress.
            entered2 = threading.Event()
            release2 = threading.Event()

            def blocking_set_voice2(
                enabled: object, **kwargs: object
            ) -> object:
                entered2.set()
                release2.wait(2.0)
                return original_set_voice(enabled, **kwargs)  # type: ignore[arg-type]

            device.set_voice_enabled = blocking_set_voice2  # type: ignore[method-assign]
            blocked2 = runtime.submit_set_voice_enabled(
                False, timeout_ms=3000
            )
            self.assertTrue(entered2.wait(1.0))
            diag_error2: List[BaseException] = []

            def diag_call2() -> None:
                try:
                    runtime.diagnostics(timeout_ms=3000)
                except BaseException as exc:
                    diag_error2.append(exc)

            diag_thread2 = threading.Thread(target=diag_call2)
            diag_thread2.start()
            self.assertTrue(
                self._wait_until(
                    lambda: len(runtime._aux_queue) >= 1, 2.0
                )
            )
            recover2 = runtime.submit_recover(timeout_ms=3000)
            normal2 = runtime.submit_push_input(
                b"\x00\x00", timeout_ms=3000
            )
            close_box: Dict[str, object] = {}

            def closer() -> None:
                try:
                    close_box["result"] = runtime.close(timeout_ms=3000)
                except BaseException as exc:
                    close_box["error"] = exc

            close_thread = threading.Thread(target=closer)
            close_thread.start()
            self.assertTrue(
                self._wait_until(lambda: runtime.state == "closing", 2.0)
            )
            with self.assertRaises(VoiceRuntimeError) as normal_reject:
                normal2.result(timeout_ms=1000)
            self.assertEqual(
                normal_reject.exception.code, "runtime_closed"
            )
            with self.assertRaises(VoiceRuntimeError) as recover_reject:
                recover2.result(timeout_ms=1000)
            self.assertEqual(
                recover_reject.exception.code, "runtime_closed"
            )
            release2.set()
            close_thread.join(timeout=3)
            self.assertFalse(close_thread.is_alive())
            diag_thread2.join(timeout=3)
            self.assertFalse(diag_thread2.is_alive())
            self.assertNotIn("error", close_box)
            close_result = close_box["result"]
            self.assertTrue(close_result["closed"])
            self.assertTrue(close_result["cleanup_ok"])
            self.assertTrue(close_result["worker_exited"])
            blocked2.result(timeout_ms=3000)
            self.assertEqual(len(diag_error2), 1)
            self.assertEqual(
                getattr(diag_error2[0], "code", None), "runtime_closed"
            )
            final_diag = runtime.diagnostics(timeout_ms=2000)
            self.assertGreaterEqual(
                final_diag["counters"]["urgent_processed"], 1
            )
        finally:
            release.set()
            release2.set() if "release2" in locals() else None
            device.set_voice_enabled = original_set_voice  # type: ignore[method-assign]

    def test_invalid_recover_preserves_pending_events_and_audio(
        self,
    ) -> None:
        _pool, device, runtime = self._make(
            max_pending_commands=8, idle_poll_ms=5
        )
        runtime.start(timeout_ms=5000)
        original_set_voice = device.set_voice_enabled
        entered = threading.Event()
        release = threading.Event()

        def blocking_set_voice(enabled: object, **kwargs: object) -> object:
            entered.set()
            release.wait(2.0)
            return original_set_voice(enabled, **kwargs)  # type: ignore[arg-type]

        device.set_voice_enabled = blocking_set_voice  # type: ignore[method-assign]
        try:
            blocked = runtime.submit_set_voice_enabled(
                False, timeout_ms=3000
            )
            self.assertTrue(entered.wait(1.0))
            seq = _RawSeq()
            native_task = runtime.submit_native_event(
                _raw(
                    schema=DEVICE_EVENT_RAW_SCHEMA,
                    source="appkit",
                    kind="will_sleep",
                    sequence=seq.sequence + 1,
                    observedMs=10,
                ),
                timeout_ms=3000,
            )
            old_push = runtime.submit_push_input(
                b"\x00\x00" * 2, timeout_ms=3000
            )
            recover_task = runtime.submit_recover(timeout_ms=3000)
            release.set()
            blocked.result(timeout_ms=3000)
            native_results = native_task.result(timeout_ms=3000)
            self.assertEqual(
                native_results[0]["kind"], "system_interrupt"
            )
            self.assertEqual(native_results[0]["outcome"], "applied")
            self.assertEqual(runtime.device_state, "interrupted")
            with self.assertRaises(BaseException) as recover_error:
                recover_task.result(timeout_ms=3000)
            self.assertIn(
                getattr(recover_error.exception, "code", None),
                ("device_interrupted", "device_already_running"),
            )
            with self.assertRaises(DeviceVoiceError) as push_error:
                old_push.result(timeout_ms=3000)
            self.assertEqual(push_error.exception.code, "stale_generation")
            self.assertTrue(old_push.dispatched)
            self.assertEqual(
                runtime.diagnostics(timeout_ms=2000)["counters"][
                    "pending_rejected_recovery"
                ],
                0,
            )
        finally:
            release.set()
            device.set_voice_enabled = original_set_voice  # type: ignore[method-assign]
        runtime.close(timeout_ms=5000)

        _pool2, device2, runtime2 = self._make(
            max_pending_commands=8, idle_poll_ms=5
        )
        runtime2.start(timeout_ms=5000)
        original_set_voice2 = device2.set_voice_enabled
        entered2 = threading.Event()
        release2 = threading.Event()

        def blocking_set_voice2(enabled: object, **kwargs: object) -> object:
            entered2.set()
            release2.wait(2.0)
            return original_set_voice2(enabled, **kwargs)  # type: ignore[arg-type]

        device2.set_voice_enabled = blocking_set_voice2  # type: ignore[method-assign]
        try:
            blocked2 = runtime2.submit_set_voice_enabled(
                True, timeout_ms=3000
            )
            self.assertTrue(entered2.wait(1.0))
            push_task = runtime2.submit_push_input(
                b"\x00\x00" * 2, timeout_ms=3000
            )
            recover_task2 = runtime2.submit_recover(timeout_ms=3000)
            release2.set()
            blocked2.result(timeout_ms=3000)
            with self.assertRaises(DeviceVoiceError) as rec_error2:
                recover_task2.result(timeout_ms=3000)
            self.assertEqual(
                rec_error2.exception.code, "device_already_running"
            )
            self.assertEqual(push_task.result(timeout_ms=3000), 2)
            self.assertEqual(runtime2.device_state, "running")
            self.assertEqual(
                runtime2.diagnostics(timeout_ms=2000)["counters"][
                    "pending_rejected_recovery"
                ],
                0,
            )
        finally:
            release2.set()
            device2.set_voice_enabled = original_set_voice2  # type: ignore[method-assign]
        runtime2.close(timeout_ms=5000)

    def test_start_timeout_and_close_during_start_cancel_boot_cleanup(
        self,
    ) -> None:
        pool = _TransportPool(options=_options())
        device = pool.device(
            device_id="v15-boot-a",
            session_id="v15-boot-a-session",
            scope_id="v15-boot-a-scope",
        )
        bridge = _BlockingStartBridge(device)
        runtime = DeviceVoiceRuntime(
            device, bridge=bridge, idle_poll_ms=5
        )
        try:
            with self.assertRaises(VoiceRuntimeError) as timeout_error:
                runtime.start(timeout_ms=30)
            self.assertEqual(
                timeout_error.exception.code, "runtime_start_timeout"
            )
            self.assertTrue(timeout_error.exception.dispatched)
            self.assertTrue(bridge.enter_event.wait(1.0))
            self.assertEqual(runtime.state, "starting")
            bridge.release_event.set()
            self.assertTrue(
                self._wait_until(
                    lambda: not runtime.worker_thread_alive, 3.0
                )
            )
            self.assertEqual(runtime.state, "failed")
            self.assertFalse(runtime.running)
            self.assertFalse(runtime.enabled)
            self.assertTrue(device.closed)
            self.assertTrue(bridge.closed)
            self.assertFalse(runtime._owns_resources)
            self.assertIsNone(
                getattr(device, "_v15_voice_runtime_owner_ref", None)
            )
            close_result = runtime.close(timeout_ms=2000)
            self.assertTrue(close_result["closed"])
            self.assertTrue(close_result["worker_exited"])
            self.assertFalse(close_result["resources_owned"])
        finally:
            bridge.release_event.set()
            if not runtime.closed:
                runtime.close(timeout_ms=2000)

        pool2 = _TransportPool(options=_options())
        device2 = pool2.device(
            device_id="v15-boot-b",
            session_id="v15-boot-b-session",
            scope_id="v15-boot-b-scope",
        )
        bridge2 = _BlockingStartBridge(device2)
        runtime2 = DeviceVoiceRuntime(
            device2, bridge=bridge2, idle_poll_ms=5
        )
        start_box: Dict[str, object] = {}
        close_box: Dict[str, object] = {}

        def start_thread() -> None:
            try:
                start_box["result"] = runtime2.start(timeout_ms=None)
            except BaseException as exc:
                start_box["error"] = exc

        def close_thread() -> None:
            try:
                close_box["result"] = runtime2.close(timeout_ms=3000)
            except BaseException as exc:
                close_box["error"] = exc

        try:
            st = threading.Thread(target=start_thread)
            st.start()
            self.assertTrue(bridge2.enter_event.wait(1.0))
            ct = threading.Thread(target=close_thread)
            ct.start()
            self.assertTrue(
                self._wait_until(
                    lambda: runtime2._boot_terminal_op == "close", 2.0
                )
            )
            bridge2.release_event.set()
            st.join(timeout=3)
            ct.join(timeout=3)
            self.assertFalse(st.is_alive())
            self.assertFalse(ct.is_alive())
            self.assertNotIn("result", start_box)
            start_error = start_box.get("error")
            self.assertIsInstance(start_error, VoiceRuntimeError)
            assert isinstance(start_error, VoiceRuntimeError)
            self.assertIn(
                start_error.code,
                ("runtime_closed", "runtime_start_cancelled"),
            )
            self.assertNotIn("error", close_box)
            close_result2 = close_box["result"]
            self.assertTrue(close_result2["closed"])
            self.assertTrue(close_result2["cleanup_ok"])
            self.assertTrue(close_result2["worker_exited"])
            self.assertFalse(runtime2.worker_thread_alive)
            self.assertTrue(device2.closed)
            self.assertTrue(bridge2.closed)
            self.assertTrue(runtime2.close(timeout_ms=1000)["duplicate"])
        finally:
            bridge2.release_event.set()
            if not runtime2.closed:
                runtime2.close(timeout_ms=3000)

        device3 = pool2.device(
            device_id="v15-boot-c",
            session_id="v15-boot-c-session",
            scope_id="v15-boot-c-scope",
        )
        bridge3 = _BlockingStartBridge(device3)
        runtime3 = DeviceVoiceRuntime(
            device3, bridge=bridge3, idle_poll_ms=5
        )
        try:
            with self.assertRaises(VoiceRuntimeError):
                runtime3.start(timeout_ms=30)
            self.assertTrue(bridge3.enter_event.wait(1.0))
            with self.assertRaises(VoiceRuntimeError) as close_timeout:
                runtime3.close(timeout_ms=30)
            self.assertEqual(
                close_timeout.exception.code, "runtime_timeout"
            )
            self.assertTrue(runtime3.worker_thread_alive)
            bridge3.release_event.set()
            self.assertTrue(
                self._wait_until(
                    lambda: not runtime3.worker_thread_alive, 3.0
                )
            )
            self.assertTrue(device3.closed)
            self.assertTrue(bridge3.closed)
            late_close = runtime3.close(timeout_ms=2000)
            self.assertTrue(late_close["closed"])
            self.assertTrue(late_close["cleanup_ok"])
            self.assertTrue(late_close["worker_exited"])
            self.assertIsNone(
                getattr(device3, "_v15_voice_runtime_owner_ref", None)
            )
        finally:
            bridge3.release_event.set()
            if not runtime3.closed:
                runtime3.close(timeout_ms=3000)

    def test_start_timeout_leaves_preexisting_running_device_untouched(
        self,
    ) -> None:
        pool = _TransportPool(options=_options())
        device = pool.device(
            device_id="v15-boot-preexisting",
            session_id="v15-boot-preexisting-session",
            scope_id="v15-boot-preexisting-scope",
        )
        device.start()
        bridge = _BlockingStartBridge(device)
        runtime = DeviceVoiceRuntime(
            device, bridge=bridge, idle_poll_ms=5
        )
        try:
            with self.assertRaises(VoiceRuntimeError) as timeout_error:
                runtime.start(timeout_ms=30)
            self.assertEqual(
                timeout_error.exception.code, "runtime_start_timeout"
            )
            self.assertTrue(bridge.enter_event.wait(1.0))
            bridge.release_event.set()
            self.assertTrue(
                self._wait_until(
                    lambda: not runtime.worker_thread_alive, 3.0
                )
            )
            self.assertEqual(runtime.state, "failed")
            self.assertFalse(device.closed)
            self.assertEqual(device.state, "running")
            self.assertTrue(bridge.closed)
            self.assertFalse(runtime._owns_resources)
            self.assertIsNone(
                getattr(device, "_v15_voice_runtime_owner_ref", None)
            )
            close_result = runtime.close(timeout_ms=2000)
            self.assertTrue(close_result["closed"])
            self.assertFalse(close_result["resources_owned"])
            self.assertFalse(close_result["device_touched"])
            self.assertFalse(device.closed)
            self.assertEqual(device.state, "running")
        finally:
            bridge.release_event.set()
            if not runtime.closed:
                runtime.close(timeout_ms=2000)
            if not device.closed:
                device.close()

    def test_worker_task_result_reentrant_and_fatal_crash_wakes_tasks(
        self,
    ) -> None:
        holder: Dict[str, RuntimeTask] = {}
        outcomes: List[str] = []
        entered = threading.Event()
        proceed = threading.Event()
        attempted = threading.Event()
        gate = {"on": False}

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            if not gate["on"] or entered.is_set():
                return
            entered.set()
            proceed.wait(2.0)
            try:
                holder["task"].result()
                outcomes.append("no_error_result")
            except BaseException as exc:
                outcomes.append(
                    str(getattr(exc, "code", type(exc).__name__))
                )
            finally:
                attempted.set()

        _pool, _device, runtime = self._make(observer=observer)
        runtime.start(timeout_ms=5000)
        handle = runtime.start_text_turn("v15-rr", timeout_ms=3000)
        runtime.append_text_segment(
            "SYNTH_V15_TEXT", "seg-1", timeout_ms=3000
        )
        runtime.end_text_input(handle=handle, timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        gate["on"] = True
        _ = handle
        advance_task = runtime.submit_advance_output(10, timeout_ms=3000)
        self.assertTrue(entered.wait(1.0))
        queued_task = runtime.submit_push_input(
            b"\x00\x00" * 4, timeout_ms=3000
        )
        holder["task"] = queued_task
        proceed.set()
        self.assertTrue(attempted.wait(2.0))
        advance_task.result(timeout_ms=3000)
        self.assertEqual(queued_task.result(timeout_ms=3000), 4)
        self.assertEqual(outcomes, ["runtime_reentrant"])
        diag = runtime.diagnostics(timeout_ms=2000)
        self.assertGreaterEqual(diag["counters"]["rejected_reentrant"], 1)
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])

        _pool2, device2, runtime2 = self._make(idle_poll_ms=5)
        runtime2.start(timeout_ms=5000)
        crash_entered = threading.Event()
        crash_release = threading.Event()
        original_advance = device2.advance_output

        def fatal_advance(ms: int, **kwargs: object) -> object:
            crash_entered.set()
            crash_release.wait(2.0)
            raise _FatalBaseException("fatal advance")

        device2.advance_output = fatal_advance  # type: ignore[method-assign]
        try:
            first_task = runtime2.submit_advance_output(
                10, timeout_ms=3000
            )
            self.assertTrue(crash_entered.wait(1.0))
            second_task = runtime2.submit_push_input(
                b"\x00\x00" * 4, timeout_ms=3000
            )
            crash_release.set()
            with self.assertRaises(VoiceRuntimeError) as crash_error:
                first_task.result(timeout_ms=3000)
            self.assertEqual(
                crash_error.exception.code, "runtime_worker_crashed"
            )
            with self.assertRaises(VoiceRuntimeError) as second_error:
                second_task.result(timeout_ms=3000)
            self.assertEqual(
                second_error.exception.code, "runtime_worker_exited"
            )
            self.assertTrue(first_task.dispatched)
            self.assertFalse(second_task.dispatched)
            self.assertEqual(
                (first_task._args, first_task._kwargs), ((), {})
            )
            self.assertEqual(
                (second_task._args, second_task._kwargs), ((), {})
            )
            self.assertTrue(
                self._wait_until(
                    lambda: not runtime2.worker_thread_alive, 3.0
                )
            )
            self.assertEqual(runtime2.state, "failed")
            self.assertTrue(device2.closed)
            self.assertTrue(runtime2.bridge.closed)
            self.assertFalse(runtime2._owns_resources)
            self.assertIsNone(
                getattr(device2, "_v15_voice_runtime_owner_ref", None)
            )
            close_result = runtime2.close(timeout_ms=2000)
            self.assertTrue(close_result["closed"])
            self.assertFalse(close_result["resources_owned"])
        finally:
            crash_release.set()
            device2.advance_output = original_advance  # type: ignore[method-assign]
            if not runtime2.closed:
                runtime2.close(timeout_ms=2000)

        _pool3, device3, _runtime3_unused = self._make(idle_poll_ms=5)
        fatal_bridge = _FatalInitBridge(device3)
        runtime3 = DeviceVoiceRuntime(
            device3, bridge=fatal_bridge, idle_poll_ms=5
        )
        try:
            with self.assertRaises(_FatalBaseException):
                runtime3.start(timeout_ms=2000)
            self.assertEqual(runtime3.state, "failed")
            self.assertFalse(runtime3.worker_thread_alive)
            self.assertTrue(device3.closed)
            self.assertTrue(fatal_bridge.closed)
            self.assertFalse(runtime3._owns_resources)
            self.assertIsNone(
                getattr(device3, "_v15_voice_runtime_owner_ref", None)
            )
            cleanup_result = runtime3.close(timeout_ms=2000)
            self.assertTrue(cleanup_result["closed"])
            self.assertTrue(cleanup_result["worker_exited"])
            self.assertFalse(cleanup_result["resources_owned"])
        finally:
            if not runtime3.closed:
                runtime3.close(timeout_ms=2000)

    def test_no_handle_interrupt_isolation_and_mutable_payload_freeze(
        self,
    ) -> None:
        _pool, device, runtime = self._make(
            max_pending_commands=12, idle_poll_ms=5
        )
        runtime.start(timeout_ms=5000)
        original_set_voice = device.set_voice_enabled
        entered = threading.Event()
        release = threading.Event()

        def blocking_set_voice(enabled: object, **kwargs: object) -> object:
            entered.set()
            release.wait(2.0)
            return original_set_voice(enabled, **kwargs)  # type: ignore[arg-type]

        device.set_voice_enabled = blocking_set_voice  # type: ignore[method-assign]
        try:
            blocked = runtime.submit_set_voice_enabled(
                True, timeout_ms=3000
            )
            self.assertTrue(entered.wait(1.0))
            mutable_pcm = bytearray(b"\x01\x00" * 2)
            pcm_task = runtime.submit_push_input(
                mutable_pcm, timeout_ms=3000
            )
            mutable_pcm[:] = b"\x02\x00" * 200
            start_task = runtime.submit_start_text_turn(
                "v15-late", timeout_ms=3000
            )
            interrupt_task = runtime.submit_interrupt_playback(
                "late_interrupt", timeout_ms=3000
            )
            cancel_task = runtime.submit_cancel_playback(
                "late_cancel", timeout_ms=3000
            )
            with self.assertRaises(VoiceRuntimeError) as bad_audio:
                runtime.push_input([1, 2], timeout_ms=1000)  # type: ignore[arg-type]
            self.assertEqual(
                bad_audio.exception.code, "invalid_audio_payload"
            )
            bad_raw = _raw(
                source="appstore",
                kind="will_sleep",
                deviceUID=bytearray(b"mutable"),
            )
            with self.assertRaises(VoiceRuntimeError) as bad_raw_error:
                runtime.native_event(bad_raw, timeout_ms=1000)
            self.assertEqual(
                bad_raw_error.exception.code,
                "invalid_native_event_argument",
            )
            release.set()
            blocked.result(timeout_ms=3000)
            device.set_voice_enabled = original_set_voice  # type: ignore[method-assign]
            self.assertEqual(pcm_task.result(timeout_ms=3000), 2)
            handle = start_task.result(timeout_ms=3000)
            self.assertIsInstance(handle, DevicePlaybackHandle)
            self.assertIs(interrupt_task.result(timeout_ms=3000), False)
            self.assertIs(cancel_task.result(timeout_ms=3000), False)
            self.assertIs(runtime.current_handle, handle)
            runtime.append_text_segment(
                "SYNTH_V15_TEXT", "seg-late", timeout_ms=3000
            )
            self.assertTrue(
                runtime.interrupt_playback(timeout_ms=3000)
            )
            self.assertTrue(runtime.wait_until_idle(timeout_ms=2000))

            seq = _RawSeq()
            baseline = self._route(seq, "synthetic-v15-freeze")
            runtime.native_event(baseline, timeout_ms=3000)
            baseline_route = runtime.route_id
            entered2 = threading.Event()
            release2 = threading.Event()

            def blocking_set_voice2(
                enabled: object, **kwargs: object
            ) -> object:
                entered2.set()
                release2.wait(2.0)
                return original_set_voice(enabled, **kwargs)  # type: ignore[arg-type]

            device.set_voice_enabled = blocking_set_voice2  # type: ignore[method-assign]
            blocked2 = runtime.submit_set_voice_enabled(
                False, timeout_ms=3000
            )
            self.assertTrue(entered2.wait(1.0))
            raw = self._route(seq, "synthetic-v15-freeze")
            raw_task = runtime.submit_native_event(
                raw, timeout_ms=3000
            )
            raw["deviceUID"] = "synthetic-v15-mutated"
            release2.set()
            blocked2.result(timeout_ms=3000)
            raw_result = raw_task.result(timeout_ms=3000)
            self.assertIsInstance(raw_result, list)
            self.assertEqual(runtime.route_id, baseline_route)
            self.assertEqual(raw["deviceUID"], "synthetic-v15-mutated")
            device.set_voice_enabled = original_set_voice  # type: ignore[method-assign]
        finally:
            release.set()
            release2.set() if "release2" in locals() else None
            device.set_voice_enabled = original_set_voice  # type: ignore[method-assign]
        self.assertTrue(runtime.close(timeout_ms=5000)["cleanup_ok"])


@unittest.skipUnless(HELPER_READY, "V14 offline Swift helper not built")
class DeviceVoiceRuntimeDemoStabilityTests(unittest.TestCase):
    def _run_demo(
        self, args: List[str]
    ) -> Tuple[int, Dict[str, object], str]:
        proc = subprocess.run(
            [sys.executable, str(DEMO_PATH), *args],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"},
        )
        raw = proc.stdout.strip()
        report = json.loads(raw)
        return proc.returncode, report, raw

    def test_demo_cli_offline_and_missing_helper_sanitized(self) -> None:
        for flag in ("--offline-only", "--require-native"):
            with self.subTest(flag=flag):
                rc, report, raw = self._run_demo([flag, "--json"])
                self.assertEqual(rc, 0, raw)
                self.assertTrue(report["ok"])
                self.assertIsNone(report["error"])
                self.assertEqual(
                    report["schema"],
                    "v15.voice-runtime-demo-report.v1",
                )
                summary = report["summary"]
                self.assertEqual(
                    summary["schema"], "v15.voice-runtime-demo.v1"
                )
                self.assertTrue(all(summary["checks"].values()))
                self.assertTrue(summary["cleanup"]["cleanup_ok"])
                self.assertTrue(summary["cleanup"]["worker_exited"])
                self.assertEqual(
                    summary["cleanup"]["helper_exit_code"], 0
                )
                self.assertTrue(summary["cleanup"]["duplicate_close"])
                self.assertGreater(
                    summary["counts"]["native_notifications"], 0
                )
                self.assertGreater(
                    summary["counts"][
                        "terminal_receipts_with_consumed_frames"
                    ],
                    0,
                )
                for forbidden in (
                    str(HERE),
                    "/Volumes",
                    "/tmp",
                    "synthetic-route",
                    "Synthetic Output",
                    "SYNTH_V15",
                    "DeviceToken",
                    "owner_id",
                ):
                    self.assertNotIn(forbidden, raw)
        missing = "/tmp/v15-missing-voice-runtime-helper"
        rc, report, raw = self._run_demo(
            ["--require-native", "--helper-path", missing, "--json"]
        )
        self.assertEqual(rc, 3)
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"], "native_unavailable")
        self.assertIsNone(report["summary"])
        self.assertEqual(
            report["schema"], "v15.voice-runtime-demo-report.v1"
        )
        self.assertNotIn(missing, raw)
        self.assertNotIn("/tmp", raw)

    def test_stability_api_and_cli_short_wall_clock(self) -> None:
        report = run_v15_stability(
            seconds=0.35,
            cycle_seconds=0.15,
            tick_ms=10,
            idle_poll_ms=5,
        )
        self.assertEqual(report["schema"], V15_STABILITY_SCHEMA)
        self.assertTrue(report["ok"], report.get("failed_conditions"))
        self.assertTrue(all(report["pass_conditions"].values()))
        self.assertEqual(report["failed_conditions"], [])
        self.assertTrue(
            report["monotonic_elapsed_s"] >= 0.35
        )
        self.assertEqual(report["errors"], [])
        progress = report["progress"]
        conditions = report["pass_conditions"]
        self.assertGreater(progress["ticks"], 0)
        self.assertGreater(progress["native_notifications"], 0)
        self.assertGreater(progress["consumed_frames_total"], 0)
        self.assertEqual(progress["receipt_expected_zero"], 0)
        for name in (
            "ticks_duration_density",
            "advance_progress_density",
            "progress_without_long_stall",
            "cycle_schedule_progress",
            "native_notifications_applied",
            "notification_schedule_gap_bounded",
        ):
            self.assertIn(name, conditions)
            self.assertTrue(conditions[name], name)
        self.assertGreater(progress["min_ticks_required"], 1)
        self.assertGreaterEqual(
            progress["ticks"], progress["min_ticks_required"]
        )
        self.assertGreater(
            progress["min_required_native_notifications"], 1
        )
        self.assertGreaterEqual(
            progress["native_notifications"],
            progress["min_required_native_notifications"],
        )
        self.assertIsNotNone(progress["max_progress_gap_s"])
        self.assertLessEqual(
            progress["max_progress_gap_s"],
            progress["progress_gap_limit_s"],
        )
        self.assertIsNotNone(progress["max_notification_gap_s"])
        self.assertLessEqual(
            progress["max_notification_gap_s"],
            progress["notification_gap_limit_s"],
        )
        self.assertGreater(progress["actual_tick_rate_hz"], 0.0)
        self.assertTrue(report["cleanup"]["runtime_closed"])
        self.assertTrue(report["cleanup"]["helper_exited"])
        self.assertFalse(report["cleanup"]["worker_thread_alive_after"])
        self.assertLessEqual(
            report["resources"]["thread_count_delta"], 0
        )
        raw_report = json.dumps(report, sort_keys=True)
        for forbidden in (
            str(HERE),
            "/Volumes",
            "/tmp",
            "SYNTH_V15",
            "DeviceToken",
            "owner_id",
        ):
            self.assertNotIn(forbidden, raw_report)
        proc = subprocess.run(
            [
                sys.executable,
                str(STABILITY_PATH),
                "--seconds",
                "0.25",
                "--cycle-seconds",
                "0.12",
                "--tick-ms",
                "10",
                "--json",
            ],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        cli_report = json.loads(proc.stdout.strip())
        self.assertTrue(cli_report["ok"], cli_report.get("failed_conditions"))
        self.assertEqual(cli_report["schema"], V15_STABILITY_SCHEMA)
        self.assertTrue(
            int(cli_report["progress"]["consumed_frames_total"]) > 0
        )
        self.assertGreaterEqual(
            int(cli_report["progress"]["ticks"]),
            int(cli_report["progress"]["min_ticks_required"]),
        )
        self.assertTrue(
            cli_report["pass_conditions"]["progress_without_long_stall"]
        )
        self.assertTrue(
            cli_report["pass_conditions"]["ticks_duration_density"]
        )

    def test_readme_v15_example_runs_offline_and_closes(self) -> None:
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        marker = "## 20. V15 单所有者有界语音运行循环"
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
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
        self.assertGreaterEqual(len(blocks), 2)
        code = next(
            block
            for block in blocks
            if "device = DeviceVoiceSession(" in block
        )
        namespace = {"__name__": "__readme_v15_example__"}
        exec(compile(code, "README.md#v15", "exec"), namespace)
        device = namespace.get("device")
        runtime = namespace.get("runtime")
        self.assertIsInstance(device, DeviceVoiceSession)
        self.assertIsInstance(runtime, DeviceVoiceRuntime)
        self.assertTrue(device.closed)
        self.assertTrue(runtime.closed)
        self.assertFalse(runtime.enabled)
        self.assertFalse(runtime.worker_thread_alive)
        diag = runtime.diagnostics()
        self.assertEqual(diag["schema"], RUNTIME_DIAGNOSTICS_SCHEMA)
        self.assertEqual(diag["queue"]["current"], 0)
        self.assertFalse(diag["worker"]["alive"])
        device_diag = diag["device"]
        self.assertEqual(device_diag["counters"]["cleanup_errors"], 0)
        self.assertGreater(device_diag["counters"]["route_switches"], 0)
        bridge_diag = diag["bridge"]
        self.assertTrue(bridge_diag["helper"]["pipes_closed"])
        self.assertTrue(bridge_diag["helper"]["cleanup_ok"])
        self.assertEqual(bridge_diag["helper"]["helper_exit_code"], 0)
        result = namespace["result"]
        self.assertEqual(result[0]["kind"], "route_changed")
        self.assertEqual(result[0]["outcome"], "applied")


if __name__ == "__main__":
    unittest.main()
