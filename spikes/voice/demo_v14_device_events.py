#!/usr/bin/env python3
"""V14 offline demo: Swift native-event normalization -> bounded bridge -> V13.

Every synthetic notification in this demo is sent as raw native-shaped JSON to
the compiled Swift helper and returns through the same Swift normalizer and
Python bridge used for the compiled live receiver source. No live OS listener,
audio device enumeration, microphone, speaker, recording, playback hardware, or
permission is touched. Sanitized JSON summary only (no raw audio/paths/tokens).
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
    NativeDeviceEventBridge,
)
from device_voice import (
    DevicePlaybackHandle,
    DeviceToken,
    DeviceVoiceError,
    DeviceVoiceSession,
)
from native_scene import V06_VAD_CONFIG
from stability_v11 import BoundedNullAsrTransport, BoundedSyntheticTransport
from streaming_asr import AsrConfig
from voice_engine import PcmFormat


DEMO_REPORT_SCHEMA = "v14.device-event-demo-report.v1"
DEMO_SUMMARY_SCHEMA = "v14.device-event-demo.v1"
BACKEND = "swift_device_event_helper_offline_synthetic"
_ODD = (1, 3, 17, 63, 101, 257)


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


def _unavailable_report(code: str) -> Dict[str, object]:
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": False,
        "backend": BACKEND,
        "error": code,
        "summary": None,
    }


class _DemoDevice:
    def __init__(self) -> None:
        self.tts: List[BoundedSyntheticTransport] = []
        self.asr: List[BoundedNullAsrTransport] = []
        self.device = DeviceVoiceSession(
            device_id="v14-demo-device",
            session_id="v14-demo-session",
            scope_id="v14-demo-scope",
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


def _push_silence(
    device: DeviceVoiceSession, token: DeviceToken, samples: int = 320
) -> None:
    data = b"\x00\x00" * samples
    index = 0
    chunk = 0
    while index < len(data):
        size = _ODD[chunk % len(_ODD)]
        device.push_input(data[index : index + size], token=token)
        index += size
        chunk += 1


def _start_active_playback(
    device: DeviceVoiceSession, token: DeviceToken, turn_id: str
) -> DevicePlaybackHandle:
    handle = device.start_text_turn(turn_id, token=token)
    device.append_text_segment("SYNTH_V14_PLACEHOLDER", "seg-1", handle=handle)
    device.end_text_input(handle=handle)
    _push_silence(device, token)
    device.advance_output(10, token=token, device_clock_ms=10)
    device.advance_output(10, token=token, device_clock_ms=20)
    _require(device.active_playback_handle is handle, "demo_playback_not_active")
    _require(device.current_mouth > 0.0, "demo_lip_not_active")
    return handle


def _terminal_consumed(transition: object) -> int:
    if not isinstance(transition, dict):
        return 0
    receipt = transition.get("terminal_receipt")
    if not isinstance(receipt, dict) or not receipt.get("terminal"):
        return 0
    consumed = receipt.get("consumed_frames")
    return int(consumed) if isinstance(consumed, int) else 0


def run_demo(*, helper_path: Optional[str] = None) -> Dict[str, object]:
    path = (
        Path(helper_path)
        if helper_path is not None
        else DEFAULT_DEVICE_EVENT_HELPER_PATH
    )
    host = _DemoDevice()
    device = host.device
    bridge: Optional[NativeDeviceEventBridge] = None
    checks: Dict[str, bool] = {}
    normalized_kinds: Dict[str, int] = {}
    origins: Dict[str, int] = {}
    try:
        token = device.start()["token"]
        bridge = NativeDeviceEventBridge(device, helper_path=path)
        _require(not bridge.enabled, "demo_bridge_default_not_disabled")
        handshake = bridge.start()
        _require(handshake["real_listeners_registered"] is False, "demo_live_listener")
        _require(handshake["device_io"] == "none", "demo_device_io")
        _require(handshake["token_channel"] is False, "demo_token_channel")
        _require(
            handshake["stream_mode"]
            == "controlled_async_notification_stream",
            "demo_stream_mode",
        )
        _require(handshake["edge_metadata"] is False, "demo_edge_metadata")

        raw_sequence = 0

        def send_raw(**fields: object) -> List[Dict[str, object]]:
            nonlocal raw_sequence
            raw_sequence += 1
            fields.setdefault("sequence", raw_sequence)
            fields.setdefault("observedMs", raw_sequence * 10)
            assert bridge is not None
            bridge.inject_raw_event(_raw(**fields))
            results = bridge.pump(wait_ms=1000)
            for item in results:
                kind = str(item.get("kind"))
                if item.get("outcome") in ("applied", "held", "format_rejected"):
                    normalized_kinds[kind] = normalized_kinds.get(kind, 0) + 1
                origin = item.get("origin")
                if isinstance(origin, str):
                    origins[origin] = origins.get(origin, 0) + 1
            return results

        # 1. CoreAudio default output change during actual active playback.
        handle = _start_active_playback(device, token, "v14-turn-1")
        old_token = token
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-route-a",
            deviceName="Synthetic Output A",
            alive=True,
            streamActive=True,
        )
        _require(len(results) == 1, "demo_route_result_count")
        route = results[0]
        _require(route["outcome"] == "applied", "demo_route_not_applied")
        _require(route["kind"] == "route_changed", "demo_route_kind")
        consumed = _terminal_consumed(route.get("transition"))
        _require(consumed > 0, "demo_route_receipt_zero_consumed")
        token = device.token
        assert token is not None
        _require(device.state == "running", "demo_route_state")
        _require(device.active_playback_handle is None, "demo_old_playback_active")
        _require(device.current_mouth == 0.0, "demo_lip_not_zero_after_route")
        _require(device.buffered_samples == 0, "demo_buffer_not_empty")
        stale_rejected = False
        try:
            device.push_input(b"\x00\x00", token=old_token)
        except DeviceVoiceError as exc:
            stale_rejected = exc.code == "stale_generation"
        _require(stale_rejected, "demo_old_token_not_rejected")
        checks["active_playback_route_receipt_and_lip_zero"] = True
        checks["old_token_rejected_no_auto_replay"] = True

        # 2. Same-name reconnect (same name, changed native route identity).
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-route-a2",
            deviceName="Synthetic Output A",
            alive=True,
            streamActive=True,
        )
        _require(
            len(results) == 1
            and results[0]["kind"] == "same_name_reconnect"
            and results[0]["outcome"] == "applied"
            and device.state == "running",
            "demo_same_name_reconnect",
        )
        token = device.token
        assert token is not None
        checks["same_name_reconnect_fresh_generation"] = True

        # 3. AVAudioEngine configuration change -> reconnect, no old content.
        results = send_raw(
            source="av_audio_engine", kind="configuration_changed"
        )
        _require(
            len(results) == 1
            and results[0]["kind"] == "configuration_changed"
            and results[0]["outcome"] == "applied"
            and device.state == "running"
            and device.active_playback_handle is None,
            "demo_avengine_configuration_change",
        )
        token = device.token
        assert token is not None
        checks["av_audio_engine_configuration_reconnect_empty"] = True

        # 4. Stream disconnect -> error; route change must not revive; explicit
        # host recovery is required (never automatic).
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="device_stream_configuration",
            target="output",
            deviceUID="synthetic-route-a2",
            deviceName="Synthetic Output A",
            alive=True,
            streamActive=False,
        )
        _require(
            len(results) == 1
            and results[0]["kind"] == "stream_disconnected"
            and results[0]["outcome"] == "applied"
            and device.state == "error"
            and device.failure_code == "stream_disconnected",
            "demo_stream_disconnected",
        )
        error_token = device.token
        assert error_token is not None
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-route-b",
            deviceName="Synthetic Output B",
            alive=True,
            streamActive=True,
        )
        _require(
            len(results) == 1
            and results[0]["outcome"] == "suppressed"
            and device.state == "error"
            and device.failure_code == "stream_disconnected"
            and device.token is error_token,
            "demo_error_revived_by_route",
        )
        recovered = bridge.recover()
        _require(
            recovered["state"] == "running"
            and device.active_playback_handle is None,
            "demo_explicit_recover_stream",
        )
        token = device.token
        assert token is not None
        checks["stream_disconnect_requires_explicit_recovery"] = True

        # 5. Supported native format change rebuilds; unsupported native format
        # safely rejects and requires explicit recovery (does not auto revive).
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="device_sample_rate",
            target="output",
            deviceUID="synthetic-route-b",
            deviceName="Synthetic Output B",
            alive=True,
            streamActive=True,
            inputSampleRate=16000,
            outputSampleRate=24000,
            inputChannels=1,
            outputChannels=1,
            sampleWidth=2,
        )
        _require(
            len(results) == 1
            and results[0]["kind"] == "format_changed"
            and results[0]["outcome"] == "applied"
            and device.state == "running",
            "demo_supported_format_change",
        )
        token = device.token
        assert token is not None
        checks["supported_format_change_rebuilds"] = True

        handle2 = _start_active_playback(device, token, "v14-turn-2")
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="device_sample_rate",
            target="output",
            deviceUID="synthetic-route-b",
            deviceName="Synthetic Output B",
            alive=True,
            streamActive=True,
            inputSampleRate=48000,
            outputSampleRate=48000,
            inputChannels=2,
            outputChannels=2,
            sampleWidth=2,
        )
        _require(
            len(results) == 1
            and results[0]["kind"] == "format_unsupported"
            and results[0]["outcome"] == "format_rejected"
            and results[0].get("error_code") == "format_unsupported"
            and device.state == "error"
            and device.failure_code == "format_unsupported",
            "demo_unsupported_format_reject",
        )
        consumed = _terminal_consumed(results[0].get("transition"))
        _require(consumed > 0, "demo_format_receipt_zero_consumed")
        _require(device.current_mouth == 0.0, "demo_format_lip_not_zero")
        _require(device.active_playback_handle is None, "demo_format_playback_active")
        format_error_token = device.token
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="device_sample_rate",
            target="output",
            deviceUID="synthetic-route-b",
            deviceName="Synthetic Output B",
            alive=True,
            streamActive=True,
            inputSampleRate=16000,
            outputSampleRate=24000,
            inputChannels=1,
            outputChannels=1,
            sampleWidth=2,
        )
        _require(
            len(results) == 1
            and results[0]["outcome"] == "rejected_state"
            and results[0].get("error_code") == "device_not_running"
            and device.state == "error"
            and device.failure_code == "format_unsupported"
            and device.token is format_error_token,
            "demo_format_error_revived",
        )
        recovered = bridge.recover()
        _require(recovered["state"] == "running", "demo_recover_format")
        token = device.token
        assert token is not None
        checks["unsupported_format_safe_reject_no_revive"] = True

        # 6. macOS sleep/wake notification source -> interrupt hold, route update
        # during hold, loss during hold -> error on wake, explicit recovery.
        _start_active_playback(device, token, "v14-turn-3")
        results = send_raw(source="appkit", kind="will_sleep")
        _require(
            len(results) == 1
            and results[0]["kind"] == "system_interrupt"
            and results[0]["outcome"] == "applied"
            and device.state == "interrupted"
            and device.current_mouth == 0.0,
            "demo_system_interrupt",
        )
        token = device.token
        assert token is not None
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-route-c",
            deviceName="Synthetic Output C",
            alive=True,
            streamActive=True,
        )
        _require(
            len(results) == 1
            and results[0]["outcome"] == "applied"
            and results[0].get("state_after") == "interrupted"
            and results[0]["transition"].get("route_updated_while_interrupted") is True
            and device.state == "interrupted",
            "demo_route_while_interrupted",
        )
        token = device.token
        assert token is not None
        results = send_raw(
            source="coreaudio",
            kind="property_changed",
            selector="device_alive",
            target="output",
            deviceUID="synthetic-route-c",
            deviceName="Synthetic Output C",
            alive=False,
            streamActive=True,
        )
        _require(
            len(results) == 1
            and results[0]["outcome"] == "held"
            and device.state == "interrupted"
            and device.diagnostics()["interrupt_loss_code"] == "device_lost",
            "demo_interrupt_loss_hold",
        )
        loss_token = device.token
        results = send_raw(source="appkit", kind="did_wake")
        _require(
            len(results) == 1
            and results[0]["kind"] == "system_resume"
            and results[0]["outcome"] == "applied"
            and device.state == "error"
            and device.failure_code == "device_lost"
            and device.active_playback_handle is None,
            "demo_wake_after_hold_loss",
        )
        _require(device.token is not None and device.token is not loss_token, "demo_wake_token")
        _require(
            device.diagnostics()["last_transition"]["cleanup"].get(
                "requires_recovery"
            )
            is True,
            "demo_wake_requires_recovery",
        )
        recovered = bridge.recover(route_id=device.route_id)
        _require(recovered["state"] == "running", "demo_recover_hold_loss")
        token = device.token
        assert token is not None
        checks["macos_sleep_wake_hold_loss_explicit_recovery"] = True

        # 7. Synthetic lifecycle source is explicitly distinct from real macOS
        # notification shapes, but travels the same Swift normalizer+bridge.
        results = send_raw(source="synthetic_lifecycle", kind="system_interrupt")
        _require(
            len(results) == 1
            and results[0]["origin"] == "synthetic_lifecycle"
            and device.state == "interrupted",
            "demo_synthetic_lifecycle_interrupt",
        )
        results = send_raw(source="synthetic_lifecycle", kind="system_resume")
        _require(
            len(results) == 1
            and results[0]["origin"] == "synthetic_lifecycle"
            and device.state == "running"
            and device.active_playback_handle is None,
            "demo_synthetic_lifecycle_resume",
        )
        token = device.token
        assert token is not None

        # 8. Duplicate/out-of-order raw native sequence rejected in Swift with
        # no V13 mutation; next valid event still applies.
        before_token = device.token
        before_generation = device.generation
        duplicate_raw = _raw(
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="synthetic-route-c",
            deviceName="Synthetic Output C",
            alive=True,
            streamActive=True,
            sequence=raw_sequence,
            observedMs=raw_sequence * 10,
        )
        bridge.inject_raw_event(duplicate_raw)
        rejected_results = bridge.pump(wait_ms=1000)
        _require(rejected_results == [], "demo_duplicate_not_rejected")
        _require(
            bridge.diagnostics()["counters"]["native_rejected_duplicate"] >= 1
            or bridge.diagnostics()["counters"]["native_rejected_out_of_order"] >= 1,
            "demo_duplicate_counter",
        )
        _require(
            device.token is before_token and device.generation == before_generation,
            "demo_duplicate_mutated_device",
        )
        checks["duplicate_out_of_order_rejected_no_mutation"] = True

        close_result = bridge.close()
        _require(
            close_result["cleanup_ok"] is True
            and close_result["helper_exited"] is True
            and close_result["helper_exit_code"] == 0
            and close_result["pipes_closed"] is True
            and close_result["helper_forced_kill"] is False,
            "demo_bridge_close_cleanup",
        )
        checks["bridge_helper_cleanup"] = True
        bridge_diag = bridge.diagnostics()
        bridge = None

        device_close = device.close()
        _require(
            device_close["state"] == "closed"
            and device.closed
            and device.voice_enabled is False,
            "demo_device_close",
        )
        diag = device.diagnostics()
        _require(diag["counters"]["cleanup_errors"] == 0, "demo_v13_cleanup_errors")
        checks["v13_cleanup_ok"] = True
        _require(all(checks.values()), "demo_checks_not_all_true")

        summary = {
            "schema": DEMO_SUMMARY_SCHEMA,
            "backend": BACKEND,
            "helper": {
                "protocol": handshake["protocol"],
                "mode": handshake["mode"],
                "runtime": handshake["runtime"],
                "device_io": handshake["device_io"],
                "real_listeners_registered": handshake["real_listeners_registered"],
                "listeners_mode": handshake["listeners_mode"],
                "token_channel": handshake["token_channel"],
                "stream_mode": handshake["stream_mode"],
                "edge_metadata": handshake["edge_metadata"],
                "engine_observer_scope": handshake["engine_observer_scope"],
                "workspace_observer_scope": handshake["workspace_observer_scope"],
                "native_live_receiver_compiled": handshake[
                    "native_live_receiver_compiled"
                ],
                "live_registration_default": handshake["live_registration_default"],
                "ios_av_audio_session_interruption_available": handshake[
                    "ios_av_audio_session_interruption_available"
                ],
                "helper_exit_code": close_result["helper_exit_code"],
                "helper_forced_kill": close_result["helper_forced_kill"],
                "pipes_closed": close_result["pipes_closed"],
                "cleanup_ok": close_result["cleanup_ok"],
            },
            "events": {
                "raw_injected": bridge_diag["counters"]["raw_injected"],
                "native_lines_received": bridge_diag["counters"][
                    "native_lines_received"
                ],
                "native_events_accepted": bridge_diag["counters"][
                    "native_events_accepted"
                ],
                "native_events_ignored": bridge_diag["counters"][
                    "native_events_ignored"
                ],
                "native_rejected_duplicate": bridge_diag["counters"][
                    "native_rejected_duplicate"
                ],
                "native_rejected_out_of_order": bridge_diag["counters"][
                    "native_rejected_out_of_order"
                ],
                "native_rejected_invalid": bridge_diag["counters"][
                    "native_rejected_invalid"
                ],
                "native_rejected_unsupported": bridge_diag["counters"][
                    "native_rejected_unsupported"
                ],
                "applied_events": bridge_diag["counters"]["applied_events"],
                "held_loss_events": bridge_diag["counters"]["held_loss_events"],
                "format_rejected_events": bridge_diag["counters"][
                    "format_rejected_events"
                ],
                "suppressed_state_events": bridge_diag["counters"][
                    "suppressed_state_events"
                ],
                "recovery_calls": bridge_diag["counters"]["recovery_calls"],
                "native_state_resets": bridge_diag["counters"][
                    "native_state_resets"
                ],
                "recovery_resets": bridge_diag["counters"][
                    "recovery_resets"
                ],
                "helper_restarts": bridge_diag["counters"]["helper_restarts"],
                "queue_overflow_drops": bridge_diag["counters"][
                    "queue_overflow_drops"
                ],
                "protocol_errors": bridge_diag["counters"]["protocol_errors"],
                "normalized_kinds": normalized_kinds,
                "origins": origins,
            },
            "v13": {
                "state": diag["state"],
                "generations": diag["generation"],
                "voice_enabled": diag["voice_enabled"],
                "cleanup_errors": diag["counters"]["cleanup_errors"],
                "terminal_receipts_total": diag["counters"][
                    "terminal_receipts_total"
                ],
                "route_counters": {
                    "route_switches": diag["counters"]["route_switches"],
                    "reconnects": diag["counters"]["reconnects"],
                    "format_changes": diag["counters"]["format_changes"],
                    "format_rejections": diag["counters"]["format_rejections"],
                    "interrupt_starts": diag["counters"]["interrupt_starts"],
                    "interrupt_ends": diag["counters"]["interrupt_ends"],
                    "device_lost_events": diag["counters"]["device_lost_events"],
                    "stream_disconnected_events": diag["counters"][
                        "stream_disconnected_events"
                    ],
                    "recoveries": diag["counters"]["recoveries"],
                },
                "turns_started_total": diag["counters"]["turns_started"],
            },
            "checks": checks,
            "limitations": [
                "offline synthetic raw notifications only",
                "real macOS listener registration not executed",
                "no hardware/device I/O/network/credentials",
                "iOS AVAudioSession interruption not claimed",
                "live_macos_mode_not_exercised_here",
            ],
        }
        return {
            "schema": DEMO_REPORT_SCHEMA,
            "ok": True,
            "backend": BACKEND,
            "error": None,
            "summary": summary,
        }
    finally:
        if bridge is not None:
            try:
                bridge.close()
            except Exception:
                pass
        if not device.closed:
            try:
                device.close()
            except Exception:
                pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V14 Swift helper -> bounded bridge -> V13 offline demo"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline-only",
        action="store_true",
        help="offline synthetic raw notifications through compiled Swift helper (default)",
    )
    mode.add_argument(
        "--require-native",
        action="store_true",
        help="explicitly require the compiled Swift device-event helper (exit 3 if unavailable)",
    )
    parser.add_argument(
        "--helper-path",
        default=None,
        help="optional explicit path to compiled macos_device_event_bridge helper",
    )
    parser.add_argument("--json", action="store_true", help="emit sanitized JSON report")
    args = parser.parse_args(argv)
    exit_code = 0
    try:
        report = run_demo(helper_path=args.helper_path)
    except (DeviceEventBridgeError, DeviceVoiceError) as exc:
        code = getattr(exc, "code", None) or "native_error"
        report = _unavailable_report(code)
        exit_code = 3 if code == "native_unavailable" else 1
    except Exception:
        report = _unavailable_report("demo_validation_failed")
        exit_code = 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok"):
            summary = report["summary"]
            print(
                "V14 device-event demo OK: mode=%s accepted=%d rejected=%d "
                "recoveries=%d cleanup=%s"
                % (
                    summary["helper"]["mode"],
                    int(summary["events"]["native_events_accepted"]),
                    int(summary["events"]["native_rejected_out_of_order"])
                    + int(summary["events"]["native_rejected_duplicate"]),
                    int(summary["events"]["recovery_calls"]),
                    summary["helper"]["cleanup_ok"],
                )
            )
        else:
            print(
                "V14 device-event demo failed: error=%s"
                % report.get("error")
            )
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
