from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from typing import Dict, List, Optional, Tuple

from device_event_bridge import (
    DEFAULT_DEVICE_EVENT_BRIDGE_ENABLED,
    DEFAULT_DEVICE_EVENT_HELPER_PATH,
    DEVICE_EVENT_BRIDGE_DIAGNOSTICS_SCHEMA,
    DEVICE_EVENT_BRIDGE_RESULT_SCHEMA,
    DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA,
    DEVICE_EVENT_HELPER_PROTOCOL,
    DEVICE_EVENT_NORMALIZED_SCHEMA,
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
from test_device_lifecycle import (
    _TransportPool,
    _assert_error,
    _push_odd,
    _start_turn,
)
from voice_engine import PcmFormat


HERE = Path(__file__).resolve().parent
DEMO_PATH = HERE / "demo_v14_device_events.py"
HELPER_READY = os.access(DEFAULT_DEVICE_EVENT_HELPER_PATH, os.X_OK)


def _raw_event(**fields: object) -> Dict[str, object]:
    payload: Dict[str, object] = {
        "schema": DEVICE_EVENT_RAW_SCHEMA,
    }
    payload.update(fields)
    return payload


def _stub_handshake(
    *,
    live: bool = False,
    ok: bool = True,
    error: Optional[str] = None,
    real_listeners_registered: Optional[bool] = None,
    listeners_mode: Optional[str] = None,
) -> Dict[str, object]:
    if real_listeners_registered is None:
        real_listeners_registered = live
    if listeners_mode is None:
        listeners_mode = (
            "live_coreaudio_avengine_workspace_registered"
            if live
            else "offline_synthetic_no_os_registration"
        )
    return {
        "schema": DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA,
        "protocol": DEVICE_EVENT_HELPER_PROTOCOL,
        "role": "macos_device_event_bridge",
        "runtime": "swift_coreaudio_avfoundation_appkit",
        "mode": "live_macos_events" if live else "offline_synthetic_events",
        "subscriptionId": "__SUB__",
        "rawSchema": DEVICE_EVENT_RAW_SCHEMA,
        "normalizedSchema": DEVICE_EVENT_NORMALIZED_SCHEMA,
        "deviceIO": "none",
        "realListenersRegistered": real_listeners_registered,
        "listenersMode": listeners_mode,
        "tokenChannel": False,
        "nativeLiveReceiverCompiled": True,
        "liveRegistrationDefault": False,
        "iosAvAudioSessionInterruptionAvailable": False,
        "streamMode": "controlled_async_notification_stream",
        "edgeMetadata": False,
        "ok": ok,
        "error": error,
        "engineObserverScope": "specific_process_av_audio_engine_instance",
        "workspaceObserverScope": "current_user_workspace_sleep_wake_only",
        "capabilities": ["coreaudio_property_normalization"],
    }


def _stub_normalized_event(
    subscription_id: str,
    *,
    live: bool = False,
    sequence: int = 1,
    **overrides: object,
) -> Dict[str, object]:
    event: Dict[str, object] = {
        "schema": DEVICE_EVENT_NORMALIZED_SCHEMA,
        "protocol": DEVICE_EVENT_HELPER_PROTOCOL,
        "subscriptionId": subscription_id,
        "nativeSequence": sequence,
        "origin": (
            "live_macos"
            if live
            else "synthetic_offline_native_notification"
        ),
        "source": "coreaudio",
        "sourceKind": "property_changed",
        "selector": "default_output",
        "accepted": True,
        "kind": "route_changed",
        "reason": "stub_route_changed",
        "routeId": "route-12345678",
        "target": None,
        "supported": None,
        "format": None,
        "rawSequence": sequence,
        "rawObservedMs": sequence * 10,
        "emittedMonotonicMs": 1000 + sequence,
        "rawDeviceFieldsEmitted": False,
    }
    event.update(overrides)
    return event


class _RawSequencer:
    def __init__(self) -> None:
        self.sequence = 0
        self.observed = 0

    def next(self, **fields: object) -> Dict[str, object]:
        self.sequence += 1
        self.observed += 10
        fields.setdefault("sequence", self.sequence)
        fields.setdefault("observedMs", self.observed)
        return _raw_event(**fields)

    def explicit(
        self,
        *,
        sequence: int,
        observed_ms: int,
        **fields: object,
    ) -> Dict[str, object]:
        fields.setdefault("sequence", sequence)
        fields.setdefault("observedMs", observed_ms)
        return _raw_event(**fields)


class _BridgeMixin:
    def _device(self, device_id: str = "v14-test-device") -> Tuple[_TransportPool, DeviceVoiceSession, DeviceToken]:
        pool = _TransportPool()
        device = pool.device(device_id=device_id)
        token = device.start()["token"]
        self.addCleanup(  # type: ignore[attr-defined]
            lambda: device.close() if not device.closed else None
        )
        return pool, device, token

    def _bridge(
        self,
        device: DeviceVoiceSession,
        **kwargs: object,
    ) -> NativeDeviceEventBridge:
        bridge = NativeDeviceEventBridge(device, **kwargs)  # type: ignore[arg-type]
        self.addCleanup(  # type: ignore[attr-defined]
            lambda: bridge.close() if not bridge.closed else None
        )
        return bridge

    def _start_bridge(
        self,
        device: DeviceVoiceSession,
        **kwargs: object,
    ) -> Tuple[NativeDeviceEventBridge, _RawSequencer]:
        bridge = self._bridge(device, **kwargs)
        handshake = bridge.start()
        self.assertIsInstance(handshake, dict)  # type: ignore[attr-defined]
        return bridge, _RawSequencer()

    def _send(
        self,
        bridge: NativeDeviceEventBridge,
        sequencer: _RawSequencer,
        **fields: object,
    ) -> List[Dict[str, object]]:
        bridge.inject_raw_event(sequencer.next(**fields))
        return bridge.pump(wait_ms=1000)

    def _route_raw(
        self,
        sequencer: _RawSequencer,
        uid: str,
        name: str,
        **extra: object,
    ) -> Dict[str, object]:
        fields: Dict[str, object] = {
            "source": "coreaudio",
            "kind": "property_changed",
            "selector": "default_output",
            "deviceUID": uid,
            "deviceName": name,
            "alive": True,
            "streamActive": True,
        }
        fields.update(extra)
        return sequencer.next(**fields)


class DeviceEventBridgeFailureTests(_BridgeMixin, unittest.TestCase):
    def test_bridge_default_disabled_and_constructor_validation(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        self.addCleanup(lambda: device.close() if not device.closed else None)
        self.assertFalse(DEFAULT_DEVICE_EVENT_BRIDGE_ENABLED)
        bridge = NativeDeviceEventBridge(device)
        self.assertFalse(bridge.enabled)
        self.assertFalse(bridge.started)
        self.assertFalse(bridge.closed)
        _assert_error_nondevice(
            self,
            "bridge_not_started",
            lambda: bridge.inject_raw_event(_raw_event()),
        )
        _assert_error_nondevice(
            self,
            "bridge_not_started",
            lambda: bridge.pump(wait_ms=0),
        )
        diag = bridge.diagnostics()
        self.assertEqual(diag["schema"], DEVICE_EVENT_BRIDGE_DIAGNOSTICS_SCHEMA)
        self.assertFalse(diag["enabled"])
        self.assertFalse(diag["helper"]["ready"])
        self.assertEqual(diag["device"]["state"], "initialized")
        with self.assertRaises(TypeError):
            NativeDeviceEventBridge(object())  # type: ignore[arg-type]
        for kwargs in (
            {"max_queue_events": 0},
            {"max_line_bytes": 0},
            {"max_inflight_raw": 0},
            {"max_results": 0},
            {"handshake_timeout_ms": 0},
            {"command_timeout_ms": -1},
            {"close_timeout_ms": True},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    NativeDeviceEventBridge(device, **kwargs)

    def test_missing_helper_and_terminal_device_fail_explicitly(self) -> None:
        pool, device, _token = self._device()
        missing = HERE / ".build_v06" / "v14-no-such-device-event-helper"
        bridge = self._bridge(device, helper_path=missing)
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.start()
        self.assertEqual(ctx.exception.code, "native_unavailable")
        diag = bridge.diagnostics()
        self.assertEqual(diag["failure_code"], "native_unavailable")
        self.assertFalse(diag["enabled"])
        self.assertFalse(diag["started"])
        self.assertTrue(diag["helper"]["helper_exited"])
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["cleanup_ok"])
        rendered = json.dumps(diag, sort_keys=True)
        self.assertNotIn(str(missing), rendered)
        self.assertNotIn(str(HERE), rendered)
        self.assertNotIn("DeviceToken", rendered)
        self.assertEqual(device.state, "running")
        bridge.close()

        closed_pool = _TransportPool()
        closed_device = closed_pool.device(device_id="closed-device")
        closed_device.start()
        closed_device.close()
        closed_bridge = self._bridge(closed_device)
        with self.assertRaises(DeviceEventBridgeError) as closed_ctx:
            closed_bridge.start()
        self.assertEqual(closed_ctx.exception.code, "device_closed")

        revoked_pool = _TransportPool()
        revoked_device = revoked_pool.device(device_id="revoked-device")
        revoked_device.start()
        revoked_device.revoke()
        self.addCleanup(
            lambda: revoked_device.close()
            if not revoked_device.closed
            else None
        )
        revoked_bridge = self._bridge(revoked_device)
        with self.assertRaises(DeviceEventBridgeError) as revoked_ctx:
            revoked_bridge.start()
        self.assertEqual(revoked_ctx.exception.code, "device_revoked")

    def test_helper_handshake_timeout_and_event_timeout_cleanup(self) -> None:
        tmp_root = HERE / ".build_v06"
        tmp_root.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="v14-test-", dir=tmp_root))
        self.addCleanup(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
        hanging = temp_dir / "hang-helper"
        hanging.write_text("#!/bin/sh\nexec /bin/sleep 5\n", encoding="utf-8")
        hanging.chmod(0o755)
        pool, device, _token = self._device()
        bridge = self._bridge(
            device,
            helper_path=hanging,
            handshake_timeout_ms=80,
            close_timeout_ms=50,
        )
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.start()
        self.assertEqual(ctx.exception.code, "native_handshake_timeout")
        diag = bridge.diagnostics()
        self.assertEqual(diag["failure_code"], "native_handshake_timeout")
        self.assertGreaterEqual(diag["helper"]["timeouts"], 1)
        self.assertTrue(diag["helper"]["helper_exited"])
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertEqual(diag["helper"]["cleanup_errors"], 0)
        self.assertTrue(diag["helper"]["cleanup_ok"])
        self.assertEqual(device.state, "running")

        event_hang = temp_dir / "event-hang-helper"
        handshake = {
            "schema": DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA,
            "protocol": DEVICE_EVENT_HELPER_PROTOCOL,
            "role": "macos_device_event_bridge",
            "runtime": "swift_coreaudio_avfoundation_appkit",
            "mode": "offline_synthetic_events",
            "subscriptionId": "__SUB__",
            "rawSchema": DEVICE_EVENT_RAW_SCHEMA,
            "normalizedSchema": DEVICE_EVENT_NORMALIZED_SCHEMA,
            "deviceIO": "none",
            "realListenersRegistered": False,
            "listenersMode": "offline_synthetic_no_os_registration",
            "tokenChannel": False,
            "nativeLiveReceiverCompiled": True,
            "liveRegistrationDefault": False,
            "iosAvAudioSessionInterruptionAvailable": False,
            "streamMode": "controlled_async_notification_stream",
            "edgeMetadata": False,
            "ok": True,
            "error": None,
            "engineObserverScope": "specific_process_av_audio_engine_instance",
            "workspaceObserverScope": "current_user_workspace_sleep_wake_only",
            "capabilities": ["coreaudio_property_normalization"],
        }
        script = (
            f"#!{sys.executable}\n"
            "import json, sys, time\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(handshake)!r})\n"
            "hs['subscriptionId'] = sub\n"
            "print(json.dumps(hs), flush=True)\n"
            "time.sleep(5)\n"
        )
        event_hang.write_text(script, encoding="utf-8")
        event_hang.chmod(0o755)
        event_bridge = self._bridge(
            device,
            helper_path=event_hang,
            handshake_timeout_ms=500,
            command_timeout_ms=200,
            close_timeout_ms=50,
        )
        event_bridge.start()
        active_token = device.token
        assert active_token is not None
        active_handle = _start_turn(device, active_token, "v14-timeout-turn")
        _push_odd(device, active_token, b"\x00\x00" * 320)
        device.advance_output(10, token=active_token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        seq = _RawSequencer()
        event_bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="timeout-route",
                deviceName="Timeout Route",
                alive=True,
                streamActive=True,
            )
        )
        with self.assertRaises(DeviceEventBridgeError) as timeout_ctx:
            event_bridge.pump(wait_ms=80)
        self.assertEqual(timeout_ctx.exception.code, "native_event_timeout")
        diag = event_bridge.diagnostics()
        self.assertEqual(diag["failure_code"], "native_event_timeout")
        self.assertGreaterEqual(diag["helper"]["timeouts"], 1)
        self.assertTrue(diag["helper"]["helper_exited"])
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["abnormal_exit_detected"])
        self.assertEqual(diag["helper"]["cleanup_errors"], 0)
        # Event reliability loss while active playback fails closed into an
        # interrupt hold: one terminal receipt, zero lip, explicit recovery.
        self.assertEqual(device.state, "interrupted")
        self.assertTrue(diag["safety_held"])
        self.assertGreaterEqual(diag["counters"]["safety_interrupts"], 1)
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        self.assertIsNot(device.token, active_token)
        receipt = diag["history"]["results"][-1]["transition"][
            "terminal_receipt"
        ]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertGreater(receipt["consumed_frames"], 0)
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=active_handle),
        )
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        event_bridge.close()


    def test_live_mode_opt_in_idle_wait_and_no_false_listener_claim(self) -> None:
        # This test uses a protocol-only stub helper (not the Swift live
        # receiver, no CoreAudio/NSWorkspace/AVAudioEngine calls) to verify
        # Python live-mode handshake/idle-wait/cleanup integration safely.
        tmp_root = HERE / ".build_v06"
        tmp_root.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="v14-live-stub-", dir=tmp_root))
        self.addCleanup(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
        live_handshake = {
            "schema": DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA,
            "protocol": DEVICE_EVENT_HELPER_PROTOCOL,
            "role": "macos_device_event_bridge",
            "runtime": "swift_coreaudio_avfoundation_appkit",
            "mode": "live_macos_events",
            "subscriptionId": "__SUB__",
            "rawSchema": DEVICE_EVENT_RAW_SCHEMA,
            "normalizedSchema": DEVICE_EVENT_NORMALIZED_SCHEMA,
            "deviceIO": "none",
            "realListenersRegistered": True,
            "listenersMode": "live_coreaudio_avengine_workspace_registered",
            "tokenChannel": False,
            "nativeLiveReceiverCompiled": True,
            "liveRegistrationDefault": False,
            "iosAvAudioSessionInterruptionAvailable": False,
            "streamMode": "controlled_async_notification_stream",
            "edgeMetadata": False,
            "ok": True,
            "error": None,
            "engineObserverScope": "specific_process_av_audio_engine_instance",
            "workspaceObserverScope": "current_user_workspace_sleep_wake_only",
            "capabilities": ["coreaudio_property_normalization"],
        }
        live_stub = temp_dir / "live-stream-stub"
        script = (
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(live_handshake)!r})\n"
            "hs['subscriptionId'] = sub\n"
            "print(json.dumps(hs), flush=True)\n"
            "for line in sys.stdin:\n"
            "    if 'shutdown' in line:\n"
            "        break\n"
        )
        live_stub.write_text(script, encoding="utf-8")
        live_stub.chmod(0o755)
        pool, device, token = self._device()
        with self.assertRaises(ValueError):
            NativeDeviceEventBridge(device, native_mode="other")
        live_bridge = self._bridge(
            device,
            helper_path=live_stub,
            native_mode="live_macos",
            handshake_timeout_ms=500,
            close_timeout_ms=200,
        )
        self.assertFalse(live_bridge.enabled)
        self.assertFalse(live_bridge.started)
        self.assertEqual(live_bridge.native_mode, "live_macos")
        _assert_error_nondevice(
            self,
            "live_mode_injection_disabled",
            lambda: live_bridge.inject_raw_event(_raw_event()),
        )
        handshake = live_bridge.start()
        self.assertEqual(handshake["mode"], "live_macos_events")
        self.assertEqual(handshake["native_mode"], "live_macos")
        self.assertTrue(handshake["real_listeners_registered"])
        self.assertEqual(
            handshake["listeners_mode"],
            "live_coreaudio_avengine_workspace_registered",
        )
        diag = live_bridge.diagnostics()
        self.assertTrue(diag["normalization"]["live_mode_selected"])
        self.assertFalse(
            diag["normalization"]["offline_cannot_launch_live_helper"]
        )
        self.assertTrue(diag["helper"]["real_listeners_registered"])
        started = time.monotonic()
        self.assertEqual(live_bridge.pump(wait_ms=80), [])
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 0.04)
        self.assertLess(elapsed, 1.5)
        self.assertGreaterEqual(
            live_bridge.diagnostics()["counters"]["live_idle_waits"], 1
        )
        self.assertEqual(device.state, "running")
        self.assertIs(device.token, token)
        closed = live_bridge.close()
        self.assertTrue(closed["cleanup_ok"])
        self.assertEqual(closed["helper_exit_code"], 0)

        failed_handshake = dict(live_handshake)
        failed_handshake.update(
            {
                "realListenersRegistered": False,
                "listenersMode": "live_registration_failed",
                "ok": False,
                "error": "native_listener_install_failed",
            }
        )
        failed_stub = temp_dir / "live-failed-stub"
        failed_script = (
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(failed_handshake)!r})\n"
            "hs['subscriptionId'] = sub\n"
            "print(json.dumps(hs), flush=True)\n"
            "sys.exit(1)\n"
        )
        failed_stub.write_text(failed_script, encoding="utf-8")
        failed_stub.chmod(0o755)
        failed_bridge = self._bridge(
            device,
            helper_path=failed_stub,
            native_mode="live_macos",
            handshake_timeout_ms=500,
            close_timeout_ms=200,
        )
        with self.assertRaises(DeviceEventBridgeError) as failed_ctx:
            failed_bridge.start()
        self.assertEqual(
            failed_ctx.exception.code, "native_listener_install_failed"
        )
        failed_diag = failed_bridge.diagnostics()
        self.assertEqual(
            failed_diag["failure_code"], "native_listener_install_failed"
        )
        self.assertFalse(failed_diag["enabled"])
        self.assertFalse(failed_diag["started"])
        self.assertFalse(failed_diag["helper"]["real_listeners_registered"])
        self.assertTrue(failed_diag["helper"]["pipes_closed"])
        self.assertEqual(device.state, "running")
        self.assertIs(device.token, token)
        failed_bridge.close()

    def test_malformed_handshake_and_pipe_protocol_fail_cleanup(self) -> None:
        tmp_root = HERE / ".build_v06"
        tmp_root.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="v14-proto-", dir=tmp_root))
        self.addCleanup(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
        bad_handshake = temp_dir / "bad-handshake"
        bad_handshake.write_text(
            "#!/bin/sh\nprintf 'not-json\n'\n/bin/sleep 5\n",
            encoding="utf-8",
        )
        bad_handshake.chmod(0o755)
        pool, device, token = self._device()
        bridge = self._bridge(
            device,
            helper_path=bad_handshake,
            handshake_timeout_ms=200,
            close_timeout_ms=50,
        )
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.start()
        self.assertEqual(ctx.exception.code, "native_protocol_error")
        diag = bridge.diagnostics()
        self.assertEqual(diag["failure_code"], "native_protocol_error")
        self.assertGreaterEqual(diag["counters"]["protocol_errors"], 1)
        self.assertTrue(diag["helper"]["helper_exited"])
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["cleanup_ok"])
        self.assertEqual(device.state, "running")
        self.assertIs(device.token, token)
        bridge.close()

        handshake = {
            "schema": DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA,
            "protocol": DEVICE_EVENT_HELPER_PROTOCOL,
            "role": "macos_device_event_bridge",
            "runtime": "swift_coreaudio_avfoundation_appkit",
            "mode": "offline_synthetic_events",
            "subscriptionId": "__SUB__",
            "rawSchema": DEVICE_EVENT_RAW_SCHEMA,
            "normalizedSchema": DEVICE_EVENT_NORMALIZED_SCHEMA,
            "deviceIO": "none",
            "realListenersRegistered": False,
            "listenersMode": "offline_synthetic_no_os_registration",
            "tokenChannel": False,
            "nativeLiveReceiverCompiled": True,
            "liveRegistrationDefault": False,
            "iosAvAudioSessionInterruptionAvailable": False,
            "streamMode": "controlled_async_notification_stream",
            "edgeMetadata": False,
            "ok": True,
            "error": None,
            "engineObserverScope": "specific_process_av_audio_engine_instance",
            "workspaceObserverScope": "current_user_workspace_sleep_wake_only",
            "capabilities": ["coreaudio_property_normalization"],
        }
        bad_pipe = temp_dir / "bad-pipe"
        script = (
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(handshake)!r})\n"
            "hs['subscriptionId'] = sub\n"
            "print(json.dumps(hs), flush=True)\n"
            "sys.stdin.readline()\n"
            "print('not-json-normalized', flush=True)\n"
            "for line in sys.stdin:\n"
            "    pass\n"
        )
        bad_pipe.write_text(script, encoding="utf-8")
        bad_pipe.chmod(0o755)
        pipe_bridge = self._bridge(
            device,
            helper_path=bad_pipe,
            handshake_timeout_ms=300,
            close_timeout_ms=100,
        )
        pipe_bridge.start()
        pipe_bridge.inject_raw_event(
            _raw_event(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="bad-pipe-route",
                deviceName="Bad Pipe Route",
                alive=True,
                streamActive=True,
            )
        )
        with self.assertRaises(DeviceEventBridgeError) as pipe_ctx:
            pipe_bridge.pump(wait_ms=200)
        self.assertEqual(pipe_ctx.exception.code, "native_protocol_error")
        pipe_diag = pipe_bridge.diagnostics()
        self.assertEqual(pipe_diag["failure_code"], "native_protocol_error")
        self.assertTrue(pipe_diag["safety_held"])
        self.assertTrue(pipe_diag["reliability_lost"])
        self.assertGreaterEqual(pipe_diag["counters"]["protocol_errors"], 1)
        self.assertTrue(pipe_diag["helper"]["helper_exited"])
        self.assertTrue(pipe_diag["helper"]["pipes_closed"])
        self.assertTrue(pipe_diag["helper"]["cleanup_ok"])
        # Pipe protocol loss while running fails closed too (no active receipt).
        self.assertEqual(device.state, "interrupted")
        self.assertTrue(pipe_bridge.close()["cleanup_ok"])


    def test_handshake_glued_fragmented_exited_failure_and_line_limit(self) -> None:
        tmp_root = HERE / ".build_v06"
        tmp_root.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="v14-handshake-", dir=tmp_root))
        self.addCleanup(lambda: shutil.rmtree(temp_dir, ignore_errors=True))

        def write_stub(name: str, body: str) -> Path:
            path = temp_dir / name
            path.write_text(f"#!{sys.executable}\n" + body, encoding="utf-8")
            path.chmod(0o755)
            return path

        # 1) Live protocol stub writes handshake + first normalized event in a
        # single os.write call and then sends no further stdout; pump must
        # process the preserved remainder without waiting for new pipe input.
        pool, device, _token = self._device(device_id="v14-glued-live")
        live_hs = _stub_handshake(live=True)
        glued = write_stub(
            "glued-live",
            "import json, os, sys\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(live_hs)!r})\n"
            "hs['subscriptionId'] = sub\n"
            f"ev = json.loads({json.dumps(_stub_normalized_event('__SUB__', live=True))!r})\n"
            "ev['subscriptionId'] = sub\n"
            "os.write(1, (json.dumps(hs) + '\\n' + json.dumps(ev) + '\\n').encode())\n"
            "for line in sys.stdin:\n"
            "    if 'shutdown' in line:\n"
            "        break\n",
        )
        live_bridge = self._bridge(
            device,
            helper_path=glued,
            native_mode="live_macos",
            handshake_timeout_ms=500,
            close_timeout_ms=200,
        )
        live_bridge.start()
        results = live_bridge.pump(wait_ms=200)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["kind"], "route_changed")
        self.assertEqual(results[0]["outcome"], "applied")
        self.assertEqual(results[0]["origin"], "live_macos")
        self.assertEqual(device.route_id, "route-12345678")
        self.assertEqual(
            live_bridge.diagnostics()["counters"]["native_lines_received"], 1
        )
        self.assertTrue(live_bridge.close()["cleanup_ok"])

        # 2) Offline protocol stub fragments handshake + first event across
        # writes; start() must accept the split handshake and pump the event.
        pool, device, _token = self._device(device_id="v14-fragmented")
        frag_hs = _stub_handshake(live=False)
        fragmented = write_stub(
            "fragmented",
            "import json, os, sys, time\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(frag_hs)!r})\n"
            "hs['subscriptionId'] = sub\n"
            f"ev = json.loads({json.dumps(_stub_normalized_event('__SUB__'))!r})\n"
            "ev['subscriptionId'] = sub\n"
            "data = (json.dumps(hs) + '\\n' + json.dumps(ev) + '\\n').encode()\n"
            "third = max(1, len(data) // 3)\n"
            "os.write(1, data[:third]); time.sleep(0.03)\n"
            "os.write(1, data[third:third * 2]); time.sleep(0.03)\n"
            "os.write(1, data[third * 2:])\n"
            "for line in sys.stdin:\n"
            "    if 'shutdown' in line:\n"
            "        break\n",
        )
        frag_bridge = self._bridge(
            device,
            helper_path=fragmented,
            handshake_timeout_ms=1000,
            close_timeout_ms=200,
        )
        frag_bridge.start()
        results = frag_bridge.pump(wait_ms=300)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["kind"], "route_changed")
        self.assertEqual(results[0]["outcome"], "applied")
        self.assertEqual(device.route_id, "route-12345678")
        self.assertTrue(frag_bridge.close()["cleanup_ok"])

        # 3) A live stub that reports installation failure and exits
        # immediately must be reported as native_listener_install_failed, not
        # masked by helper_exited.
        pool, device, _token = self._device(device_id="v14-exit-failure")
        failed_hs = _stub_handshake(
            live=True,
            ok=False,
            error="native_listener_install_failed",
            real_listeners_registered=False,
            listeners_mode="live_registration_failed",
        )
        short_lived = write_stub(
            "short-lived-failure",
            "import json, os, sys\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(failed_hs)!r})\n"
            "hs['subscriptionId'] = sub\n"
            "os.write(1, (json.dumps(hs) + '\\n').encode())\n"
            "os._exit(1)\n",
        )
        exit_bridge = self._bridge(
            device,
            helper_path=short_lived,
            native_mode="live_macos",
            handshake_timeout_ms=500,
            close_timeout_ms=200,
        )
        with self.assertRaises(DeviceEventBridgeError) as exit_ctx:
            exit_bridge.start()
        self.assertEqual(
            exit_ctx.exception.code, "native_listener_install_failed"
        )
        self.assertEqual(
            exit_bridge.diagnostics()["failure_code"],
            "native_listener_install_failed",
        )
        self.assertTrue(exit_bridge.diagnostics()["helper"]["pipes_closed"])
        exit_bridge.close()

        # 4) Line length bound still applies to a glued remainder line.
        pool, device, _token = self._device(device_id="v14-glued-toolong")
        line_hs = _stub_handshake(live=False)
        oversized_event = _stub_normalized_event("__SUB__", pad="x" * 3000)
        oversized = write_stub(
            "glued-oversized",
            "import json, os, sys\n"
            "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
            f"hs = json.loads({json.dumps(line_hs)!r})\n"
            "hs['subscriptionId'] = sub\n"
            f"ev = json.loads({json.dumps(oversized_event)!r})\n"
            "ev['subscriptionId'] = sub\n"
            "os.write(1, (json.dumps(hs) + '\\n' + json.dumps(ev) + '\\n').encode())\n"
            "for line in sys.stdin:\n"
            "    pass\n",
        )
        limit_bridge = self._bridge(
            device,
            helper_path=oversized,
            handshake_timeout_ms=500,
            close_timeout_ms=100,
            max_line_bytes=2048,
        )
        limit_bridge.start()
        with self.assertRaises(DeviceEventBridgeError) as limit_ctx:
            limit_bridge.pump(wait_ms=200)
        self.assertEqual(limit_ctx.exception.code, "native_protocol_error")
        limit_diag = limit_bridge.diagnostics()
        self.assertEqual(limit_diag["failure_code"], "native_protocol_error")
        self.assertTrue(limit_diag["safety_held"])
        self.assertTrue(limit_diag["helper"]["pipes_closed"])
        self.assertTrue(limit_diag["helper"]["cleanup_ok"])
        self.assertEqual(device.state, "interrupted")
        limit_bridge.close()

    def test_normalized_protocol_field_types_fail_closed_without_typeerror(self) -> None:
        tmp_root = HERE / ".build_v06"
        tmp_root.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="v14-types-", dir=tmp_root))
        self.addCleanup(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
        cases = (
            ("origin_list", {"origin": []}),
            ("origin_dict", {"origin": {}}),
            ("source_list", {"source": []}),
            ("source_dict", {"source": {}}),
            ("kind_list", {"kind": []}),
            ("kind_dict", {"kind": {}}),
            (
                "reject_list",
                {"accepted": False, "kind": None, "rejectCode": []},
            ),
            (
                "reject_dict",
                {"accepted": False, "kind": None, "rejectCode": {}},
            ),
        )
        for case_name, overrides in cases:
            with self.subTest(case=case_name):
                pool, device, _token = self._device(
                    device_id=f"v14-types-{case_name}"
                )
                hs = _stub_handshake(live=False)
                event = _stub_normalized_event("__SUB__", **overrides)
                stub = temp_dir / f"stub-{case_name}"
                stub.write_text(
                    f"#!{sys.executable}\n"
                    "import json, os, sys\n"
                    "sub = sys.argv[sys.argv.index('--subscription-id') + 1]\n"
                    f"hs = json.loads({json.dumps(hs)!r})\n"
                    "hs['subscriptionId'] = sub\n"
                    f"ev = json.loads({json.dumps(event)!r})\n"
                    "ev['subscriptionId'] = sub\n"
                    "os.write(1, (json.dumps(hs) + '\\n' + json.dumps(ev) + '\\n').encode())\n"
                    "for line in sys.stdin:\n"
                    "    pass\n",
                    encoding="utf-8",
                )
                stub.chmod(0o755)
                bridge = self._bridge(
                    device,
                    helper_path=stub,
                    handshake_timeout_ms=500,
                    close_timeout_ms=100,
                )
                bridge.start()
                with self.assertRaises(DeviceEventBridgeError) as ctx:
                    bridge.pump(wait_ms=200)
                self.assertEqual(ctx.exception.code, "native_protocol_error")
                diag = bridge.diagnostics()
                self.assertEqual(
                    diag["failure_code"], "native_protocol_error"
                )
                self.assertTrue(diag["safety_held"])
                self.assertTrue(diag["helper"]["helper_exited"])
                self.assertTrue(diag["helper"]["pipes_closed"])
                self.assertTrue(diag["helper"]["cleanup_ok"])
                self.assertEqual(device.state, "interrupted")
                bridge.close()


def _assert_error_nondevice(
    case: unittest.TestCase, code: str, action: object
) -> DeviceEventBridgeError:
    try:
        action()  # type: ignore[operator]
    except DeviceEventBridgeError as exc:
        case.assertEqual(exc.code, code)
        return exc
    case.fail("expected DeviceEventBridgeError(%s)" % code)


@unittest.skipUnless(HELPER_READY, "V14 native device-event helper not built")
class DeviceEventBridgeTests(_BridgeMixin, unittest.TestCase):
    def test_swift_helper_direct_protocol_and_normalization(self) -> None:
        sub = "v14-direct-sub"
        def raw_command(**raw_fields: object):
            return {"op": "inject_synthetic", "raw": _raw_event(**raw_fields)}

        commands: List[Dict[str, object]] = [
            raw_command(
                source="coreaudio", kind="property_changed",
                selector="default_output", sequence=1, observedMs=10,
                deviceUID="direct-route-a", deviceName="Direct Route A",
                alive=True, streamActive=True,
            ),
            raw_command(
                source="coreaudio", kind="property_changed",
                selector="default_output", sequence=2, observedMs=20,
                deviceUID="direct-route-a2", deviceName="Direct Route A",
                alive=True, streamActive=True,
            ),
            raw_command(
                source="coreaudio", kind="property_changed",
                selector="device_sample_rate", target="output",
                sequence=3, observedMs=30,
                deviceUID="direct-route-a2", deviceName="Direct Route A",
                alive=True, streamActive=True,
                inputSampleRate=16000, outputSampleRate=24000,
                inputChannels=1, outputChannels=1, sampleWidth=2,
            ),
            raw_command(
                source="coreaudio", kind="property_changed",
                selector="device_sample_rate", target="output",
                sequence=4, observedMs=40,
                deviceUID="direct-route-a2", deviceName="Direct Route A",
                alive=True, streamActive=True,
                inputSampleRate=48000, outputSampleRate=48000,
                inputChannels=2, outputChannels=2, sampleWidth=2,
            ),
            raw_command(
                source="av_audio_engine", kind="configuration_changed",
                sequence=5, observedMs=50,
            ),
            raw_command(
                source="appkit", kind="will_sleep",
                sequence=6, observedMs=60,
            ),
            raw_command(
                source="appkit", kind="did_wake",
                sequence=7, observedMs=70,
            ),
            raw_command(
                source="synthetic_lifecycle", kind="system_interrupt",
                sequence=8, observedMs=80,
            ),
            raw_command(
                source="synthetic_lifecycle", kind="system_interrupt",
                sequence=8, observedMs=80,
            ),
            raw_command(
                source="synthetic_lifecycle", kind="system_interrupt",
                sequence=9, observedMs=1,
            ),
            raw_command(schema="bogus", source="coreaudio"),
            raw_command(
                source="coreaudio", kind="bogus_kind",
                selector="default_output",
            ),
            raw_command(
                source="coreaudio", kind="property_changed",
                selector="device_sample_rate", target="output",
                sequence=9, observedMs=2_000_000_000,
                deviceUID="direct-route-a2", deviceName="Direct Route A",
                alive=True, streamActive=True,
            ),
            {"op": "shutdown"},
        ]
        payload = "\n".join(json.dumps(item) for item in commands) + "\n"
        proc = subprocess.run(
            [
                str(DEFAULT_DEVICE_EVENT_HELPER_PATH),
                "--offline-synthetic-events",
                "--subscription-id",
                sub,
            ],
            input=payload,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        self.assertEqual(len(lines), 14)
        handshake = json.loads(lines[0])
        self.assertEqual(handshake["schema"], DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA)
        self.assertEqual(handshake["protocol"], DEVICE_EVENT_HELPER_PROTOCOL)
        self.assertEqual(handshake["mode"], "offline_synthetic_events")
        self.assertEqual(handshake["subscriptionId"], sub)
        self.assertEqual(handshake["deviceIO"], "none")
        self.assertFalse(handshake["realListenersRegistered"])
        self.assertFalse(handshake["tokenChannel"])
        self.assertTrue(handshake["nativeLiveReceiverCompiled"])
        self.assertFalse(handshake["liveRegistrationDefault"])
        self.assertFalse(handshake["iosAvAudioSessionInterruptionAvailable"])
        self.assertEqual(
            handshake["streamMode"], "controlled_async_notification_stream"
        )
        self.assertFalse(handshake["edgeMetadata"])
        self.assertTrue(handshake["ok"])
        self.assertIsNone(handshake["error"])
        self.assertEqual(
            handshake["engineObserverScope"],
            "specific_process_av_audio_engine_instance",
        )
        self.assertEqual(
            handshake["workspaceObserverScope"],
            "current_user_workspace_sleep_wake_only",
        )
        events = [json.loads(line) for line in lines[1:]]
        self.assertEqual(len(events), 13)
        self.assertEqual(
            [event["nativeSequence"] for event in events],
            list(range(1, 14)),
        )
        for event in events:
            self.assertEqual(event["schema"], DEVICE_EVENT_NORMALIZED_SCHEMA)
            self.assertEqual(event["protocol"], DEVICE_EVENT_HELPER_PROTOCOL)
            self.assertEqual(event["subscriptionId"], sub)
            self.assertFalse(event["rawDeviceFieldsEmitted"])
            self.assertNotIn("edgeEpoch", event)
            self.assertNotIn("edgeSeq", event)
            self.assertNotIn("token", event)
            self.assertNotIn("deviceUID", event)
            self.assertNotIn("deviceName", event)
        joined = "\n".join(lines[1:])
        self.assertNotIn("direct-route-a", joined)
        self.assertNotIn("Direct Route A", joined)
        (
            route1, same_name, fmt_ok, fmt_bad, av_cfg, sleep, wake,
            syn_irq, dup, ooo, invalid, unsupported, hardware_cfg,
        ) = events
        self.assertTrue(route1["accepted"])
        self.assertEqual(route1["kind"], "route_changed")
        self.assertEqual(route1["source"], "coreaudio")
        self.assertEqual(route1["origin"], "synthetic_offline_native_notification")
        self.assertTrue(route1["routeId"].startswith("route-"))
        self.assertEqual(same_name["kind"], "same_name_reconnect")
        self.assertNotEqual(same_name["routeId"], route1["routeId"])
        self.assertEqual(fmt_ok["kind"], "format_changed")
        self.assertTrue(fmt_ok["supported"])
        self.assertEqual(fmt_ok["format"]["outputSampleRate"], 24000)
        self.assertEqual(fmt_bad["kind"], "format_unsupported")
        self.assertFalse(fmt_bad["supported"])
        self.assertEqual(fmt_bad["format"]["outputSampleRate"], 48000)
        self.assertEqual(av_cfg["kind"], "configuration_changed")
        self.assertEqual(av_cfg["source"], "av_audio_engine")
        self.assertEqual(sleep["kind"], "system_interrupt")
        self.assertEqual(sleep["reason"], "macos_will_sleep")
        self.assertEqual(sleep["source"], "appkit")
        self.assertEqual(wake["kind"], "system_resume")
        self.assertEqual(wake["reason"], "macos_did_wake")
        self.assertEqual(syn_irq["kind"], "system_interrupt")
        self.assertEqual(syn_irq["source"], "synthetic_lifecycle")
        self.assertEqual(syn_irq["origin"], "synthetic_lifecycle")
        self.assertFalse(dup["accepted"])
        self.assertEqual(dup["rejectCode"], "duplicate_event")
        self.assertFalse(ooo["accepted"])
        self.assertEqual(ooo["rejectCode"], "out_of_order_event")
        self.assertFalse(invalid["accepted"])
        self.assertEqual(invalid["rejectCode"], "invalid_raw_event")
        self.assertFalse(unsupported["accepted"])
        self.assertEqual(unsupported["rejectCode"], "unsupported_raw_event")
        # Hardware configuration change without explicit V13 logical format
        # fixture is conservative configuration_changed; observedMs above the
        # old 1e9 ms bound is accepted (uptime > 11.6 days).
        self.assertTrue(hardware_cfg["accepted"])
        self.assertEqual(hardware_cfg["kind"], "configuration_changed")
        self.assertEqual(
            hardware_cfg["reason"], "native_hardware_configuration_changed"
        )
        self.assertIsNone(hardware_cfg["format"])
        self.assertIsNone(hardware_cfg["supported"])
        self.assertEqual(hardware_cfg["rawObservedMs"], 2_000_000_000)

    def test_swift_helper_async_handshake_first_invalid_command_and_idle(self) -> None:
        import select

        proc = subprocess.Popen(
            [
                str(DEFAULT_DEVICE_EVENT_HELPER_PATH),
                "--offline-synthetic-events",
                "--subscription-id",
                "v14-async-sub",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"},
        )
        assert proc.stdin is not None and proc.stdout is not None

        def read_line(timeout: float = 2.0) -> str:
            ready, _, _ = select.select([proc.stdout], [], [], timeout)
            self.assertTrue(ready, "helper did not emit a line before timeout")
            assert proc.stdout is not None
            line = proc.stdout.readline()
            self.assertTrue(line.endswith("\n"))
            return line.strip()

        try:
            handshake = json.loads(read_line())
            self.assertEqual(
                handshake["schema"], DEVICE_EVENT_HELPER_HANDSHAKE_SCHEMA
            )
            self.assertTrue(handshake["ok"])
            # Invalid protocol command yields a bounded rejected normalized
            # line asynchronously and does not crash the helper.
            proc.stdin.write("not-json-command\n")
            proc.stdin.flush()
            rejected = json.loads(read_line())
            self.assertFalse(rejected["accepted"])
            self.assertEqual(rejected["rejectCode"], "invalid_raw_event")
            self.assertNotIn("edgeEpoch", rejected)
            # Valid synthetic notification is processed asynchronously through
            # the same shared stream, with no request/edge metadata.
            raw = _raw_event(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                sequence=1,
                observedMs=123,
                deviceUID="async-route",
                deviceName="Async Route",
                alive=True,
                streamActive=True,
            )
            proc.stdin.write(
                json.dumps({"op": "inject_synthetic", "raw": raw}) + "\n"
            )
            proc.stdin.flush()
            event = json.loads(read_line())
            self.assertTrue(event["accepted"])
            self.assertEqual(event["kind"], "route_changed")
            self.assertEqual(event["origin"], "synthetic_offline_native_notification")
            self.assertNotIn("edgeEpoch", event)
            self.assertNotIn("edgeSeq", event)
            self.assertIsNone(proc.poll())
            proc.stdin.write(json.dumps({"op": "shutdown"}) + "\n")
            proc.stdin.flush()
            proc.wait(timeout=3)
            self.assertEqual(proc.returncode, 0)
            self.assertEqual(proc.stderr.read() if proc.stderr else "", "")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None and not stream.closed:
                    stream.close()

    def test_swift_source_live_receiver_and_hardware_bounds_contracts(self) -> None:
        source = (HERE / "native_device_event_bridge.swift").read_text(
            encoding="utf-8"
        )
        # Real compiled receivers and correct observer/token ownership.
        self.assertIn("AudioObjectAddPropertyListenerBlock", source)
        self.assertIn("AVAudioEngineConfigurationChange", source)
        self.assertIn("NSWorkspace.willSleepNotification", source)
        self.assertIn("NSWorkspace.didWakeNotification", source)
        self.assertIn("NSWorkspace.shared.notificationCenter", source)
        self.assertIn("workspaceCenter.removeObserver(token)", source)
        self.assertIn("NotificationCenter.default.removeObserver(token)", source)
        self.assertIn("object: audioEngine", source)
        self.assertNotIn("NotificationCenter.default.removeObserver(self", source)
        self.assertNotIn(
            "NSWorkspace.shared.notificationCenter.removeObserver(self", source
        )
        # Main RunLoop not blocked by readLine; stdin on background thread.
        self.assertIn("RunLoop.main.run", source)
        self.assertIn("StdinControlReader", source)
        self.assertIn("Thread {", source)
        # Correct bounded counter domain and edge-less async stream.
        self.assertIn("maxSafeJSONInt = 9_007_199_254_740_991", source)
        self.assertNotIn("maxIntValue = 1_000_000_000", source)
        self.assertNotIn("edgeEpoch", source)
        self.assertNotIn("edgeSeq", source)
        self.assertIn("controlled_async_notification_stream", source)
        self.assertIn("listenersRegistered: installed", source)
        self.assertIn("native_listener_install_failed", source)
        self.assertIn("native_hardware_configuration_changed", source)
        self.assertIn("requestDeviceListenerRefresh(", source)
        self.assertIn("runCoalescedDeviceListenerRefresh(", source)
        self.assertIn("refreshWorkerScheduledToken", source)
        self.assertIn("native_device_listener_refresh_failed", source)
        self.assertEqual(source.count("controlQueue.async"), 1)
        self.assertNotIn("self?.refreshDeviceListenersLocked(", source)
        self.assertIn("isGenerationValid(", source)
        self.assertIn("staleCallbacksDropped", source)
        refresh_start = source.index("func requestDeviceListenerRefresh(")
        refresh_end = source.index(
            "func refreshDeviceListenersLocked(", refresh_start
        )
        refresh_code = source[refresh_start:refresh_end]
        self.assertEqual(refresh_code.count("controlQueue.async"), 1)
        self.assertIn("refreshWorkerScheduledToken", refresh_code)
        self.assertIn("activeToken == expectedActiveToken", refresh_code)
        self.assertIn(
            'stream.enqueueReliabilityLoss(\n                        "native_device_listener_refresh_failed"\n                    )',
            refresh_code,
        )
        self.assertIn(
            "refreshWorkerScheduledToken = nil",
            source[source.index("func uninstallLocked()"):],
        )
        start = source.index("func buildRaw(")
        end = source.index("func enqueueLive(", start)
        build_raw = source[start:end]
        for key in (
            'raw["inputSampleRate"]',
            'raw["outputSampleRate"]',
            'raw["inputChannels"]',
            'raw["outputChannels"]',
            'raw["sampleWidth"]',
        ):
            self.assertNotIn(key, build_raw)
        self.assertIn("configuration_changed", source)

    def test_active_playback_route_switch_receipt_lip_and_no_auto_replay(self) -> None:
        _pool, device, token = self._device()
        handle = _start_turn(device, token, "v14-turn-active")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        self.assertIs(device.active_playback_handle, handle)
        self.assertTrue(device.voice_enabled)
        bridge, seq = self._start_bridge(device)
        device_id = device.device_id
        results = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-route-a",
                "deviceName": "V14 Route A",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(len(results), 1)
        result = results[0]
        self.assertEqual(result["schema"], DEVICE_EVENT_BRIDGE_RESULT_SCHEMA)
        self.assertEqual(result["kind"], "route_changed")
        self.assertEqual(result["outcome"], "applied")
        self.assertEqual(result["operation"], "switch_route")
        self.assertEqual(result["state_after"], "running")
        transition = result["transition"]
        self.assertTrue(transition["cleanup_ok"])
        receipt = transition["terminal_receipt"]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertEqual(receipt["reason"], "route_switch")
        self.assertGreater(receipt["consumed_frames"], 0)
        self.assertEqual(device.state, "running")
        self.assertEqual(device.route_id, result["route_id"])
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.current_mouth, 0.0)
        self.assertEqual(device.buffered_samples, 0)
        self.assertEqual(device.pending_odd_bytes, 0)
        self.assertTrue(device.voice_enabled)
        self.assertEqual(device.device_id, device_id)
        diag = device.diagnostics()
        self.assertEqual(diag["counters"]["turns_started"], 1)
        self.assertEqual(diag["counters"]["turns_interrupted"], 1)
        self.assertEqual(diag["counters"]["turns_completed"], 0)
        self.assertGreater(diag["counters"]["lip_reset_events"], 0)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        # Current session remains usable only with explicit new content; the
        # bridge never auto-replays old text/audio.
        new_token = device.token
        assert new_token is not None
        new_handle = _start_turn(device, new_token, "v14-a")
        self.assertIs(new_handle.token, new_token)
        self.assertEqual(device.diagnostics()["counters"]["turns_started"], 2)

        # Second route event works using the rotated original token.
        results2 = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-route-b",
                "deviceName": "V14 Route B",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(results2[0]["outcome"], "applied")
        self.assertEqual(device.route_id, results2[0]["route_id"])
        self.assertEqual(device.diagnostics()["counters"]["turns_started"], 2)
        bridge_diag = bridge.diagnostics()
        self.assertFalse(bridge_diag["helper"]["token_channel"])
        self.assertFalse(
            bridge_diag["helper"]["cross_process_token_reconstruction"]
        )
        rendered = json.dumps(
            {"results": results + results2, "diag": bridge_diag},
            sort_keys=True,
        )
        self.assertNotIn("DeviceToken", rendered)
        self.assertNotIn("owner_id", rendered)
        self.assertNotIn(str(HERE), rendered)

    def test_same_name_reconnect_config_change_and_duplicate_rejection(self) -> None:
        _pool, device, token = self._device()
        bridge, seq = self._start_bridge(device)
        r1 = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-route-a",
                "deviceName": "V14 Shared Name",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(r1[0]["kind"], "route_changed")
        gen1 = device.generation
        r2 = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-route-a2",
                "deviceName": "V14 Shared Name",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(r2[0]["kind"], "same_name_reconnect")
        self.assertEqual(r2[0]["outcome"], "applied")
        self.assertEqual(r2[0]["operation"], "reconnect")
        self.assertGreater(device.generation, gen1)
        self.assertEqual(device.route_id, r2[0]["route_id"])
        self.assertEqual(device.state, "running")
        token2 = device.token
        assert token2 is not None

        before_generation = device.generation
        before_token = device.token
        duplicate = seq.explicit(
            sequence=seq.sequence,
            observed_ms=seq.observed,
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="v14-should-not-apply",
            deviceName="Should Not Apply",
            alive=True,
            streamActive=True,
        )
        bridge.inject_raw_event(duplicate)
        self.assertEqual(bridge.pump(wait_ms=1000), [])
        self.assertEqual(
            bridge.diagnostics()["counters"]["native_rejected_duplicate"], 1
        )
        self.assertIs(device.token, before_token)
        self.assertEqual(device.generation, before_generation)

        out_of_order = seq.explicit(
            sequence=seq.sequence + 1,
            observed_ms=1,
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="v14-should-not-apply-2",
            deviceName="Should Not Apply 2",
            alive=True,
            streamActive=True,
        )
        bridge.inject_raw_event(out_of_order)
        self.assertEqual(bridge.pump(wait_ms=1000), [])
        self.assertEqual(
            bridge.diagnostics()["counters"]["native_rejected_out_of_order"], 1
        )
        self.assertIs(device.token, before_token)
        self.assertEqual(device.generation, before_generation)

        # Rejected raw events did not consume Swift's accepted sequence; next
        # valid sequence continues from the last accepted one.
        r3 = self._send(
            bridge,
            seq,
            **{
                "source": "av_audio_engine",
                "kind": "configuration_changed",
            },
        )
        self.assertEqual(r3[0]["kind"], "configuration_changed")
        self.assertEqual(r3[0]["outcome"], "applied")
        self.assertEqual(r3[0]["operation"], "reconnect")
        self.assertIsNot(device.token, token2)
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)

    def test_stream_disconnected_error_explicit_recovery_no_revive(self) -> None:
        _pool, device, token = self._device()
        handle = _start_turn(device, token, "v14-stream-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, seq = self._start_bridge(device)
        results = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_stream_configuration",
                "target": "output",
                "deviceUID": "v14-stream-route",
                "deviceName": "V14 Stream Route",
                "alive": True,
                "streamActive": False,
            },
        )
        self.assertEqual(results[0]["kind"], "stream_disconnected")
        self.assertEqual(results[0]["outcome"], "applied")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "stream_disconnected")
        receipt = results[0]["transition"]["terminal_receipt"]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertGreater(receipt["consumed_frames"], 0)
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        error_token = device.token
        error_generation = device.generation
        last_seq = device.diagnostics()["clock"]["last_event_seq"]
        assert error_token is not None
        route_result = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-new-route",
                "deviceName": "V14 New Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(route_result[0]["outcome"], "suppressed")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "stream_disconnected")
        self.assertIs(device.token, error_token)
        self.assertEqual(device.generation, error_generation)
        format_result = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_sample_rate",
                "target": "output",
                "deviceUID": "v14-new-route",
                "deviceName": "V14 New Route",
                "alive": True,
                "streamActive": True,
                "inputSampleRate": 16000,
                "outputSampleRate": 24000,
                "inputChannels": 1,
                "outputChannels": 1,
                "sampleWidth": 2,
            },
        )
        self.assertEqual(format_result[0]["outcome"], "rejected_state")
        self.assertEqual(format_result[0]["error_code"], "device_not_running")
        self.assertIs(device.token, error_token)
        self.assertEqual(device.generation, error_generation)
        self.assertEqual(
            device.diagnostics()["clock"]["last_event_seq"], last_seq
        )
        interrupt_result = self._send(
            bridge, seq, source="appkit", kind="will_sleep"
        )
        self.assertEqual(interrupt_result[0]["outcome"], "suppressed")
        self.assertEqual(device.state, "error")
        self.assertIs(device.token, error_token)

        recovered = bridge.recover()
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.buffered_samples, 0)
        self.assertEqual(device.diagnostics()["counters"]["turns_started"], 1)
        self.assertEqual(device.diagnostics()["counters"]["turns_interrupted"], 1)
        self.assertGreater(bridge.diagnostics()["counters"]["recovery_calls"], 0)

    def test_format_change_supported_unsupported_and_state_gates(self) -> None:
        _pool, device, token = self._device()
        bridge, seq = self._start_bridge(device)
        ok_format = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_sample_rate",
                "target": "output",
                "deviceUID": "v14-format-route",
                "deviceName": "V14 Format Route",
                "alive": True,
                "streamActive": True,
                "inputSampleRate": 16000,
                "outputSampleRate": 24000,
                "inputChannels": 1,
                "outputChannels": 1,
                "sampleWidth": 2,
            },
        )
        self.assertEqual(ok_format[0]["kind"], "format_changed")
        self.assertEqual(ok_format[0]["outcome"], "applied")
        self.assertEqual(ok_format[0]["operation"], "format_change")
        self.assertTrue(ok_format[0]["transition"]["cleanup_ok"])
        self.assertEqual(device.state, "running")

        token = device.token
        assert token is not None
        handle = _start_turn(device, token, "v14-format-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bad = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_sample_rate",
                "target": "output",
                "deviceUID": "v14-format-route",
                "deviceName": "V14 Format Route",
                "alive": True,
                "streamActive": True,
                "inputSampleRate": 48000,
                "outputSampleRate": 48000,
                "inputChannels": 2,
                "outputChannels": 2,
                "sampleWidth": 2,
            },
        )
        self.assertEqual(bad[0]["kind"], "format_unsupported")
        self.assertEqual(bad[0]["outcome"], "format_rejected")
        self.assertEqual(bad[0]["error_code"], "format_unsupported")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "format_unsupported")
        receipt = bad[0]["transition"]["terminal_receipt"]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertGreater(receipt["consumed_frames"], 0)
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        error_token = device.token
        before_seq = device.diagnostics()["clock"]["last_event_seq"]
        assert error_token is not None
        revived = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_sample_rate",
                "target": "output",
                "deviceUID": "v14-format-route",
                "deviceName": "V14 Format Route",
                "alive": True,
                "streamActive": True,
                "inputSampleRate": 16000,
                "outputSampleRate": 24000,
                "inputChannels": 1,
                "outputChannels": 1,
                "sampleWidth": 2,
            },
        )
        self.assertEqual(revived[0]["outcome"], "rejected_state")
        self.assertEqual(revived[0]["error_code"], "device_not_running")
        self.assertIs(device.token, error_token)
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "format_unsupported")
        self.assertEqual(
            device.diagnostics()["clock"]["last_event_seq"], before_seq
        )

        self.assertEqual(bridge.recover()["state"], "running")
        new_token = device.token
        assert new_token is not None
        stopped = device.stop(new_token)
        stopped_token = stopped["token"]
        stopped_generation = device.generation
        # Ordinary native notifications must not revive an explicitly stopped
        # device; format_change is rejected by V13 and no token changes.
        route_stopped = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-stopped-route",
                "deviceName": "V14 Stopped Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(route_stopped[0]["outcome"], "suppressed")
        config_stopped = self._send(
            bridge, seq, source="av_audio_engine", kind="configuration_changed"
        )
        self.assertEqual(config_stopped[0]["outcome"], "suppressed")
        format_stopped = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_sample_rate",
                "target": "output",
                "deviceUID": "v14-stopped-route",
                "deviceName": "V14 Stopped Route",
                "alive": True,
                "streamActive": True,
                "inputSampleRate": 16000,
                "outputSampleRate": 24000,
                "inputChannels": 1,
                "outputChannels": 1,
                "sampleWidth": 2,
            },
        )
        self.assertEqual(format_stopped[0]["outcome"], "rejected_state")
        self.assertEqual(format_stopped[0]["error_code"], "device_not_running")
        interrupt_stopped = self._send(
            bridge, seq, source="appkit", kind="will_sleep"
        )
        self.assertEqual(interrupt_stopped[0]["outcome"], "suppressed")
        resume_stopped = self._send(
            bridge, seq, source="appkit", kind="did_wake"
        )
        self.assertEqual(resume_stopped[0]["outcome"], "suppressed")
        self.assertEqual(device.state, "stopped")
        self.assertIs(device.token, stopped_token)
        self.assertEqual(device.generation, stopped_generation)
        self.assertEqual(device.failure_code, None)
        self.assertFalse(device.diagnostics()["active_session"])
        self.assertEqual(bridge.recover()["state"], "running")

    def test_interrupt_hold_route_loss_resume_and_explicit_recovery(self) -> None:
        _pool, device, token = self._device()
        handle = _start_turn(device, token, "v14-irq-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, seq = self._start_bridge(device)
        irq = self._send(bridge, seq, source="appkit", kind="will_sleep")
        self.assertEqual(irq[0]["kind"], "system_interrupt")
        self.assertEqual(irq[0]["source"], "appkit")
        self.assertEqual(irq[0]["outcome"], "applied")
        self.assertEqual(device.state, "interrupted")
        receipt = irq[0]["transition"]["terminal_receipt"]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertGreater(receipt["consumed_frames"], 0)
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        token_irq = device.token
        assert token_irq is not None

        route = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-irq-route",
                "deviceName": "V14 Irq Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(route[0]["kind"], "route_changed")
        self.assertEqual(route[0]["outcome"], "applied")
        self.assertEqual(route[0]["state_after"], "interrupted")
        self.assertTrue(
            route[0]["transition"]["route_updated_while_interrupted"]
        )
        self.assertEqual(device.state, "interrupted")
        self.assertIsNot(device.token, token_irq)
        self.assertEqual(device.route_id, route[0]["route_id"])
        token_route = device.token
        assert token_route is not None
        before_seq = device.diagnostics()["clock"]["last_event_seq"]

        format_held = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_sample_rate",
                "target": "output",
                "deviceUID": "v14-irq-route",
                "deviceName": "V14 Irq Route",
                "alive": True,
                "streamActive": True,
                "inputSampleRate": 16000,
                "outputSampleRate": 24000,
                "inputChannels": 1,
                "outputChannels": 1,
                "sampleWidth": 2,
            },
        )
        self.assertEqual(format_held[0]["outcome"], "rejected_state")
        self.assertEqual(format_held[0]["error_code"], "device_interrupted")
        self.assertEqual(device.state, "interrupted")
        self.assertIs(device.token, token_route)
        self.assertEqual(
            device.diagnostics()["clock"]["last_event_seq"], before_seq
        )

        loss = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_stream_configuration",
                "target": "output",
                "deviceUID": "v14-irq-route",
                "deviceName": "V14 Irq Route",
                "alive": True,
                "streamActive": False,
            },
        )
        self.assertEqual(loss[0]["kind"], "stream_disconnected")
        self.assertEqual(loss[0]["outcome"], "held")
        self.assertEqual(loss[0]["state_after"], "interrupted")
        self.assertEqual(
            device.diagnostics()["interrupt_loss_code"],
            "stream_disconnected",
        )
        self.assertIs(device.token, token_route)

        wake = self._send(bridge, seq, source="appkit", kind="did_wake")
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["source"], "appkit")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "stream_disconnected")
        self.assertTrue(wake[0]["transition"]["requires_recovery"])
        self.assertIsNone(device.active_playback_handle)
        self.assertFalse(device.diagnostics()["active_session"])
        error_token = device.token
        assert error_token is not None
        route_error = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-error-route",
                "deviceName": "V14 Error Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(route_error[0]["outcome"], "suppressed")
        self.assertEqual(device.state, "error")
        self.assertIs(device.token, error_token)

        self.assertEqual(bridge.recover()["state"], "running")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.buffered_samples, 0)
        self.assertEqual(device.diagnostics()["counters"]["turns_started"], 1)
        self.assertEqual(device.diagnostics()["counters"]["turns_interrupted"], 1)

        # Normal synthetic_lifecycle interrupt/resume without loss creates a
        # fresh empty running session; origin stays explicitly distinct.
        irq2 = self._send(
            bridge, seq, source="synthetic_lifecycle", kind="system_interrupt"
        )
        self.assertEqual(irq2[0]["origin"], "synthetic_lifecycle")
        self.assertEqual(device.state, "interrupted")
        resume2 = self._send(
            bridge, seq, source="synthetic_lifecycle", kind="system_resume"
        )
        self.assertEqual(resume2[0]["origin"], "synthetic_lifecycle")
        self.assertEqual(resume2[0]["outcome"], "applied")
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.buffered_samples, 0)
        self.assertEqual(device.diagnostics()["counters"]["turns_started"], 1)

        # same_name_reconnect during hold is recorded as a held loss, not a
        # reconnect bypass; wake requires explicit recovery.
        self._send(
            bridge, seq, source="synthetic_lifecycle", kind="system_interrupt"
        )
        held_reconnect = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-same-name-irq",
                "deviceName": "V14 Same Name",
                "alive": True,
                "streamActive": True,
            },
        )
        if held_reconnect[0]["kind"] != "same_name_reconnect":
            # Route snapshot may start from an empty state; send a second
            # same-name identity so the second event is the reconnect itself.
            first = held_reconnect[0]
            self.assertEqual(first["kind"], "route_changed")
            self.assertEqual(first["state_after"], "interrupted")
            held_reconnect = self._send(
                bridge,
                seq,
                **{
                    "source": "coreaudio",
                    "kind": "property_changed",
                    "selector": "default_output",
                    "deviceUID": "v14-same-name-irq-2",
                    "deviceName": "V14 Same Name",
                    "alive": True,
                    "streamActive": True,
                },
            )
        self.assertEqual(held_reconnect[0]["kind"], "same_name_reconnect")
        self.assertEqual(held_reconnect[0]["outcome"], "held")
        self.assertEqual(
            device.diagnostics()["interrupt_loss_code"], "device_lost"
        )
        wake2 = self._send(bridge, seq, source="synthetic_lifecycle", kind="system_resume")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "device_lost")
        self.assertTrue(wake2[0]["transition"]["requires_recovery"])
        self.assertEqual(bridge.recover()["state"], "running")

    def test_active_playback_queue_overflow_fails_closed_single_receipt(self) -> None:
        _pool, device, token = self._device()
        handle = _start_turn(device, token, "v14-overflow-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, seq = self._start_bridge(
            device, max_queue_events=2, max_inflight_raw=8
        )
        for change in ("a", "b", "c"):
            bridge.inject_raw_event(
                seq.next(
                    source="coreaudio",
                    kind="property_changed",
                    selector="default_output",
                    deviceUID=f"v14-overflow-{change}",
                    deviceName=f"V14 Overflow {change}",
                    alive=True,
                    streamActive=True,
                )
            )
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.pump(wait_ms=1000)
        self.assertEqual(ctx.exception.code, "event_reliability_lost")
        diag = bridge.diagnostics()
        self.assertEqual(diag["failure_code"], "event_reliability_lost")
        self.assertTrue(diag["safety_held"])
        self.assertTrue(diag["reliability_lost"])
        self.assertEqual(diag["counters"]["reliability_losses"], 1)
        self.assertEqual(diag["counters"]["safety_interrupts"], 1)
        self.assertEqual(diag["counters"]["queue_overflow_drops"], 1)
        self.assertEqual(diag["queue"]["current"], 0)
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["cleanup_ok"])
        self.assertEqual(diag["helper"]["helper_exit_code"], 0)
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.route_id, "default")
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        safety_result = diag["history"]["results"][-1]
        self.assertEqual(safety_result["kind"], "reliability_lost")
        self.assertEqual(safety_result["outcome"], "safety_interrupt")
        receipt = safety_result["transition"]["terminal_receipt"]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertGreater(receipt["consumed_frames"], 0)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        with self.assertRaises(DeviceEventBridgeError) as post_ctx:
            bridge.inject_raw_event(
                seq.next(
                    source="coreaudio",
                    kind="property_changed",
                    selector="default_output",
                    deviceUID="v14-after-overflow",
                    deviceName="V14 After Overflow",
                    alive=True,
                    streamActive=True,
                )
            )
        self.assertEqual(post_ctx.exception.code, "event_reliability_lost")

        old_sub = bridge.subscription_id
        recovered = bridge.recover()
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.buffered_samples, 0)
        self.assertEqual(device.route_id, "default")
        self.assertEqual(device.diagnostics()["counters"]["turns_started"], 1)
        self.assertEqual(device.diagnostics()["counters"]["turns_interrupted"], 1)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        diag = bridge.diagnostics()
        self.assertTrue(diag["enabled"])
        self.assertFalse(diag["safety_held"])
        self.assertIsNone(diag["failure_code"])
        self.assertNotEqual(bridge.subscription_id, old_sub)
        self.assertGreaterEqual(diag["counters"]["native_state_resets"], 1)
        self.assertGreaterEqual(diag["counters"]["recovery_resets"], 1)
        self.assertTrue(diag["helper"]["ready"])
        # Fresh subscription has fresh Swift snapshots; queued old events are
        # gone and only explicitly new events apply to the empty new session.
        applied = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-post-overflow",
                "deviceName": "V14 Post Overflow",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(applied[0]["kind"], "route_changed")
        self.assertEqual(applied[0]["outcome"], "applied")
        self.assertEqual(device.route_id, applied[0]["route_id"])
        self.assertTrue(bridge.close()["cleanup_ok"])

    def test_swift_reliability_event_fails_closed_and_preinject_backpressure(self) -> None:
        _pool, device, token = self._device()
        handle = _start_turn(device, token, "v14-b")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, seq = self._start_bridge(device, max_inflight_raw=2)
        bridge.inject_raw_event(
            seq.next(
                source="synthetic_lifecycle",
                kind="reliability_lost",
                reason="synthetic_stream_overflow_fixture",
            )
        )
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.pump(wait_ms=1000)
        self.assertEqual(ctx.exception.code, "event_reliability_lost")
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        safety = bridge.diagnostics()["history"]["results"][-1]
        self.assertEqual(safety["outcome"], "safety_interrupt")
        receipt = safety["transition"]["terminal_receipt"]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertGreater(receipt["consumed_frames"], 0)
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        self.assertEqual(bridge.recover()["state"], "running")
        self.assertEqual(device.state, "running")

        # Pre-inject explicit backpressure is retryable and does not lose an
        # event or fail close the current session.
        for change in ("x", "y"):
            bridge.inject_raw_event(
                seq.next(
                    source="coreaudio",
                    kind="property_changed",
                    selector="default_output",
                    deviceUID=f"v14-backpressure-{change}",
                    deviceName=f"V14 Backpressure {change}",
                    alive=True,
                    streamActive=True,
                )
            )
        with self.assertRaises(DeviceEventBridgeError) as bp_ctx:
            bridge.inject_raw_event(
                seq.next(
                    source="coreaudio",
                    kind="property_changed",
                    selector="default_output",
                    deviceUID="v14-backpressure-z",
                    deviceName="V14 Backpressure Z",
                    alive=True,
                    streamActive=True,
                )
            )
        self.assertEqual(bp_ctx.exception.code, "raw_inflight_overflow")
        diag = bridge.diagnostics()
        self.assertEqual(diag["counters"]["raw_inflight_overflow"], 1)
        self.assertFalse(diag["safety_held"])
        self.assertFalse(diag["reliability_lost"])
        self.assertTrue(diag["enabled"])
        self.assertEqual(device.state, "running")
        applied = bridge.pump(wait_ms=1000)
        self.assertEqual(len(applied), 2)
        self.assertEqual(device.state, "running")
        self.assertEqual(device.route_id, applied[-1]["route_id"])
        next_results = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-backpressure-after",
                "deviceName": "V14 Backpressure After",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(next_results[0]["outcome"], "applied")

    def test_old_subscription_resubscribe_and_external_generation_stale(self) -> None:
        _pool, device, token = self._device()
        bridge, seq = self._start_bridge(device)
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-old-sub-route",
                deviceName="V14 Old Sub Route",
                alive=True,
                streamActive=True,
            )
        )
        self.assertEqual(bridge.poll_native(wait_ms=1000), 1)
        self.assertEqual(bridge.diagnostics()["queue"]["current"], 1)
        before_token = device.token
        before_generation = device.generation
        old_sub = bridge.subscription_id
        new_hs = bridge.resubscribe()
        self.assertTrue(new_hs["resubscribed"])
        self.assertNotEqual(bridge.subscription_id, old_sub)
        self.assertEqual(bridge.subscription_generation, 2)
        resub_diag = bridge.diagnostics()
        self.assertEqual(
            resub_diag["counters"]["stale_subscription_dropped"], 1
        )
        self.assertGreaterEqual(
            resub_diag["counters"]["native_state_resets"], 1
        )
        self.assertIs(device.token, before_token)
        self.assertEqual(device.generation, before_generation)
        self.assertEqual(bridge.dispatch_pending(), [])
        self.assertTrue(resub_diag["helper"]["ready"])
        self.assertFalse(resub_diag["helper"]["helper_exited"])

        new_sub_results = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-new-sub-route",
                "deviceName": "V14 New Sub Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(new_sub_results[0]["outcome"], "applied")
        self.assertEqual(device.route_id, new_sub_results[0]["route_id"])

        # External host generation transition drops queued old-epoch events,
        # discards the old helper pipe, and starts a fresh Swift normalizer.
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-stale-epoch-route",
                deviceName="V14 Stale Epoch Route",
                alive=True,
                streamActive=True,
            )
        )
        self.assertEqual(bridge.poll_native(wait_ms=1000), 1)
        host_transition = device.switch_route(
            "v14-host-route", device.token
        )
        host_token = host_transition["token"]
        host_generation = device.generation
        old_sub2 = bridge.subscription_id
        self.assertEqual(bridge.dispatch_pending(), [])
        diag = bridge.diagnostics()
        self.assertGreaterEqual(
            diag["counters"]["stale_generation_dropped"], 1
        )
        self.assertGreaterEqual(
            diag["counters"]["external_generation_resets"], 1
        )
        self.assertNotEqual(bridge.subscription_id, old_sub2)
        self.assertIs(device.token, host_token)
        self.assertEqual(device.generation, host_generation)
        self.assertEqual(device.route_id, "v14-host-route")

        # Same UID as before external transition: a fresh Swift snapshot must
        # emit route_changed (not ignored route_unchanged).
        recovered_epoch = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-new-sub-route",
                "deviceName": "V14 New Sub Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(recovered_epoch[0]["kind"], "route_changed")
        self.assertEqual(recovered_epoch[0]["outcome"], "applied")
        self.assertEqual(device.route_id, recovered_epoch[0]["route_id"])
        self.assertIsNot(device.token, host_token)
        self.assertEqual(device.state, "running")

    def test_external_generation_isolates_pipe_late_event_and_snapshot(self) -> None:
        import select

        _pool, device, token = self._device()
        bridge, seq = self._start_bridge(device)
        applied = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-pipe-a",
                "deviceName": "V14 Pipe A",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(applied[0]["outcome"], "applied")
        # Inject a raw event and wait until Swift has asynchronously written its
        # normalized line into the old helper pipe (without consuming it).
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-pipe-late",
                deviceName="V14 Pipe Late",
                alive=True,
                streamActive=True,
            )
        )
        helper = bridge._helper
        self.assertIsNotNone(helper)
        assert helper is not None and helper.stdout is not None
        ready, _, _ = select.select(
            [helper.stdout.fileno()], [], [], 1.0
        )
        self.assertTrue(ready, "helper did not enqueue async pipe event")
        host = device.switch_route("v14-pipe-host", device.token)
        host_token = host["token"]
        old_sub = bridge.subscription_id
        self.assertEqual(bridge.pump(wait_ms=100), [])
        self.assertIs(device.token, host_token)
        self.assertEqual(device.route_id, "v14-pipe-host")
        diag = bridge.diagnostics()
        self.assertGreaterEqual(diag["counters"]["stale_generation_dropped"], 1)
        self.assertGreaterEqual(
            diag["counters"]["external_generation_resets"], 1
        )
        self.assertNotEqual(bridge.subscription_id, old_sub)
        # Old pipe line must not pollute the new generation; fresh Swift
        # normalizer emits route_changed for the same device identity.
        after = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-pipe-a",
                "deviceName": "V14 Pipe A",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(after[0]["kind"], "route_changed")
        self.assertEqual(after[0]["outcome"], "applied")
        self.assertEqual(device.route_id, after[0]["route_id"])
        self.assertIsNot(device.token, host_token)

    def test_explicit_recover_and_resubscribe_isolate_queued_pipe_snapshots(self) -> None:
        import select

        _pool, device, token = self._device()
        bridge, seq = self._start_bridge(device)
        r1 = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-recover-route",
                "deviceName": "V14 Recover Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(r1[0]["outcome"], "applied")
        route_before = r1[0]["route_id"]
        error = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "device_stream_configuration",
                "target": "output",
                "deviceUID": "v14-recover-route",
                "deviceName": "V14 Recover Route",
                "alive": True,
                "streamActive": False,
            },
        )
        self.assertEqual(error[0]["outcome"], "applied")
        self.assertEqual(device.state, "error")
        error_token = device.token
        # Queue one old event and leave one in the old pipe before recovery.
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-queued-stale",
                deviceName="V14 Queued Stale",
                alive=True,
                streamActive=True,
            )
        )
        self.assertEqual(bridge.poll_native(wait_ms=1000), 1)
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-pipe-stale",
                deviceName="V14 Pipe Stale",
                alive=True,
                streamActive=True,
            )
        )
        helper = bridge._helper
        self.assertIsNotNone(helper)
        assert helper is not None and helper.stdout is not None
        ready, _, _ = select.select([helper.stdout.fileno()], [], [], 1.0)
        self.assertTrue(ready, "helper did not enqueue async pipe event")
        old_sub = bridge.subscription_id
        recovered = bridge.recover()
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(device.state, "running")
        self.assertEqual(device.route_id, route_before)
        recovered_token = device.token
        assert recovered_token is not None
        self.assertIsNot(recovered_token, error_token)
        self.assertEqual(bridge.dispatch_pending(), [])
        self.assertEqual(device.route_id, route_before)
        self.assertIs(device.token, recovered_token)
        diag = bridge.diagnostics()
        self.assertEqual(diag["queue"]["current"], 0)
        self.assertEqual(diag["queue"]["raw_inflight_current"], 0)
        self.assertEqual(diag["counters"]["recovery_calls"], 1)
        self.assertGreaterEqual(diag["counters"]["recovery_resets"], 1)
        self.assertGreaterEqual(diag["counters"]["native_state_resets"], 1)
        self.assertNotEqual(bridge.subscription_id, old_sub)
        # Fresh Swift normalizer has no old snapshot: same UID/name emits
        # route_changed and applies to the recovered generation.
        after_recover = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-recover-route",
                "deviceName": "V14 Recover Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(after_recover[0]["kind"], "route_changed")
        self.assertEqual(after_recover[0]["outcome"], "applied")
        self.assertEqual(device.route_id, route_before)
        self.assertIsNot(device.token, recovered_token)

        # Public resubscribe also drops queued and pipe-late events and resets
        # Swift snapshots while preserving the current running V13 generation.
        resub_pool = _TransportPool()
        resub_device = resub_pool.device(device_id="v14-resub-isolation")
        resub_token = resub_device.start()["token"]
        self.addCleanup(
            lambda: resub_device.close()
            if not resub_device.closed
            else None
        )
        resub_bridge, resub_seq = self._start_bridge(resub_device)
        initial = self._send(
            resub_bridge,
            resub_seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-resub-route",
                "deviceName": "V14 Resub Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(initial[0]["outcome"], "applied")
        resub_token_after = resub_device.token
        assert resub_token_after is not None
        resub_bridge.inject_raw_event(
            resub_seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-resub-queued",
                deviceName="V14 Resub Queued",
                alive=True,
                streamActive=True,
            )
        )
        self.assertEqual(resub_bridge.poll_native(wait_ms=1000), 1)
        resub_bridge.inject_raw_event(
            resub_seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-resub-pipe",
                deviceName="V14 Resub Pipe",
                alive=True,
                streamActive=True,
            )
        )
        resub_helper = resub_bridge._helper
        self.assertIsNotNone(resub_helper)
        assert resub_helper is not None and resub_helper.stdout is not None
        ready, _, _ = select.select(
            [resub_helper.stdout.fileno()], [], [], 1.0
        )
        self.assertTrue(ready, "helper did not enqueue async pipe event")
        old_resub_sub = resub_bridge.subscription_id
        resub_hs = resub_bridge.resubscribe()
        self.assertTrue(resub_hs["resubscribed"])
        self.assertNotEqual(resub_bridge.subscription_id, old_resub_sub)
        self.assertEqual(resub_bridge.dispatch_pending(), [])
        self.assertIs(resub_device.token, resub_token_after)
        self.assertEqual(
            resub_device.route_id, initial[0]["route_id"]
        )
        resub_after = self._send(
            resub_bridge,
            resub_seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-resub-route",
                "deviceName": "V14 Resub Route",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(resub_after[0]["kind"], "route_changed")
        self.assertEqual(resub_after[0]["outcome"], "applied")
        self.assertIsNot(resub_token, resub_device.token)

    def test_batch_interrupt_resume_preserves_ordered_semantics(self) -> None:
        _pool, device, _token = self._device()
        bridge, seq = self._start_bridge(device)
        bridge.inject_raw_event(
            seq.next(source="appkit", kind="will_sleep")
        )
        bridge.inject_raw_event(
            seq.next(source="appkit", kind="did_wake")
        )
        results = bridge.pump(wait_ms=1000)
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]["kind"], "system_interrupt")
        self.assertEqual(results[0]["outcome"], "applied")
        self.assertEqual(results[0]["state_after"], "interrupted")
        self.assertEqual(results[1]["kind"], "system_resume")
        self.assertEqual(results[1]["outcome"], "applied")
        self.assertEqual(results[1]["state_after"], "running")
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)
        diag = bridge.diagnostics()
        self.assertFalse(diag["safety_held"])
        self.assertEqual(diag["counters"]["reliability_losses"], 0)
        self.assertEqual(diag["counters"]["native_state_resets"], 0)
        self.assertEqual(diag["counters"]["helper_restarts"], 0)

        # Same-batch route change + same-name reconnect also stays ordered
        # without resetting the subscription between bridge-induced generations.
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-batch-a",
                deviceName="V14 Batch Shared",
                alive=True,
                streamActive=True,
            )
        )
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-batch-a2",
                deviceName="V14 Batch Shared",
                alive=True,
                streamActive=True,
            )
        )
        batch_results = bridge.pump(wait_ms=1000)
        self.assertEqual(len(batch_results), 2)
        self.assertEqual(batch_results[0]["kind"], "route_changed")
        self.assertEqual(batch_results[0]["outcome"], "applied")
        self.assertEqual(batch_results[1]["kind"], "same_name_reconnect")
        self.assertEqual(batch_results[1]["outcome"], "applied")
        self.assertEqual(device.state, "running")
        diag = bridge.diagnostics()
        self.assertEqual(diag["counters"]["native_state_resets"], 0)
        self.assertEqual(diag["counters"]["helper_restarts"], 0)

    def test_revoke_and_close_auto_cleanup_queued_events(self) -> None:
        _pool, device, token = self._device()
        handle = _start_turn(device, token, "v14-revoke-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, seq = self._start_bridge(device)
        bridge.inject_raw_event(
            seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-revoked-route",
                deviceName="V14 Revoked Route",
                alive=True,
                streamActive=True,
            )
        )
        self.assertEqual(bridge.poll_native(wait_ms=1000), 1)
        revoked = device.revoke()
        self.assertEqual(revoked["state"], "revoked")
        self.assertEqual(device.current_mouth, 0.0)
        self.assertGreater(
            revoked["terminal_receipt"]["consumed_frames"], 0
        )
        self.assertIsNot(device.token, token)
        _assert_error(
            self,
            "revoked",
            lambda: device.end_text_input(handle=handle),
        )
        self.assertEqual(bridge.pump(wait_ms=0), [])
        diag = bridge.diagnostics()
        self.assertTrue(diag["closed"])
        self.assertFalse(diag["enabled"])
        self.assertEqual(diag["terminal_close_reason"], "device_revoked")
        self.assertEqual(diag["queue"]["current"], 0)
        self.assertGreaterEqual(diag["counters"]["terminal_dropped"], 1)
        self.assertEqual(diag["counters"]["applied_events"], 0)
        self.assertTrue(diag["helper"]["helper_exited"])
        self.assertEqual(diag["helper"]["helper_exit_code"], 0)
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["cleanup_ok"])
        self.assertEqual(device.state, "revoked")
        self.assertFalse(device.diagnostics()["active_session"])
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.inject_raw_event(_raw_event())
        self.assertEqual(ctx.exception.code, "bridge_closed")
        close_result = bridge.close()
        self.assertTrue(close_result["duplicate"])
        self.assertTrue(close_result["cleanup_ok"])

        close_pool = _TransportPool()
        close_device = close_pool.device(device_id="v14-close-device")
        close_token = close_device.start()["token"]
        self.addCleanup(
            lambda: close_device.close() if not close_device.closed else None
        )
        close_bridge, close_seq = self._start_bridge(close_device)
        close_bridge.inject_raw_event(
            close_seq.next(
                source="coreaudio",
                kind="property_changed",
                selector="default_output",
                deviceUID="v14-closed-route",
                deviceName="V14 Closed Route",
                alive=True,
                streamActive=True,
            )
        )
        self.assertEqual(close_bridge.poll_native(wait_ms=1000), 1)
        close_device.close()
        self.assertTrue(close_device.closed)
        self.assertFalse(close_device.voice_enabled)
        self.assertEqual(close_bridge.pump(wait_ms=0), [])
        diag2 = close_bridge.diagnostics()
        self.assertTrue(diag2["closed"])
        self.assertEqual(diag2["terminal_close_reason"], "device_closed")
        self.assertGreaterEqual(diag2["counters"]["terminal_dropped"], 1)
        self.assertEqual(diag2["counters"]["applied_events"], 0)
        self.assertTrue(diag2["helper"]["helper_exit_code"] == 0)
        self.assertTrue(diag2["helper"]["pipes_closed"])
        self.assertTrue(diag2["helper"]["cleanup_ok"])
        self.assertTrue(close_bridge.close()["duplicate"])

    def test_abnormal_helper_exit_fails_closed_and_explicit_recovery_resets(self) -> None:
        _pool, device, token = self._device()
        handle = _start_turn(device, token, "v14-helper-exit-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, seq = self._start_bridge(device)
        proc = bridge._helper
        self.assertIsNotNone(proc)
        assert proc is not None
        proc.kill()
        proc.wait(timeout=2)
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.pump(wait_ms=100)
        self.assertEqual(ctx.exception.code, "native_helper_exited")
        diag = bridge.diagnostics()
        self.assertEqual(diag["failure_code"], "native_helper_exited")
        self.assertTrue(diag["safety_held"])
        self.assertTrue(diag["reliability_lost"])
        self.assertTrue(diag["helper"]["helper_exited"])
        self.assertIsNotNone(diag["helper"]["helper_exit_code"])
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["cleanup_ok"])
        self.assertEqual(diag["helper"]["cleanup_errors"], 0)
        self.assertTrue(diag["helper"]["abnormal_exit_detected"])
        self.assertGreaterEqual(diag["counters"]["helper_failures"], 1)
        self.assertEqual(diag["counters"]["reliability_losses"], 1)
        self.assertEqual(diag["counters"]["safety_interrupts"], 1)
        # Active playback failed closed with one interrupt receipt and zero lip.
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        self.assertIsNot(device.token, token)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        safety = diag["history"]["results"][-1]
        self.assertEqual(safety["kind"], "reliability_lost")
        self.assertEqual(safety["outcome"], "safety_interrupt")
        receipt = safety["transition"]["terminal_receipt"]
        self.assertEqual(receipt["state"], "interrupted")
        self.assertGreater(receipt["consumed_frames"], 0)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        with self.assertRaises(DeviceEventBridgeError) as failed_ctx:
            bridge.inject_raw_event(_raw_event())
        self.assertEqual(failed_ctx.exception.code, "native_helper_exited")

        old_sub = bridge.subscription_id
        recovered = bridge.recover()
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.buffered_samples, 0)
        self.assertEqual(device.diagnostics()["counters"]["turns_started"], 1)
        self.assertEqual(device.diagnostics()["counters"]["turns_interrupted"], 1)
        diag = bridge.diagnostics()
        self.assertTrue(diag["enabled"])
        self.assertFalse(diag["safety_held"])
        self.assertIsNone(diag["failure_code"])
        self.assertNotEqual(bridge.subscription_id, old_sub)
        self.assertGreaterEqual(diag["counters"]["native_state_resets"], 1)
        self.assertGreaterEqual(diag["counters"]["recovery_resets"], 1)
        self.assertTrue(diag["helper"]["ready"])
        applied = self._send(
            bridge,
            seq,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-after-helper-restart",
                "deviceName": "V14 After Helper Restart",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(applied[0]["outcome"], "applied")
        self.assertEqual(device.route_id, applied[0]["route_id"])
        self.assertIsNot(device.token, token)
        self.assertTrue(bridge.close()["cleanup_ok"])

    def test_recover_and_resubscribe_restart_failure_fail_closed_retry(self) -> None:
        tmp_root = HERE / ".build_v06"
        tmp_root.mkdir(parents=True, exist_ok=True)
        temp_dir = Path(tempfile.mkdtemp(prefix="v14-restart-", dir=tmp_root))
        self.addCleanup(lambda: shutil.rmtree(temp_dir, ignore_errors=True))
        flag = temp_dir / "force-launch-failure.flag"
        wrapper = temp_dir / "helper-wrapper"
        real = str(DEFAULT_DEVICE_EVENT_HELPER_PATH)
        wrapper.write_text(
            f"#!{sys.executable}\n"
            "import os, sys\n"
            f"if os.path.exists({str(flag)!r}):\n"
            "    sys.stdout.write('not-json\\n')\n"
            "    sys.stdout.flush()\n"
            "    sys.exit(1)\n"
            f"os.execv({real!r}, [{real!r}] + sys.argv[1:])\n",
            encoding="utf-8",
        )
        wrapper.chmod(0o755)

        # 1) Explicit recover from V13 error: helper restart failure after V13
        # became running must fail-closed interrupt that owned generation, and
        # explicit recover must be retryable after the helper is restored.
        pool, device, _token = self._device(device_id="v14-recover-restart")
        bridge, seq = self._start_bridge(device, helper_path=wrapper)
        error = self._send(
            bridge,
            seq,
            source="coreaudio",
            kind="property_changed",
            selector="device_stream_configuration",
            target="output",
            deviceUID="v14-recover-restart-route",
            deviceName="V14 Recover Restart Route",
            alive=True,
            streamActive=False,
        )
        self.assertEqual(error[0]["outcome"], "applied")
        self.assertEqual(device.state, "error")
        flag.write_text("fail", encoding="utf-8")
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.recover()
        self.assertEqual(ctx.exception.code, "native_protocol_error")
        self.assertEqual(device.state, "interrupted")
        self.assertIsNone(bridge._helper)
        diag = bridge.diagnostics()
        self.assertTrue(diag["safety_held"])
        self.assertEqual(diag["hold_ownership"], "bridge_safety")
        self.assertFalse(diag["enabled"])
        self.assertEqual(diag["failure_code"], "native_protocol_error")
        self.assertGreaterEqual(
            diag["counters"]["unmonitored_fail_closed"], 1
        )
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["cleanup_ok"])
        flag.unlink()
        recovered = bridge.recover()
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(device.state, "running")
        diag = bridge.diagnostics()
        self.assertTrue(diag["enabled"])
        self.assertFalse(diag["safety_held"])
        self.assertIsNone(diag["failure_code"])
        self.assertTrue(diag["helper"]["ready"])
        applied = self._send(
            bridge,
            seq,
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="v14-recover-retry-route",
            deviceName="V14 Recover Retry Route",
            alive=True,
            streamActive=True,
        )
        self.assertEqual(applied[0]["outcome"], "applied")
        self.assertTrue(bridge.close()["cleanup_ok"])

        # 2) Public resubscribe while owning active running playback: helper
        # restart failure must safety-interrupt current V13 session; retry
        # resubscribe is rejected (no orphan helper), explicit recover works.
        pool, device, token = self._device(device_id="v14-resub-restart")
        handle = _start_turn(device, token, "v14-resub-restart-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, _seq = self._start_bridge(device, helper_path=wrapper)
        flag.write_text("fail", encoding="utf-8")
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.resubscribe()
        self.assertEqual(ctx.exception.code, "native_protocol_error")
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        self.assertIsNot(device.token, token)
        self.assertIsNone(bridge._helper)
        receipt_total = device.diagnostics()["counters"][
            "terminal_receipts_total"
        ]
        self.assertEqual(receipt_total, 1)
        diag = bridge.diagnostics()
        self.assertTrue(diag["safety_held"])
        self.assertEqual(diag["hold_ownership"], "bridge_safety")
        self.assertFalse(diag["enabled"])
        self.assertGreaterEqual(
            diag["counters"]["unmonitored_fail_closed"], 1
        )
        self.assertTrue(diag["helper"]["pipes_closed"])
        self.assertTrue(diag["helper"]["cleanup_ok"])
        safety_result = diag["history"]["results"][-1]
        self.assertEqual(safety_result["outcome"], "safety_interrupt")
        self.assertEqual(
            safety_result["transition"]["terminal_receipt"]["state"],
            "interrupted",
        )
        interrupted_token = device.token
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        with self.assertRaises(DeviceEventBridgeError) as rejected:
            bridge.resubscribe()
        self.assertEqual(rejected.exception.code, "event_reliability_lost")
        self.assertEqual(
            rejected.exception.detail, "explicit_recovery_required"
        )
        self.assertIsNone(bridge._helper)
        self.assertIs(device.token, interrupted_token)
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        self.assertGreaterEqual(
            bridge.diagnostics()["counters"]["resubscribe_rejected_safety"],
            1,
        )
        flag.unlink()
        recovered = bridge.recover()
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)
        diag = bridge.diagnostics()
        self.assertTrue(diag["enabled"])
        self.assertFalse(diag["safety_held"])
        self.assertTrue(diag["helper"]["ready"])
        applied = self._send(
            bridge,
            _seq,
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="v14-resub-retry-route",
            deviceName="V14 Resub Retry Route",
            alive=True,
            streamActive=True,
        )
        self.assertEqual(applied[0]["outcome"], "applied")
        self.assertTrue(bridge.close()["cleanup_ok"])

        # 3) Resubscribe restart failure while a pre-existing normal V13
        # interrupt hold is active preserves that hold (not safety-owned), and
        # a retry can rebuild monitoring and receive system_resume.
        pool, device, token = self._device(device_id="v14-resub-existing-irq")
        handle = _start_turn(device, token, "v14-c")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        bridge, seq = self._start_bridge(device, helper_path=wrapper)
        irq = self._send(bridge, seq, source="appkit", kind="will_sleep")
        self.assertEqual(irq[0]["outcome"], "applied")
        self.assertEqual(device.state, "interrupted")
        token_irq = device.token
        assert token_irq is not None
        receipt_total = device.diagnostics()["counters"][
            "terminal_receipts_total"
        ]
        flag.write_text("fail", encoding="utf-8")
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.resubscribe()
        self.assertEqual(ctx.exception.code, "native_protocol_error")
        self.assertEqual(device.state, "interrupted")
        self.assertIs(device.token, token_irq)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"],
            receipt_total,
        )
        diag = bridge.diagnostics()
        self.assertFalse(diag["safety_held"])
        self.assertEqual(diag["hold_ownership"], "v13_existing")
        self.assertGreaterEqual(
            diag["counters"]["existing_interrupt_preserved"], 1
        )
        self.assertIsNone(bridge._helper)
        flag.unlink()
        resub = bridge.resubscribe()
        self.assertTrue(resub["resubscribed"])
        self.assertIs(device.token, token_irq)
        self.assertEqual(device.state, "interrupted")
        self.assertTrue(bridge.diagnostics()["helper"]["ready"])
        wake = self._send(bridge, seq, source="appkit", kind="did_wake")
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertEqual(device.state, "running")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"],
            receipt_total,
        )
        self.assertTrue(bridge.close()["cleanup_ok"])

    def test_existing_interrupt_hold_ownership_and_resubscribe_resume(self) -> None:
        # 1) Normal V13 system interrupt hold, then helper reliability loss:
        # bridge must not take ownership, recover() must refuse to end it, and
        # resubscribe() rebuilds monitoring so system_resume ends it normally.
        pool, device, token = self._device(device_id="v14-hold-owner")
        handle = _start_turn(device, token, "v14-hold-owner-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertGreater(device.current_mouth, 0.0)
        bridge, seq = self._start_bridge(device)
        irq = self._send(bridge, seq, source="appkit", kind="will_sleep")
        self.assertEqual(irq[0]["outcome"], "applied")
        self.assertEqual(device.state, "interrupted")
        token_irq = device.token
        assert token_irq is not None
        self.assertEqual(device.current_mouth, 0.0)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        proc = bridge._helper
        self.assertIsNotNone(proc)
        assert proc is not None
        proc.kill()
        proc.wait(timeout=2)
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.pump(wait_ms=100)
        self.assertEqual(ctx.exception.code, "native_helper_exited")
        diag = bridge.diagnostics()
        self.assertFalse(diag["safety_held"])
        self.assertEqual(diag["hold_ownership"], "v13_existing")
        self.assertTrue(diag["reliability_lost"])
        self.assertGreaterEqual(
            diag["counters"]["existing_interrupt_preserved"], 1
        )
        self.assertEqual(diag["counters"]["safety_interrupts"], 0)
        self.assertEqual(device.state, "interrupted")
        self.assertIs(device.token, token_irq)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        last = diag["history"]["results"][-1]
        self.assertEqual(last["kind"], "reliability_lost")
        self.assertEqual(last["outcome"], "existing_interrupt_preserved")
        with self.assertRaises(DeviceEventBridgeError) as rec_ctx:
            bridge.recover()
        self.assertEqual(rec_ctx.exception.code, "device_interrupted")
        self.assertEqual(
            rec_ctx.exception.detail, "existing_interrupt_preserved"
        )
        self.assertEqual(device.state, "interrupted")
        self.assertIs(device.token, token_irq)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        resub = bridge.resubscribe()
        self.assertTrue(resub["resubscribed"])
        self.assertEqual(device.state, "interrupted")
        self.assertIs(device.token, token_irq)
        diag = bridge.diagnostics()
        self.assertFalse(diag["safety_held"])
        self.assertFalse(diag["reliability_lost"])
        self.assertIsNone(diag["failure_code"])
        self.assertTrue(diag["helper"]["ready"])
        wake = self._send(bridge, seq, source="appkit", kind="did_wake")
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertEqual(device.state, "running")
        self.assertIsNot(device.token, token_irq)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        self.assertTrue(bridge.close()["cleanup_ok"])

        # 2) Stacked loss during normal interrupt hold: helper failure still
        # preserves hold ownership; after resubscribe, did_wake releases the
        # hold into error (requires explicit recovery), not bypassed running.
        pool, device, _token = self._device(device_id="v14-hold-stacked")
        bridge, seq = self._start_bridge(device)
        self._send(bridge, seq, source="appkit", kind="will_sleep")
        route = self._send(
            bridge,
            seq,
            source="coreaudio",
            kind="property_changed",
            selector="default_output",
            deviceUID="v14-hold-stacked-route",
            deviceName="V14 Hold Stacked Route",
            alive=True,
            streamActive=True,
        )
        self.assertEqual(route[0]["outcome"], "applied")
        self.assertEqual(device.state, "interrupted")
        loss = self._send(
            bridge,
            seq,
            source="coreaudio",
            kind="property_changed",
            selector="device_stream_configuration",
            target="output",
            deviceUID="v14-hold-stacked-route",
            deviceName="V14 Hold Stacked Route",
            alive=True,
            streamActive=False,
        )
        self.assertEqual(loss[0]["kind"], "stream_disconnected")
        self.assertEqual(loss[0]["outcome"], "held")
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(
            device.diagnostics()["interrupt_loss_code"], "stream_disconnected"
        )
        token_hold = device.token
        proc = bridge._helper
        self.assertIsNotNone(proc)
        assert proc is not None
        proc.kill()
        proc.wait(timeout=2)
        with self.assertRaises(DeviceEventBridgeError) as ctx:
            bridge.pump(wait_ms=100)
        self.assertEqual(ctx.exception.code, "native_helper_exited")
        diag = bridge.diagnostics()
        self.assertFalse(diag["safety_held"])
        self.assertEqual(diag["hold_ownership"], "v13_existing")
        self.assertEqual(diag["counters"]["safety_interrupts"], 0)
        self.assertIs(device.token, token_hold)
        with self.assertRaises(DeviceEventBridgeError) as rec_ctx:
            bridge.recover()
        self.assertEqual(rec_ctx.exception.code, "device_interrupted")
        resub = bridge.resubscribe()
        self.assertTrue(resub["resubscribed"])
        self.assertEqual(device.state, "interrupted")
        self.assertIs(device.token, token_hold)
        wake = self._send(bridge, seq, source="appkit", kind="did_wake")
        self.assertEqual(wake[0]["kind"], "system_resume")
        self.assertEqual(wake[0]["outcome"], "applied")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "stream_disconnected")
        self.assertTrue(wake[0]["transition"]["requires_recovery"])
        recovered = bridge.recover()
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(device.state, "running")
        self.assertTrue(bridge.close()["cleanup_ok"])

    def test_cross_session_ownership_and_no_token_channel(self) -> None:
        pool_a = _TransportPool()
        device_a = pool_a.device(device_id="v14-device-a")
        token_a = device_a.start()["token"]
        self.addCleanup(
            lambda: device_a.close() if not device_a.closed else None
        )
        pool_b = _TransportPool()
        device_b = pool_b.device(device_id="v14-device-b")
        token_b = device_b.start()["token"]
        self.addCleanup(
            lambda: device_b.close() if not device_b.closed else None
        )
        bridge_a, seq_a = self._start_bridge(device_a)
        bridge_b, seq_b = self._start_bridge(device_b)
        self.assertNotEqual(bridge_a.subscription_id, bridge_b.subscription_id)
        res_a = self._send(
            bridge_a,
            seq_a,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-cross-a",
                "deviceName": "V14 Cross A",
                "alive": True,
                "streamActive": True,
            },
        )
        res_b = self._send(
            bridge_b,
            seq_b,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-cross-b",
                "deviceName": "V14 Cross B",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(res_a[0]["outcome"], "applied")
        self.assertEqual(res_b[0]["outcome"], "applied")
        self.assertNotEqual(device_a.route_id, device_b.route_id)
        self.assertEqual(device_a.route_id, res_a[0]["route_id"])
        self.assertEqual(device_b.route_id, res_b[0]["route_id"])
        self.assertIsNot(device_a.token, device_b.token)
        _assert_error(
            self,
            "foreign_token",
            lambda: device_b.push_input(b"\x00\x00", token=token_a),
        )
        _assert_error(
            self,
            "foreign_token",
            lambda: device_a.push_input(b"\x00\x00", token=token_b),
        )
        for payload in (
            json.dumps(res_a + res_b, sort_keys=True),
            json.dumps(bridge_a.diagnostics(), sort_keys=True),
            json.dumps(bridge_b.diagnostics(), sort_keys=True),
        ):
            self.assertNotIn("DeviceToken", payload)
            self.assertNotIn("owner_id", payload)
            self.assertNotIn(str(token_a), payload)
            self.assertNotIn(str(token_b), payload)
            self.assertNotIn(str(HERE), payload)
        closed_a = bridge_a.close()
        self.assertTrue(closed_a["cleanup_ok"])
        self.assertTrue(bridge_a.closed)
        self.assertFalse(bridge_b.closed)
        res_b2 = self._send(
            bridge_b,
            seq_b,
            **{
                "source": "coreaudio",
                "kind": "property_changed",
                "selector": "default_output",
                "deviceUID": "v14-cross-b2",
                "deviceName": "V14 Cross B2",
                "alive": True,
                "streamActive": True,
            },
        )
        self.assertEqual(res_b2[0]["outcome"], "applied")
        self.assertEqual(device_b.route_id, res_b2[0]["route_id"])
        self.assertEqual(device_a.route_id, res_a[0]["route_id"])


@unittest.skipUnless(HELPER_READY, "V14 native device-event helper not built")
class DeviceEventDemoCliTests(unittest.TestCase):
    def _run_json(
        self, args: List[str]
    ) -> Tuple[int, Dict[str, object], str]:
        proc = subprocess.run(
            [sys.executable, str(DEMO_PATH), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            cwd=str(HERE),
        )
        raw = proc.stdout.strip()
        self.assertTrue(raw, proc.stderr)
        report = json.loads(raw)
        return proc.returncode, report, raw

    def test_demo_cli_offline_and_require_native_and_sanitized(self) -> None:
        for mode in ("--offline-only", "--require-native"):
            with self.subTest(mode=mode):
                rc, report, raw = self._run_json([mode, "--json"])
                self.assertEqual(rc, 0)
                self.assertTrue(report["ok"])
                self.assertEqual(
                    report["schema"], "v14.device-event-demo-report.v1"
                )
                summary = report["summary"]
                self.assertEqual(
                    summary["schema"], "v14.device-event-demo.v1"
                )
                self.assertEqual(
                    summary["helper"]["mode"], "offline_synthetic_events"
                )
                self.assertEqual(summary["helper"]["device_io"], "none")
                self.assertFalse(
                    summary["helper"]["real_listeners_registered"]
                )
                self.assertFalse(summary["helper"]["token_channel"])
                self.assertTrue(
                    summary["helper"]["native_live_receiver_compiled"]
                )
                self.assertFalse(
                    summary["helper"]["ios_av_audio_session_interruption_available"]
                )
                self.assertEqual(
                    summary["helper"]["helper_exit_code"], 0
                )
                self.assertTrue(summary["helper"]["cleanup_ok"])
                self.assertFalse(summary["helper"]["helper_forced_kill"])
                self.assertTrue(summary["helper"]["pipes_closed"])
                self.assertTrue(all(summary["checks"].values()))
                self.assertGreater(
                    summary["events"]["native_events_accepted"], 0
                )
                self.assertGreater(
                    summary["events"]["native_rejected_duplicate"], 0
                )
                self.assertGreater(
                    summary["events"]["held_loss_events"], 0
                )
                self.assertGreater(
                    summary["events"]["format_rejected_events"], 0
                )
                self.assertGreater(summary["events"]["recovery_calls"], 0)
                self.assertEqual(
                    summary["events"]["protocol_errors"], 0
                )
                self.assertEqual(
                    summary["v13"]["cleanup_errors"], 0
                )
                for forbidden in (
                    str(HERE),
                    "/Volumes",
                    "/tmp",
                    "synthetic-route",
                    "Synthetic Output",
                    "SYNTH_V14",
                    "DeviceToken",
                    "owner_id",
                    "V14 Route",
                ):
                    self.assertNotIn(forbidden, raw)

    def test_demo_cli_missing_helper_is_sanitized(self) -> None:
        missing = "/tmp/v14-missing-device-event-helper"
        rc, report, raw = self._run_json(
            ["--require-native", "--helper-path", missing, "--json"]
        )
        self.assertEqual(rc, 3)
        self.assertFalse(report["ok"])
        self.assertEqual(report["error"], "native_unavailable")
        self.assertIsNone(report["summary"])
        self.assertEqual(report["schema"], "v14.device-event-demo-report.v1")
        self.assertNotIn(missing, raw)
        self.assertNotIn("/tmp", raw)

    def test_readme_v14_example_runs_offline_and_closes(self) -> None:
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        marker = "## 19. V14 原生音频设备事件桥接与离线验证"
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
        start = section.index("```python")
        start = section.index("\n", start) + 1
        end = section.index("```", start)
        code = section[start:end]
        namespace = {"__name__": "__readme_v14_example__"}
        exec(compile(code, "README.md#v14", "exec"), namespace)
        device = namespace.get("device")
        bridge = namespace.get("bridge")
        self.assertIsInstance(device, DeviceVoiceSession)
        self.assertIsInstance(bridge, NativeDeviceEventBridge)
        self.assertTrue(device.closed)
        self.assertTrue(bridge.closed)
        self.assertFalse(device.voice_enabled)
        diag = device.diagnostics()
        self.assertEqual(diag["counters"]["cleanup_errors"], 0)
        self.assertGreater(diag["counters"]["route_switches"], 0)
        bridge_diag = bridge.diagnostics()
        self.assertTrue(bridge_diag["helper"]["pipes_closed"])
        self.assertTrue(bridge_diag["helper"]["cleanup_ok"])
        self.assertEqual(bridge_diag["helper"]["helper_exit_code"], 0)
        self.assertEqual(namespace["result"]["kind"], "route_changed")
        self.assertEqual(namespace["result"]["outcome"], "applied")


if __name__ == "__main__":
    unittest.main()
