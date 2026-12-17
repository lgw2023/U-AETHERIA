#!/usr/bin/env python3
"""V16 offline demo: opt-in monotonic auto-drive + bounded output consumption.

Uses the same V15 worker/V13/V14 runtime and compiled Swift offline async
notification helper. The host never calls advance_output; synthetic playback
is advanced by the runtime's monotonic wall-clock lane, and sanitized
generation/time-stamped output items are consumed via poll_output().
No live listener, hardware I/O, network, credential or permission is used.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
from typing import Dict, List, Optional, Sequence

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DEVICE_EVENT_RAW_SCHEMA,
)
from device_voice import DeviceVoiceSession
from device_voice_runtime import (
    OUTPUT_ITEM_SCHEMA,
    DeviceVoiceRuntime,
    VoiceRuntimeError,
    _safe_error_code,
)
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig


DEMO_REPORT_SCHEMA = "v16.voice-runtime-demo-report.v1"
DEMO_SUMMARY_SCHEMA = "v16.voice-runtime-demo.v1"
BACKEND = "v16_auto_advance_offline_swift_async_events"
SECRET_TEXT = "SYNTH_V16_DEMO_SECRET_TEXT_MUST_NOT_LEAK"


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
            device_id="v16-demo-device",
            session_id="v16-demo-session",
            scope_id="v16-demo-scope",
            tts_transport_factory=self._tts,
            asr_transport_factory=self._asr,
            session_options=_options(),
        )

    def _tts(self) -> BoundedSyntheticTransport:
        transport = BoundedSyntheticTransport(chunk_ms=10, segment_ms=100)
        self.tts.append(transport)
        return transport

    def _asr(self) -> BoundedNullAsrTransport:
        transport = BoundedNullAsrTransport()
        self.asr.append(transport)
        return transport


def _unavailable_report(code: str) -> Dict[str, object]:
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": False,
        "backend": BACKEND,
        "error": code,
        "summary": None,
    }


def _receipt_consumed(item: object) -> int:
    if not isinstance(item, dict):
        return 0
    transition = item.get("transition")
    if not isinstance(transition, dict):
        return 0
    receipt = transition.get("terminal_receipt")
    if not isinstance(receipt, dict):
        return 0
    consumed = receipt.get("consumed_frames")
    return int(consumed) if isinstance(consumed, int) else 0


def _collect_items(
    runtime: DeviceVoiceRuntime,
    *,
    until_kind: Optional[str] = None,
    timeout_s: float = 1.5,
    max_items: int = 256,
) -> List[Dict[str, object]]:
    items: List[Dict[str, object]] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline and len(items) < max_items:
        batch = runtime.poll_output(timeout_ms=30, max_items=32)
        items.extend(batch)
        if until_kind is not None and any(
            item.get("kind") == until_kind for item in items
        ):
            break
    return items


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
        auto_advance=True,
        auto_tick_ms=10,
        auto_max_catchup_ticks=4,
        auto_long_pause_ms=1000,
        max_output_pending=32,
        max_pending_commands=8,
        idle_poll_ms=10,
        event_timeout_ms=1500,
    )
    checks: Dict[str, bool] = {}
    counts: Dict[str, int] = {
        "native_notifications": 0,
        "events_applied": 0,
        "auto_ticks_executed": 0,
        "advance_items_consumed": 0,
        "terminal_items_consumed": 0,
        "transition_items_consumed": 0,
        "rendered_frames_24k_consumed": 0,
        "terminal_receipts_with_consumed_frames": 0,
        "consumed_frames_receipt_total": 0,
        "manual_advance_rejected": 0,
        "output_stale_dropped": 0,
    }
    handshake: Dict[str, object] = {}
    summary: Optional[Dict[str, object]] = None
    error_code: Optional[str] = None
    try:
        _require(not runtime.enabled, "demo_runtime_default_not_disabled")
        _require(runtime.auto_enabled, "demo_auto_not_enabled")
        _require(runtime.state == "created", "demo_runtime_state_created")
        _require(runtime.auto_state != "running", "demo_auto_before_start")
        start_result = runtime.start(timeout_ms=5000)
        _require(start_result["state"] == "running", "demo_start_state")
        worker = start_result.get("worker")
        _require(isinstance(worker, dict), "demo_worker_missing")
        _require(
            worker.get("clock_owner")
            == "worker_executes_monotonic_wallclock_advance",
            "demo_worker_clock_owner",
        )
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
        checks["default_off_explicit_start_auto_worker"] = True
        checks["offline_swift_async_handshake"] = True

        for call in (
            lambda: runtime.advance_output(10, timeout_ms=1000),
            lambda: runtime.submit_advance_output(10, timeout_ms=1000),
            lambda: runtime.submit("advance_output", 10, timeout_ms=1000),
        ):
            rejected = False
            try:
                call()
            except VoiceRuntimeError as exc:
                rejected = exc.code == "runtime_auto_advance_enabled"
                if rejected:
                    counts["manual_advance_rejected"] += 1
            _require(rejected, "demo_manual_advance_not_rejected")
        checks["manual_advance_forbidden_in_auto_mode"] = True

        # Idle auto advance: no host advance, no auto-started playback/input.
        idle_items = _collect_items(
            runtime, timeout_s=0.6, max_items=8
        )
        idle_advance = [
            item for item in idle_items if item["kind"] == "advance"
        ]
        _require(len(idle_advance) >= 1, "demo_idle_auto_ticks_missing")
        _require(
            idle_advance[0]["schema"] == OUTPUT_ITEM_SCHEMA,
            "demo_output_item_schema",
        )
        _require(runtime.current_handle is None, "demo_idle_handle")
        idle_diag = runtime.diagnostics(timeout_ms=2000)
        _require(
            idle_diag["device"]["counters"].get("turns_started", 0) == 0,
            "demo_idle_auto_started_turn",
        )
        _require(
            idle_diag["device"]["metrics"].get(
                "accepted_samples_pushed_total", 0
            )
            == 0,
            "demo_idle_auto_faked_input",
        )
        checks["autonomous_idle_advance_without_start_or_fake_input"] = True

        # Synthetic playback advanced only by auto worker; consume output.
        handle = runtime.start_text_turn("v16-demo-a", timeout_ms=3000)
        runtime.append_text_segment(
            SECRET_TEXT, "seg-1", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        active_items = _collect_items(
            runtime, until_kind="terminal", timeout_s=2.0, max_items=256
        )
        advances = [
            item for item in active_items if item["kind"] == "advance"
        ]
        terminals = [
            item for item in active_items if item["kind"] == "terminal"
        ]
        _require(len(advances) >= 3, "demo_auto_active_ticks_missing")
        _require(len(terminals) >= 1, "demo_terminal_item_missing")
        _require(
            any(item["lip_value"] > 0.0 for item in advances),
            "demo_lip_not_observed",
        )
        _require(
            sum(item["rendered_frames_24k_delta"] for item in advances) > 0,
            "demo_rendered_frames_missing",
        )
        terminal = terminals[-1]
        receipts = terminal.get("terminal_receipts")
        _require(
            isinstance(receipts, list) and len(receipts) >= 1,
            "demo_terminal_receipt_missing",
        )
        receipt = receipts[0]  # type: ignore[index]
        _require(receipt["state"] == "completed", "demo_receipt_state")
        _require(
            int(receipt["consumed_frames"]) > 0,
            "demo_receipt_consumed_frames",
        )
        _require(terminal["lip_value"] == 0.0, "demo_terminal_lip_not_zero")
        _require(
            terminal["critical"] is True, "demo_terminal_not_critical"
        )
        _require(
            SECRET_TEXT
            not in json.dumps(active_items, sort_keys=True),
            "demo_output_leaked_text",
        )
        _require(runtime.current_handle is None, "demo_natural_handle")
        checks["auto_advance_real_receipt_lip_zero_no_raw_text"] = True

        # Native async notification while active: new generation invalidates
        # old normal audio/lip items, preserves consumed-frame terminal receipt.
        runtime.start_text_turn("v16-demo-b", timeout_ms=3000)
        runtime.append_text_segment(
            SECRET_TEXT, "seg-2", timeout_ms=3000
        )
        runtime.end_text_input(timeout_ms=3000)
        runtime.push_input(b"\x00\x00" * 320, timeout_ms=3000)
        wait_deadline = time.monotonic() + 1.0
        while time.monotonic() < wait_deadline and runtime.current_mouth <= 0.0:
            time.sleep(0.005)
        _require(runtime.current_mouth > 0.0, "demo_active_lip_before_route")
        route = runtime.native_event(
            _raw(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="synthetic-v16-demo-route",
                deviceName="Synthetic V16 Demo Output",
                alive=True,
                streamActive=True,
                sequence=1,
                observedMs=10,
            ),
            timeout_ms=3000,
        )
        counts["native_notifications"] += 1
        _require(
            len(route) == 1 and route[0]["outcome"] == "applied",
            "demo_native_route_not_applied",
        )
        counts["events_applied"] += 1
        consumed_native = _receipt_consumed(route[0])
        _require(consumed_native > 0, "demo_native_route_no_consumed")
        _require(
            runtime.current_handle is None and runtime.current_mouth == 0.0,
            "demo_route_not_reset",
        )
        route_items = _collect_items(
            runtime, timeout_s=0.5, max_items=128
        )
        _require(
            all(item["generation"] == 2 for item in route_items),
            "demo_old_generation_item_delivered",
        )
        _require(
            any(
                item["kind"] in ("terminal", "transition")
                and item["critical"]
                for item in route_items
            ),
            "demo_route_critical_missing",
        )
        diag_route = runtime.diagnostics(timeout_ms=2000)
        _require(
            diag_route["output"]["stale_dropped"] >= 1,
            "demo_route_stale_not_purged",
        )
        checks["generation_change_purges_old_audio_keeps_terminal"] = True

        # New generation baseline reset: auto advances again without auto
        # playback; transition item was critical and no old audio returned.
        new_gen_deadline = time.monotonic() + 1.0
        new_gen_items: List[Dict[str, object]] = []
        while time.monotonic() < new_gen_deadline:
            new_gen_items.extend(
                runtime.poll_output(timeout_ms=30, max_items=32)
            )
            if any(
                item["kind"] == "advance"
                and item["generation"] == 2
                and item["rendered_frames_24k_delta"] == 0
                for item in new_gen_items
            ):
                break
        _require(
            any(
                item["kind"] == "advance"
                and item["generation"] == 2
                and item["lip_value"] == 0.0
                for item in new_gen_items
            ),
            "demo_new_generation_auto_not_resumed",
        )
        _require(runtime.current_handle is None, "demo_route_auto_playback")
        checks["new_generation_baseline_reset_no_auto_replay"] = True

        for item in (
            idle_items + active_items + route_items + new_gen_items
        ):
            if item["kind"] == "advance":
                counts["advance_items_consumed"] += 1
                counts["rendered_frames_24k_consumed"] += int(
                    item["rendered_frames_24k_delta"]
                )
            elif item["kind"] == "terminal":
                counts["terminal_items_consumed"] += 1
            elif item["kind"] == "transition":
                counts["transition_items_consumed"] += 1
            for raw_receipt in item.get("terminal_receipts", []):
                if isinstance(raw_receipt, dict):
                    consumed = int(raw_receipt.get("consumed_frames", 0))
                    if consumed > 0:
                        counts[
                            "terminal_receipts_with_consumed_frames"
                        ] += 1
                        counts["consumed_frames_receipt_total"] += consumed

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
        checks["close_idempotent_cleanup_no_orphan"] = True

        final_diag = runtime.diagnostics()
        counters = final_diag.get("counters", {})
        if not isinstance(counters, dict):
            counters = {}
        counts["auto_ticks_executed"] = int(
            counters.get("auto_ticks_executed", 0)
        )
        counts["manual_advance_rejected"] = int(
            counters.get("manual_advance_rejected", 0)
        )
        counts["output_stale_dropped"] = int(
            counters.get("output_stale_dropped", 0)
        )
        _require(
            counts["auto_ticks_executed"] >= 3,
            "demo_auto_ticks_not_executed",
        )
        _require(
            final_diag["auto"]["fault_code"] is None,
            "demo_auto_fault",
        )
        _require(
            final_diag["output"]["policy"]["raw_content_stored"] is False,
            "demo_raw_content_stored",
        )
        _require(
            final_diag["auto"]["state"] == "closed",
            "demo_auto_state_after_close",
        )
        _require(
            not final_diag["auto"]["manual_advance_allowed"],
            "demo_manual_advance_policy",
        )
        summary = {
            "schema": DEMO_SUMMARY_SCHEMA,
            "backend": BACKEND,
            "handshake": {
                "mode": handshake.get("mode"),
                "real_listeners_registered": handshake.get(
                    "real_listeners_registered"
                ),
                "stream_mode": handshake.get("stream_mode"),
                "edge_metadata": handshake.get("edge_metadata"),
                "device_io": handshake.get("device_io"),
                "token_channel": handshake.get("token_channel"),
            },
            "counts": counts,
            "runtime": {
                "worker_thread_name": runtime.worker_thread_name,
                "worker_thread_alive_after_close": runtime.worker_thread_alive,
                "auto_enabled": runtime.auto_enabled,
                "raw_content_stored_in_diagnostics": False,
                "manual_advance_allowed": False,
                "output_item_schema": OUTPUT_ITEM_SCHEMA,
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
        description="V16 offline auto-advance / bounded output runtime demo"
    )
    parser.add_argument(
        "--offline-only",
        action="store_true",
        help="run offline Swift helper path (the only supported V16 mode)",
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
                "V16 runtime demo OK: ticks=%s advance_items=%s "
                "receipts_with_consumed=%s cleanup=%s"
                % (
                    counts.get("auto_ticks_executed"),
                    counts.get("advance_items_consumed"),
                    counts.get(
                        "terminal_receipts_with_consumed_frames"
                    ),
                    report["summary"]["cleanup"]["cleanup_ok"],  # type: ignore[index]
                )
            )
        else:
            print("V16 runtime demo failed: %s" % report.get("error"))
    if report.get("ok"):
        return 0
    if report.get("error") == "native_unavailable":
        return 3
    return 1


if __name__ == "__main__":
    sys.exit(main())
