#!/usr/bin/env python3
"""V15 offline demo: single-owner bounded voice runtime over V13 + V14.

Uses the compiled Swift offline synthetic event helper (async notification
stream, no edge metadata) through V14 NativeDeviceEventBridge and V13
DeviceVoiceSession under one V15 worker thread.  No live listener, audio
device, microphone/speaker, recording/playback hardware, permission, network
or credential is used.  The report is sanitized and bounded.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DEVICE_EVENT_RAW_SCHEMA,
    DeviceEventBridgeError,
)
from device_voice import DeviceVoiceError, DeviceVoiceSession
from device_voice_runtime import (
    RUNTIME_RESULT_SCHEMA,
    DeviceVoiceRuntime,
    VoiceRuntimeError,
    _safe_error_code,
)
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig


DEMO_REPORT_SCHEMA = "v15.voice-runtime-demo-report.v1"
DEMO_SUMMARY_SCHEMA = "v15.voice-runtime-demo.v1"
BACKEND = "v15_runtime_offline_swift_async_events"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _raw(**fields: object) -> Dict[str, object]:
    result: Dict[str, object] = {"schema": DEVICE_EVENT_RAW_SCHEMA}
    result.update(fields)
    return result


def _options() -> Dict[str, object]:
    return {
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


class _DemoDevicePool:
    def __init__(self) -> None:
        self.tts: List[BoundedSyntheticTransport] = []
        self.asr: List[BoundedNullAsrTransport] = []
        self.device = DeviceVoiceSession(
            device_id="v15-demo-device",
            session_id="v15-demo-session",
            scope_id="v15-demo-scope",
            tts_transport_factory=self._tts,
            asr_transport_factory=self._asr,
            session_options=_options(),
        )

    def _tts(self) -> BoundedSyntheticTransport:
        transport = BoundedSyntheticTransport(chunk_ms=10, segment_ms=200)
        self.tts.append(transport)
        return transport

    def _asr(self) -> BoundedNullAsrTransport:
        transport = BoundedNullAsrTransport()
        self.asr.append(transport)
        return transport


def _push_silence(runtime: DeviceVoiceRuntime, samples: int = 320) -> None:
    data = b"\x00\x00" * samples
    index = 0
    chunk_index = 0
    odd = (1, 3, 17, 63, 101, 257)
    while index < len(data):
        size = odd[chunk_index % len(odd)]
        runtime.push_input(
            data[index : index + size], timeout_ms=3000
        )
        index += size
        chunk_index += 1


def _start_active_playback(
    runtime: DeviceVoiceRuntime, turn_id: str
) -> object:
    handle = runtime.start_text_turn(turn_id, timeout_ms=3000)
    runtime.append_text_segment(
        "SYNTH_V15_DEMO", "seg-1", timeout_ms=3000
    )
    runtime.end_text_input(timeout_ms=3000)
    _push_silence(runtime)
    runtime.advance_output(10, timeout_ms=3000)
    runtime.advance_output(10, timeout_ms=3000)
    _require(
        runtime.current_handle is handle,
        "demo_playback_not_active",
    )
    _require(runtime.current_mouth > 0.0, "demo_lip_not_active")
    return handle


def _terminal_consumed(result: object) -> int:
    if not isinstance(result, dict):
        return 0
    transition = result.get("transition")
    if not isinstance(transition, dict):
        return 0
    receipt = transition.get("terminal_receipt")
    if not isinstance(receipt, dict):
        return 0
    consumed = receipt.get("consumed_frames")
    if not isinstance(consumed, int):
        return 0
    return consumed


def _unavailable_report(code: str) -> Dict[str, object]:
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": False,
        "backend": BACKEND,
        "error": code,
        "summary": None,
    }


def run_demo(*, helper_path: Optional[str] = None) -> Dict[str, object]:
    path = (
        Path(helper_path)
        if helper_path is not None
        else DEFAULT_DEVICE_EVENT_HELPER_PATH
    )
    pool = _DemoDevicePool()
    runtime = DeviceVoiceRuntime(
        pool.device,
        helper_path=path,
        max_pending_commands=8,
        idle_poll_ms=10,
        event_timeout_ms=1500,
    )
    checks: Dict[str, bool] = {}
    normalized_kinds: Dict[str, int] = {}
    origins: Dict[str, int] = {}
    raw_sequence = 0
    handshake: Dict[str, object] = {}
    counts: Dict[str, int] = {
        "native_notifications": 0,
        "events_applied": 0,
        "terminal_receipts_with_consumed_frames": 0,
        "consumed_frames_receipt_total": 0,
    }
    summary: Optional[Dict[str, object]] = None
    error_code: Optional[str] = None
    try:
        _require(not runtime.enabled, "demo_runtime_default_not_disabled")
        _require(runtime.state == "created", "demo_runtime_state_created")
        start_result = runtime.start(timeout_ms=5000)
        _require(start_result["state"] == "running", "demo_start_state")
        raw_handshake = start_result.get("bridge_handshake")
        _require(isinstance(raw_handshake, dict), "demo_handshake_missing")
        handshake = dict(raw_handshake)  # type: ignore[arg-type]
        _require(
            handshake.get("mode") == "offline_synthetic_events",
            "demo_handshake_mode",
        )
        _require(
            handshake.get("real_listeners_registered") is False,
            "demo_live_listener",
        )
        _require(handshake.get("device_io") == "none", "demo_device_io")
        _require(handshake.get("token_channel") is False, "demo_token_channel")
        _require(
            handshake.get("stream_mode")
            == "controlled_async_notification_stream",
            "demo_stream_mode",
        )
        _require(
            handshake.get("edge_metadata") is False,
            "demo_edge_metadata",
        )
        _require(
            handshake.get("engine_observer_scope")
            == "specific_process_av_audio_engine_instance",
            "demo_engine_scope",
        )
        _require(
            handshake.get("workspace_observer_scope")
            == "current_user_workspace_sleep_wake_only",
            "demo_workspace_scope",
        )
        checks["default_disabled_explicit_start"] = True
        checks["offline_swift_async_handshake"] = True

        def send_raw(**fields: object) -> List[Dict[str, object]]:
            nonlocal raw_sequence
            raw_sequence += 1
            fields.setdefault("sequence", raw_sequence)
            fields.setdefault("observedMs", raw_sequence * 10)
            results = runtime.native_event(
                _raw(**fields), timeout_ms=3000
            )
            counts["native_notifications"] += 1
            for item in results:
                kind = str(item.get("kind"))
                if item.get("outcome") in (
                    "applied", "held", "format_rejected"
                ):
                    normalized_kinds[kind] = (
                        normalized_kinds.get(kind, 0) + 1
                    )
                if item.get("outcome") in ("applied", "held"):
                    counts["events_applied"] += 1
                origin = item.get("origin")
                if isinstance(origin, str):
                    origins[origin] = origins.get(origin, 0) + 1
                consumed = _terminal_consumed(item)
                if consumed > 0:
                    counts[
                        "terminal_receipts_with_consumed_frames"
                    ] += 1
                    counts["consumed_frames_receipt_total"] += consumed
            return results

        # 1. Idle worker automatically receives an async Swift-normalized
        # event; the host never calls bridge.pump().
        _require(
            runtime.wait_until_idle(timeout_ms=1000),
            "demo_idle_wait",
        )
        idle = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-route-a",
            deviceName="Synthetic Output A",
            alive=True,
            streamActive=True,
        )
        _require(
            len(idle) == 1 and idle[0]["outcome"] == "applied",
            "demo_idle_event_not_applied",
        )
        _require(idle[0]["kind"] == "route_changed", "demo_idle_kind")
        _require(runtime.device_state == "running", "demo_idle_state")
        checks["idle_event_auto_handled_by_worker"] = True

        # 2. Active playback + same-name reconnect: terminal receipt with real
        # consumed frames, lip zero, old token/handle rejected.
        handle = _start_active_playback(runtime, "v15-a")
        old_token = runtime.current_token
        _require(old_token is not None, "demo_token_missing")
        rebuild = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-route-a2",
            deviceName="Synthetic Output A",
            alive=True,
            streamActive=True,
        )
        _require(
            len(rebuild) == 1
            and rebuild[0]["kind"] == "same_name_reconnect"
            and rebuild[0]["outcome"] == "applied",
            "demo_route_rebuild",
        )
        consumed = _terminal_consumed(rebuild[0])
        _require(consumed > 0, "demo_route_receipt_zero_consumed")
        _require(runtime.device_state == "running", "demo_route_state")
        _require(runtime.current_handle is None, "demo_old_playback_active")
        _require(runtime.current_mouth == 0.0, "demo_lip_not_zero")
        _require(runtime.buffered_samples == 0, "demo_buffer_not_empty")
        stale_token_rejected = False
        try:
            runtime.push_input(b"\x00\x00", token=old_token, timeout_ms=1000)
        except DeviceVoiceError as exc:
            stale_token_rejected = exc.code == "stale_generation"
        _require(stale_token_rejected, "demo_stale_token_not_rejected")
        stale_handle_rejected = False
        try:
            runtime.end_text_input(handle=handle, timeout_ms=1000)  # type: ignore[arg-type]
        except DeviceVoiceError as exc:
            stale_handle_rejected = exc.code == "stale_playback_handle"
        _require(stale_handle_rejected, "demo_stale_handle_not_rejected")
        checks["active_playback_receipt_lip_zero_old_token_handle_stale"] = True

        # 3. Native system interrupt hold and corresponding resume.
        handle2 = _start_active_playback(runtime, "v15-b")
        irq = send_raw(source="appkit", kind="will_sleep")
        _require(
            len(irq) == 1
            and irq[0]["kind"] == "system_interrupt"
            and irq[0]["outcome"] == "applied",
            "demo_interrupt",
        )
        _require(
            _terminal_consumed(irq[0]) > 0,
            "demo_interrupt_receipt_zero",
        )
        _require(runtime.device_state == "interrupted", "demo_interrupt_state")
        _require(runtime.current_mouth == 0.0, "demo_interrupt_lip")
        _require(runtime.current_handle is None, "demo_interrupt_handle")
        _require(runtime.current_token is not None, "demo_interrupt_token")
        _ = handle2
        resume = send_raw(source="appkit", kind="did_wake")
        _require(
            len(resume) == 1
            and resume[0]["kind"] == "system_resume"
            and resume[0]["outcome"] == "applied",
            "demo_resume",
        )
        _require(runtime.device_state == "running", "demo_resume_state")
        _require(runtime.current_mouth == 0.0, "demo_resume_lip")
        checks["system_interrupt_resume_hold_and_matching_end"] = True

        # 4. Reliability loss fails closed in V14/V13 (safety interrupt hold,
        # one consuming receipt, lip zero), rejects normal work until explicit
        # runtime.recover(), then starts a fresh generation.
        _start_active_playback(runtime, "v15-c")
        loss_raised = False
        try:
            runtime.native_event(
                _raw(
                    source="synthetic_lifecycle",
                    kind="reliability_lost",
                    reason="synthetic_v15_loss_fixture",
                    sequence=raw_sequence + 1,
                    observedMs=(raw_sequence + 1) * 10,
                ),
                timeout_ms=2000,
            )
        except DeviceEventBridgeError as exc:
            loss_raised = exc.code == "event_reliability_lost"
        raw_sequence += 1
        _require(loss_raised, "demo_loss_not_raised")
        _require(runtime.bridge_failed, "demo_loss_bridge_not_failed")
        _require(
            runtime.native_failure_code == "event_reliability_lost",
            "demo_loss_native_code",
        )
        _require(runtime.device_state == "interrupted", "demo_loss_state")
        _require(runtime.current_mouth == 0.0, "demo_loss_lip")
        _require(runtime.current_handle is None, "demo_loss_handle")
        loss_diag = runtime.diagnostics(timeout_ms=2000)
        device_diag = loss_diag.get("device")
        receipts = (
            device_diag.get("terminal_receipts")
            if isinstance(device_diag, dict)
            else None
        )
        _require(isinstance(receipts, list), "demo_loss_receipts_missing")
        _require(
            any(
                isinstance(item, dict)
                and int(item.get("consumed_frames", 0) or 0) > 0
                for item in receipts  # type: ignore[union-attr]
            ),
            "demo_loss_receipt_zero",
        )
        post_loss_rejected = False
        try:
            runtime.push_input(b"\x00\x00", timeout_ms=1000)
        except VoiceRuntimeError as exc:
            post_loss_rejected = exc.code == "event_reliability_lost"
        _require(post_loss_rejected, "demo_loss_not_rejected")
        recovered = runtime.recover(timeout_ms=3000)
        _require(recovered["state"] == "running", "demo_recover_state")
        _require(runtime.device_state == "running", "demo_recover_device")
        _require(not runtime.bridge_failed, "demo_recover_bridge_failed")
        _require(
            runtime.native_failure_code is None,
            "demo_recover_native_failure",
        )
        _start_active_playback(runtime, "v15-d")
        checks["reliability_loss_fail_closed_and_explicit_recover"] = True

        close_result = runtime.close(timeout_ms=5000)
        _require(close_result["closed"] is True, "demo_close_flag")
        _require(close_result["cleanup_ok"] is True, "demo_close_cleanup")
        _require(close_result["worker_exited"] is True, "demo_close_worker")
        _require(
            not runtime.worker_thread_alive, "demo_worker_thread_alive"
        )
        bridge_close = close_result.get("bridge_close")
        _require(isinstance(bridge_close, dict), "demo_bridge_close_missing")
        _require(
            bridge_close.get("cleanup_ok") is True,  # type: ignore[union-attr]
            "demo_helper_cleanup",
        )
        _require(
            bridge_close.get("helper_exited") is True,  # type: ignore[union-attr]
            "demo_helper_not_exited",
        )
        _require(
            bridge_close.get("pipes_closed") is True,  # type: ignore[union-attr]
            "demo_helper_pipes",
        )
        _require(
            bridge_close.get("helper_exit_code") == 0,  # type: ignore[union-attr]
            "demo_helper_exit_code",
        )
        duplicate_close = runtime.close(timeout_ms=1000)
        _require(
            duplicate_close.get("duplicate") is True,
            "demo_duplicate_close",
        )
        late_rejected = False
        try:
            runtime.push_input(b"\x00\x00", timeout_ms=500)
        except VoiceRuntimeError as exc:
            late_rejected = exc.code == "runtime_closed"
        _require(late_rejected, "demo_late_not_rejected")
        checks["close_idempotent_cleanup_no_orphan"] = True

        final_diag = runtime.diagnostics()
        final_counters = final_diag.get("counters", {})
        if not isinstance(final_counters, dict):
            final_counters = {}
        summary = {
            "schema": DEMO_SUMMARY_SCHEMA,
            "backend": BACKEND,
            "handshake": {
                "mode": handshake.get("mode"),
                "real_listeners_registered": handshake.get(
                    "real_listeners_registered"
                ),
                "listeners_mode": handshake.get("listeners_mode"),
                "stream_mode": handshake.get("stream_mode"),
                "edge_metadata": handshake.get("edge_metadata"),
                "device_io": handshake.get("device_io"),
                "token_channel": handshake.get("token_channel"),
                "engine_observer_scope": handshake.get(
                    "engine_observer_scope"
                ),
                "workspace_observer_scope": handshake.get(
                    "workspace_observer_scope"
                ),
            },
            "counts": counts,
            "normalized_kinds": normalized_kinds,
            "origins": origins,
            "runtime": {
                "worker_thread_name": runtime.worker_thread_name,
                "worker_thread_alive_after_close": runtime.worker_thread_alive,
                "closes": final_counters.get("closes"),
                "recoveries": final_counters.get("recoveries"),
                "bridge_failures": final_counters.get("bridge_failures"),
                "native_events_applied": final_counters.get(
                    "native_events_applied"
                ),
                "rejected_closed": final_counters.get("rejected_closed"),
                "raw_content_stored_in_diagnostics": False,
            },
            "cleanup": {
                "closed": close_result.get("closed"),
                "cleanup_ok": close_result.get("cleanup_ok"),
                "worker_exited": close_result.get("worker_exited"),
                "helper_exited": bridge_close.get("helper_exited"),
                "helper_exit_code": bridge_close.get("helper_exit_code"),
                "helper_forced_kill": bridge_close.get(
                    "helper_forced_kill"
                ),
                "pipes_closed": bridge_close.get("pipes_closed"),
                "duplicate_close": duplicate_close.get("duplicate"),
            },
            "checks": checks,
        }
    except Exception as exc:
        error_code = _safe_error_code(exc)
        try:
            if not runtime.closed:
                runtime.close(timeout_ms=3000)
        except Exception:
            pass
    if error_code is not None:
        return _unavailable_report(error_code)
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": True,
        "backend": BACKEND,
        "error": None,
        "summary": summary,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V15 offline single-owner voice runtime demo"
    )
    parser.add_argument(
        "--offline-only",
        action="store_true",
        help="run offline Swift helper path (the only supported V15 mode)",
    )
    parser.add_argument(
        "--require-native",
        action="store_true",
        help="require compiled Swift offline helper (no fallback)",
    )
    parser.add_argument(
        "--helper-path",
        default=None,
        help="override compiled Swift device-event helper path",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON report")
    args = parser.parse_args(argv)
    report = run_demo(helper_path=args.helper_path)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok"):
            summary = report.get("summary", {})
            counts = summary.get("counts", {})
            print(
                "V15 runtime demo OK: notifications=%s events=%s "
                "receipts_with_consumed=%s cleanup=%s"
                % (
                    counts.get("native_notifications"),
                    counts.get("events_applied"),
                    counts.get(
                        "terminal_receipts_with_consumed_frames"
                    ),
                    report["summary"]["cleanup"]["cleanup_ok"],  # type: ignore[index]
                )
            )
        else:
            print("V15 runtime demo failed: %s" % report.get("error"))
    if report.get("ok"):
        return 0
    if report.get("error") == "native_unavailable":
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
