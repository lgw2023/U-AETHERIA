from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from typing import Dict, List, Optional, Sequence, Tuple

from device_voice import (
    DEVICE_DIAGNOSTICS_SCHEMA,
    DEVICE_TRANSITION_SCHEMA,
    DevicePlaybackHandle,
    DeviceToken,
    DeviceVoiceError,
    DeviceVoiceSession,
)
from duplex_fixture import (
    OfflineDuplexFixture,
    make_default_echo_channel,
    place_16k_pcm_ticks,
    plan_rendered_24k_ticks,
)
from echo_eval import synthetic_voice_pcm
from lip_timeline import LipSyncProcessor
from native_audio import DEFAULT_HELPER_PATH
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from stability_v11 import (
    BoundedNullAsrTransport,
    BoundedSyntheticTransport,
    STABILITY_CHUNK_SIZES,
)
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport
from voice_engine import PcmFormat
from voice_session import VoiceSessionEvent


HERE = Path(__file__).resolve().parent
DEMO_PATH = HERE / "demo_v13_device_lifecycle.py"
STABILITY_PATH = HERE / "stability_v13.py"
NATIVE_READY = os.access(DEFAULT_HELPER_PATH, os.X_OK)
_ODD_CHUNK_SIZES = (1, 3, 17, 63, 101, 257)


def _options(**overrides: object) -> Dict[str, object]:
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
    opts.update(overrides)
    return opts


class _TransportPool:
    def __init__(
        self,
        *,
        segment_ms: int = 200,
        options: Optional[Dict[str, object]] = None,
    ) -> None:
        self.tts: List[BoundedSyntheticTransport] = []
        self.asr: List[BoundedNullAsrTransport] = []
        self.segment_ms = segment_ms
        self.options = dict(options) if options is not None else _options()

    def tts_factory(self) -> BoundedSyntheticTransport:
        transport = BoundedSyntheticTransport(
            chunk_ms=10, segment_ms=self.segment_ms
        )
        self.tts.append(transport)
        return transport

    def asr_factory(self) -> BoundedNullAsrTransport:
        transport = BoundedNullAsrTransport()
        self.asr.append(transport)
        return transport

    def device(self, **kwargs: object) -> DeviceVoiceSession:
        base: Dict[str, object] = {
            "device_id": "v13-test-device",
            "session_id": "v13-test-session",
            "scope_id": "v13-test-scope",
            "tts_transport_factory": self.tts_factory,
            "asr_transport_factory": self.asr_factory,
            "session_options": dict(self.options),
        }
        base.update(kwargs)
        return DeviceVoiceSession(**base)  # type: ignore[arg-type]


class _HookSyntheticTransport(BoundedSyntheticTransport):
    def __init__(
        self,
        *,
        hooks: Optional[Dict[str, object]] = None,
        **kwargs: object,
    ) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._hooks = dict(hooks or {})

    def start(
        self,
        request: object,
        emit: object,
        *,
        credential: object = None,
    ) -> None:
        hook = self._hooks.get("start")
        if callable(hook):
            hook()
        return super().start(
            request, emit, credential=credential  # type: ignore[arg-type]
        )

    def poll(self) -> None:
        hook = self._hooks.get("poll")
        if callable(hook):
            hook()
        return super().poll()

    def stop(self, playback_id: object, reason: object) -> None:
        hook = self._hooks.get("stop")
        if callable(hook):
            hook()
        return super().stop(
            playback_id, reason  # type: ignore[arg-type]
        )

    def close(self) -> None:
        hook = self._hooks.get("close")
        if callable(hook):
            hook()
        return super().close()


class _CloseFailingTransport(BoundedSyntheticTransport):
    def close(self) -> None:
        super().close()
        raise RuntimeError("synthetic transport close failure")


def _push_odd(
    device: DeviceVoiceSession, token: DeviceToken, data: bytes
) -> None:
    index = 0
    chunk_index = 0
    while index < len(data):
        size = _ODD_CHUNK_SIZES[chunk_index % len(_ODD_CHUNK_SIZES)]
        device.push_input(data[index : index + size], token=token)
        index += size
        chunk_index += 1


def _start_turn(
    device: DeviceVoiceSession,
    token: DeviceToken,
    turn_id: str = "turn-1",
    *,
    text: str = "SYNTH_V13_TEXT",
    segment_id: str = "seg-1",
    arm_barge_in: bool = False,
) -> DevicePlaybackHandle:
    handle = device.start_text_turn(
        turn_id, token=token, arm_barge_in=arm_barge_in
    )
    device.append_text_segment(text, segment_id, handle=handle)
    device.end_text_input(handle=handle)
    return handle


def _assert_error(
    case: unittest.TestCase, code: str, action: object
) -> DeviceVoiceError:
    try:
        action()  # type: ignore[operator]
    except DeviceVoiceError as exc:
        case.assertEqual(exc.code, code)
        return exc
    case.fail("expected DeviceVoiceError(%s)" % code)


def _fixture(
    seed: int,
    total_ticks: int,
    *,
    near: bool = False,
    near_start_tick: int = 10,
    near_duration_ticks: int = 12,
    source_ticks: Optional[int] = None,
    stop_tick: Optional[int] = None,
) -> Tuple[bytes, List[bytes]]:
    source_count = (
        total_ticks if source_ticks is None else max(1, min(total_ticks, source_ticks))
    )
    remote = synthetic_voice_pcm(
        source_count * 240,
        sample_rate=24000,
        seed=seed,
        amp=0.35,
        env_hz=(2.1 + 0.1 * (seed % 7), 4.1 + 0.1 * (seed % 5)),
    )
    planned = plan_rendered_24k_ticks(
        remote, total_ticks=total_ticks, stop_tick=stop_tick
    )
    if near:
        near_pcm = synthetic_voice_pcm(
            near_duration_ticks * 10 * 16,
            sample_rate=16000,
            seed=seed + 9,
            amp=0.32,
            env_hz=(3.7, 5.9),
        )
        near_ticks = place_16k_pcm_ticks(
            total_ticks,
            near_pcm,
            start_tick=near_start_tick,
            duration_ticks=near_duration_ticks,
        )
    else:
        near_ticks = [b"\x00" * 320] * total_ticks
    fixture = OfflineDuplexFixture(
        rendered_24k_ticks=planned,
        near_end_16k_ticks=near_ticks,
        channel=make_default_echo_channel(seed=seed),
    )
    return remote, list(fixture.mic_ticks)


class DeviceLifecycleConstructionTests(unittest.TestCase):
    def test_initialization_validation_and_initialized_state(self) -> None:
        pool = _TransportPool()
        with self.assertRaises(ValueError):
            pool.device(device_id="")
        with self.assertRaises(TypeError):
            DeviceVoiceSession(
                device_id="d",
                tts_transport_factory=None,  # type: ignore[arg-type]
                asr_transport_factory=pool.asr_factory,
            )
        with self.assertRaises(TypeError):
            pool.device(session_options=["not", "mapping"])
        with self.assertRaises(ValueError):
            pool.device(max_clock_jump_ms=0)
        with self.assertRaises(ValueError):
            pool.device(max_transitions=0)
        with self.assertRaises(ValueError):
            pool.device(max_receipts=0)
        with self.assertRaises(ValueError):
            pool.device(max_recent_errors=0)
        for reserved in ("asr_transport", "tts_transport", "on_event"):
            with self.subTest(reserved=reserved):
                with self.assertRaises(ValueError):
                    pool.device(session_options={reserved: object()})
        with self.assertRaises(ValueError):
            pool.device(session_options={"session_id": "wrong"})
        with self.assertRaises(ValueError):
            pool.device(session_options={"scope_id": "wrong"})
        with self.assertRaises(DeviceVoiceError) as ctx:
            pool.device(input_format=PcmFormat(sample_rate=8000))
        self.assertEqual(ctx.exception.code, "format_unsupported")
        with self.assertRaises(DeviceVoiceError) as ctx:
            pool.device(output_format=PcmFormat(sample_rate=16000))
        self.assertEqual(ctx.exception.code, "format_unsupported")
        with self.assertRaises(ValueError):
            PcmFormat(sample_rate=16000, channels=2)
        with self.assertRaises(ValueError):
            PcmFormat(sample_rate=16000, sample_width=1)

        device = pool.device(
            input_format=PcmFormat(sample_rate=16000),
            output_format=PcmFormat(sample_rate=24000),
        )
        self.assertEqual(device.state, "initialized")
        self.assertEqual(device.generation, 0)
        self.assertIsNone(device.token)
        self.assertEqual(device.diagnostics()["schema"], DEVICE_DIAGNOSTICS_SCHEMA)
        _assert_error(self, "invalid_token", lambda: device.push_input(b"\0\0", token=None))  # type: ignore[arg-type]
        _assert_error(self, "invalid_token", lambda: device.switch_route("r", object()))  # type: ignore[arg-type]
        self.assertEqual(device.state, "initialized")
        closed = device.close()
        self.assertTrue(device.closed)
        self.assertEqual(closed["state"], "closed")
        self.assertEqual(closed["generation"], 1)
        self.assertEqual(closed["cleanup"]["close_errors"], 0)
        self.assertTrue(closed["cleanup"]["no_active_session"])

    def test_partial_factory_failures_close_resources_and_recover(self) -> None:
        class _FakeResource:
            def __init__(self, *, fail_close: bool = False) -> None:
                self.closed = False
                self.close_calls = 0
                self.fail_close = fail_close

            def close(self) -> None:
                self.close_calls += 1
                if self.fail_close:
                    raise RuntimeError("synthetic close failure")
                self.closed = True

        created: List[_FakeResource] = []
        fail_mode = {"tts": True, "asr": True, "tts_close": False}

        def tts_factory() -> object:
            if fail_mode["tts"]:
                raise RuntimeError("synthetic tts factory failure")
            resource = _FakeResource(fail_close=fail_mode["tts_close"])
            created.append(resource)
            return resource

        def asr_factory() -> object:
            if fail_mode["asr"]:
                raise RuntimeError("synthetic asr factory failure")
            return _FakeResource()

        device = DeviceVoiceSession(
            device_id="partial",
            tts_transport_factory=tts_factory,
            asr_transport_factory=asr_factory,
            session_options=_options(),
        )
        with self.assertRaises(DeviceVoiceError) as ctx:
            device.start()
        self.assertEqual(ctx.exception.code, "session_init_failed")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "session_init_failed")
        self.assertIsNotNone(ctx.exception.transition)
        self.assertTrue(ctx.exception.transition["cleanup"]["partial_init"])
        self.assertEqual(
            ctx.exception.transition["cleanup"]["partial_resources_closed"], 0
        )
        self.assertEqual(device.diagnostics()["counters"]["session_creation_failures"], 1)
        _assert_error(self, "recovery_required", device.start)

        # TTS succeeds then ASR fails: TTS is closed during partial cleanup.
        fail_mode.update({"tts": False, "asr": True})
        with self.assertRaises(DeviceVoiceError) as ctx2:
            device.recover()
        self.assertEqual(ctx2.exception.code, "session_init_failed")
        self.assertEqual(len(created), 1)
        self.assertTrue(created[0].closed)
        self.assertEqual(created[0].close_calls, 1)
        self.assertEqual(
            ctx2.exception.transition["cleanup"]["partial_resources_closed"], 1
        )
        self.assertEqual(device.diagnostics()["counters"]["partial_init_cleanup_closed"], 1)
        self.assertEqual(device.diagnostics()["counters"]["cleanup_errors"], 0)

        # Partial cleanup close failure is recorded, not leaked.
        fail_mode.update({"tts": False, "asr": True, "tts_close": True})
        with self.assertRaises(DeviceVoiceError) as ctx3:
            device.recover()
        self.assertEqual(ctx3.exception.code, "session_init_failed")
        self.assertEqual(
            ctx3.exception.transition["cleanup"]["partial_resources_closed"], 0
        )
        self.assertEqual(
            ctx3.exception.transition["cleanup"]["partial_cleanup_errors"], 1
        )
        self.assertFalse(ctx3.exception.transition["cleanup_ok"])
        self.assertTrue(ctx3.exception.transition["cleanup_failed"])
        self.assertFalse(
            ctx3.exception.transition["cleanup"]["cleanup_ok"]
        )
        self.assertTrue(
            ctx3.exception.transition["cleanup"]["cleanup_failed"]
        )
        self.assertEqual(device.diagnostics()["counters"]["cleanup_errors"], 1)
        _assert_error(self, "device_not_running", lambda: device.push_input(b"", token=ctx3.exception.transition["token"]))
        closed = device.close()
        self.assertEqual(closed["cleanup"]["close_errors"], 0)
        self.assertEqual(device.state, "closed")

    def test_native_missing_helper_partial_init_failure_closes_transports(self) -> None:
        pool = _TransportPool(
            options=_options(
                render_backend="native",
                helper_path="/tmp/v13-test-no-such-helper",
            )
        )
        device = pool.device()
        with self.assertRaises(DeviceVoiceError) as ctx:
            device.start()
        self.assertEqual(ctx.exception.code, "native_unavailable")
        self.assertIsNotNone(ctx.exception.transition)
        self.assertEqual(
            ctx.exception.transition["cleanup"]["partial_resources_closed"], 2
        )
        self.assertEqual(len(pool.tts), 1)
        self.assertEqual(len(pool.asr), 1)
        self.assertTrue(pool.tts[0].closed)
        self.assertTrue(pool.asr[0].closed)
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "native_unavailable")
        self.assertFalse(device.diagnostics()["active_session"])
        _assert_error(self, "recovery_required", device.start)
        device.close()
        self.assertTrue(device.closed)

    def test_voice_enabled_change_persists_across_all_rebuilds(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        self.assertTrue(device.voice_enabled)
        self.assertTrue(
            device.diagnostics()["current_session"]["voice_enabled"]
        )
        device.set_voice_enabled(False, token=token)
        self.assertFalse(device.voice_enabled)

        def assert_disabled() -> None:
            self.assertFalse(device.voice_enabled)
            current = device.diagnostics()
            self.assertFalse(current["voice_enabled"])
            if current["current_session"] is not None:
                self.assertFalse(
                    current["current_session"]["voice_enabled"]
                )

        assert_disabled()
        token = device.switch_route("r-disabled", token)["token"]
        assert_disabled()
        token = device.reconnect(token)["token"]
        assert_disabled()
        token = device.format_change(token)["token"]
        assert_disabled()
        held = device.system_interrupt_start(token)
        assert_disabled()
        token = device.system_interrupt_end(held["token"])["token"]
        assert_disabled()
        lost = device.device_lost(token)
        assert_disabled()
        token = device.recover(lost["token"])["token"]
        assert_disabled()
        stopped = device.stop(token)
        assert_disabled()
        token = device.start()["token"]
        assert_disabled()

        device.set_voice_enabled(True, token=token)
        self.assertTrue(device.voice_enabled)

        def assert_enabled() -> None:
            self.assertTrue(device.voice_enabled)
            current = device.diagnostics()
            self.assertTrue(current["voice_enabled"])
            if current["current_session"] is not None:
                self.assertTrue(current["current_session"]["voice_enabled"])

        assert_enabled()
        token = device.reconnect(token)["token"]
        assert_enabled()
        token = device.format_change(token)["token"]
        assert_enabled()
        held = device.system_interrupt_start(token)
        token = device.system_interrupt_end(held["token"])["token"]
        assert_enabled()
        token = device.stop(token)["token"]
        assert_enabled()
        token = device.start()["token"]
        assert_enabled()
        with self.assertRaises(TypeError):
            device.set_voice_enabled(1, token=token)  # type: ignore[arg-type]
        self.assertEqual(device.state, "running")
        assert_enabled()
        device.close()
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["session_creation_failures"], 0)
        self.assertEqual(counters["cleanup_errors"], 0)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_stateful_session_options_closed_or_reused_rejected(self) -> None:
        options = _options(character_id="synthetic-character")
        pool = _TransportPool()

        closed_processor = LipSyncProcessor(
            enabled=True,
            voice_enabled=True,
            lip_capable=True,
            scope_id="v13-test-scope",
            character_id="synthetic-character",
            sample_rate=24000,
        )
        closed_processor.close()
        with self.assertRaises(DeviceVoiceError) as closed_ctx:
            pool.device(
                session_options={
                    **options,
                    "lip_processor": closed_processor,
                }
            )
        self.assertEqual(
            closed_ctx.exception.code, "stateful_option_closed"
        )

        processor = LipSyncProcessor(
            enabled=True,
            voice_enabled=True,
            lip_capable=True,
            scope_id="v13-test-scope",
            character_id="synthetic-character",
            sample_rate=24000,
        )
        device = pool.device(
            session_options={**options, "lip_processor": processor}
        )
        token = device.start()["token"]
        self.assertEqual(device.state, "running")
        self.assertFalse(processor.closed)
        with self.assertRaises(DeviceVoiceError) as reuse_ctx:
            device.switch_route("r-next", token)
        self.assertEqual(
            reuse_ctx.exception.code, "stateful_option_closed"
        )
        transition = reuse_ctx.exception.transition
        self.assertIsNotNone(transition)
        self.assertEqual(transition["state"], "error")
        self.assertEqual(
            transition["failure_code"], "stateful_option_closed"
        )
        self.assertEqual(
            transition["cleanup"]["partial_resources_closed"], 0
        )
        self.assertTrue(processor.closed)
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "stateful_option_closed")
        self.assertFalse(device.diagnostics()["active_session"])
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["session_creations"], 1)
        self.assertEqual(counters["session_closures"], 1)
        self.assertTrue(pool.tts[0].closed)
        self.assertTrue(pool.asr[0].closed)
        with self.assertRaises(DeviceVoiceError) as stale_ctx:
            device.push_input(b"\x00\x00", token=token)
        self.assertEqual(stale_ctx.exception.code, "stale_generation")
        closed = device.close()
        self.assertEqual(closed["state"], "closed")
        self.assertEqual(closed["cleanup"]["close_errors"], 0)

    def test_factory_failure_then_explicit_recover_starts_healthy(self) -> None:
        pool = _TransportPool()
        fail = {"tts": True}

        def tts_factory() -> object:
            if fail["tts"]:
                fail["tts"] = False
                raise RuntimeError("synthetic one-shot factory failure")
            return pool.tts_factory()

        device = DeviceVoiceSession(
            device_id="v13-recover-device",
            tts_transport_factory=tts_factory,
            asr_transport_factory=pool.asr_factory,
            session_options=_options(),
        )
        with self.assertRaises(DeviceVoiceError) as ctx:
            device.start()
        self.assertEqual(ctx.exception.code, "session_init_failed")
        self.assertEqual(device.state, "error")
        error_token = ctx.exception.transition["token"]
        _assert_error(self, "recovery_required", device.start)
        recovered = device.recover(error_token)
        token = recovered["token"]
        self.assertEqual(recovered["state"], "running")
        self.assertGreater(token.generation, error_token.generation)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=error_token),
        )
        _start_turn(device, token, "recovered-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertEqual(device.state, "running")
        device.close()
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["session_creation_failures"], 1)
        self.assertEqual(counters["session_creations"], 1)
        self.assertEqual(counters["session_closures"], 1)
        self.assertEqual(counters["cleanup_errors"], 0)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_nonfatal_queue_overflow_and_bad_pcm_keep_running(self) -> None:
        pool = _TransportPool(
            options=_options(
                startup_fill_samples=0, max_queue_samples=160
            )
        )
        device = pool.device()
        token = device.start()["token"]
        with self.assertRaises(DeviceVoiceError) as ctx:
            device.push_input(b"\x00\x00" * 161, token=token)
        self.assertEqual(ctx.exception.code, "input_queue_overflow")
        self.assertEqual(device.state, "running")
        self.assertEqual(device.token, token)
        with self.assertRaises(TypeError):
            device.push_input("not-bytes", token=token)  # type: ignore[arg-type]
        self.assertEqual(device.state, "running")
        self.assertEqual(device.buffered_samples, 0)
        accepted = device.push_input(b"\x00\x00" * 3 + b"\xEE", token=token)
        self.assertEqual(accepted, 3)
        self.assertEqual(device.buffered_samples, 3)
        self.assertEqual(device.pending_odd_bytes, 1)
        # Adding 158 more samples exceeds max_queue_samples=160 atomically.
        with self.assertRaises(DeviceVoiceError) as ctx2:
            device.push_input(b"\x00\x00" * 158, token=token)
        self.assertEqual(ctx2.exception.code, "input_queue_overflow")
        self.assertEqual(device.buffered_samples, 3)
        self.assertEqual(device.pending_odd_bytes, 1)
        self.assertEqual(device.state, "running")
        diag = device.diagnostics()
        self.assertIn("input_queue_overflow", diag["recent_errors"])
        self.assertGreaterEqual(diag["counters"]["nonfatal_errors"], 2)
        stop = device.stop(token)
        self.assertEqual(stop["cleanup"]["close_errors"], 0)
        acct = stop["cleanup"]["buffer"]["input_accounting"]
        self.assertGreaterEqual(acct["dropped_incomplete_bytes_total"], 1)
        self.assertTrue(acct["sample_conservation_ok"])
        self.assertTrue(acct["byte_conservation_ok"])
        device.close()
    def test_session_constructor_failure_closes_partial_resources(self) -> None:
        # An invalid adapter option makes BufferedVoiceSession construction
        # fail after both transports were created; the wrapper closes both.
        pool = _TransportPool(options=_options(max_queue_samples=0))
        device = pool.device()
        with self.assertRaises(DeviceVoiceError) as ctx:
            device.start()
        self.assertEqual(ctx.exception.code, "session_init_failed")
        self.assertEqual(device.state, "error")
        self.assertEqual(len(pool.tts), 1)
        self.assertEqual(len(pool.asr), 1)
        self.assertTrue(pool.tts[0].closed)
        self.assertTrue(pool.asr[0].closed)
        self.assertEqual(
            ctx.exception.transition["cleanup"]["partial_resources_closed"], 2
        )
        device.close()
        self.assertTrue(device.closed)


class DeviceLifecycleStateTests(unittest.TestCase):
    def test_start_stop_restart_and_stale_controls(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        started = device.start()
        token = started["token"]
        self.assertEqual(device.state, "running")
        self.assertEqual(token.generation, 1)
        self.assertEqual(started["cleanup"]["new_session"], True)
        _assert_error(self, "device_already_started", device.start)
        stopped = device.stop(token)
        self.assertEqual(stopped["state"], "stopped")
        self.assertIsNone(stopped["terminal_receipt"])
        stopped_token = stopped["token"]
        self.assertGreater(stopped_token.generation, token.generation)
        duplicate = device.stop(stopped_token)
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(device.state, "stopped")
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.advance_output(10, token=token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.recover(token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.switch_route("late-route", token),
        )
        restarted = device.start()
        token3 = restarted["token"]
        self.assertEqual(device.state, "running")
        self.assertGreater(token3.generation, stopped_token.generation)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=stopped_token),
        )
        closed = device.close()
        self.assertEqual(closed["state"], "closed")
        closed_token = closed["token"]
        duplicate_close = device.close()
        self.assertTrue(duplicate_close["duplicate"])
        self.assertEqual(duplicate_close["token"], closed_token)
        _assert_error(
            self,
            "closed",
            lambda: device.push_input(b"\x00\x00", token=token3),
        )
        _assert_error(self, "closed", device.start)
        _assert_error(self, "closed", lambda: device.revoke("too_late"))
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["starts"], 2)
        self.assertEqual(counters["stops"], 1)
        self.assertEqual(counters["closes"], 1)
        self.assertEqual(counters["duplicate_events"], 2)
        self.assertEqual(counters["stale_token_rejections"], 6)

    def test_active_playback_route_switch_cleanup_and_unique_receipt(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        old_session = device._session  # test inspection for late callback check
        handle = _start_turn(device, token)
        _push_odd(device, token, b"\x00\x00" * 320)
        for tick in (1, 2):
            device.advance_output(
                10, token=token, device_clock_ms=tick * 10
            )
        self.assertIsNotNone(device.active_playback_handle)
        self.assertGreater(device.current_mouth, 0.0)
        # Add an odd tail byte and extra samples; termination must drop/clear.
        _push_odd(device, token, b"\x01\x02" * 10 + b"\xEE")
        self.assertEqual(device.pending_odd_bytes, 1)
        self.assertGreaterEqual(device.buffered_samples, 1)
        receipts_before = device.diagnostics()["counters"]["terminal_receipts_total"]
        switch = device.switch_route("route-b", token, event_seq=1, observed_ms=50, device_id=device.device_id)
        self.assertEqual(switch["state"], "running")
        new_token = switch["token"]
        self.assertEqual(new_token.route_id, "route-b")
        self.assertGreater(new_token.generation, token.generation)
        receipt = switch["terminal_receipt"]
        self.assertIsNotNone(receipt)
        self.assertEqual(receipt["state"], "interrupted")
        self.assertEqual(receipt["reason"], "route_switch")
        self.assertEqual(receipt["turn_id"], handle.turn_id)
        self.assertEqual(receipt["playback_id"], handle.playback_id)
        self.assertGreater(receipt["consumed_frames"], 0)
        self.assertTrue(receipt["terminal"])
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"],
            receipts_before + 1,
        )
        cleanup = switch["cleanup"]
        self.assertTrue(cleanup["session_closed"])
        self.assertEqual(cleanup["close_errors"], 0)
        self.assertTrue(cleanup["echo_closed"])
        self.assertTrue(cleanup["lip_closed"])
        self.assertTrue(cleanup["barge_closed"])
        self.assertTrue(cleanup["lip_zero"])
        self.assertEqual(cleanup["current_mouth"], 0.0)
        self.assertEqual(cleanup["resources_closed"], {"tts": True, "asr": True})
        acct = cleanup["buffer"]["input_accounting"]
        self.assertTrue(acct["sample_conservation_ok"])
        self.assertTrue(acct["byte_conservation_ok"])
        self.assertTrue(acct["output_sample_partition_ok"])
        self.assertTrue(acct["clock_accounting_ok"])
        self.assertGreaterEqual(acct["dropped_incomplete_bytes_total"], 1)
        self.assertEqual(acct["buffered_samples"], 0)
        self.assertTrue(pool.tts[0].closed)
        self.assertTrue(pool.asr[0].closed)
        self.assertFalse(pool.tts[1].closed)
        self.assertFalse(pool.asr[1].closed)
        # New generation starts from fresh state.
        self.assertEqual(device.buffered_samples, 0)
        self.assertEqual(device.pending_odd_bytes, 0)
        self.assertEqual(device.current_mouth, 0.0)
        self.assertIsNone(device.active_playback_handle)
        current = device.diagnostics()["current_session"]
        self.assertEqual(
            current["buffer"]["input_accounting"]["accepted_samples_total"], 0
        )
        self.assertEqual(current["duplex"]["echo"]["processed_frames"], 0)
        self.assertEqual(
            current["buffer"]["adaptive"]["history_points"]
            if current["buffer"]["adaptive"].get("enabled")
            else 0,
            0,
        )
        # Old token and handle cannot affect the new generation.
        _assert_error(self, "stale_generation", lambda: device.push_input(b"\x00\x00", token=token))
        _assert_error(self, "stale_generation", lambda: device.advance_output(10, token=token))
        _assert_error(self, "stale_generation", lambda: device.switch_route("route-c", token))
        _assert_error(self, "stale_generation", lambda: device.stop(token))
        _assert_error(self, "stale_generation", lambda: device.recover(token))
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.append_text_segment("LATE", "late", handle=handle),
        )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=handle),
        )
        # Late callback from the old session is ignored and counted.
        stale_before = device.diagnostics()["counters"]["stale_callback_rejections"]
        late_event = VoiceSessionEvent(
            type="error",
            at_ms=999,
            session_id="old-session",
            scope_id="old-scope",
            error_code="late_old_fault",
            playback_id=handle.playback_id,
            turn_id=handle.turn_id,
            terminal=True,
        )
        _require_attr(_require_attr(old_session, "_session"), "_on_event")(
            late_event
        )
        late_receipt = VoiceSessionEvent(
            type="turn_receipt",
            at_ms=1000,
            session_id="old-session",
            scope_id="old-scope",
            state="failed",
            reason="late_old_fault",
            playback_id=handle.playback_id,
            turn_id=handle.turn_id,
            terminal=True,
            consumed_frames=999,
            position_ms=41.5,
            error_code="late_old_fault",
        )
        _require_attr(_require_attr(old_session, "_session"), "_on_event")(
            late_receipt
        )
        diag = device.diagnostics()
        self.assertEqual(
            diag["counters"]["stale_callback_rejections"], stale_before + 2
        )
        self.assertEqual(diag["state"], "running")
        self.assertEqual(diag["counters"]["terminal_receipts_total"], receipts_before + 1)
        self.assertEqual(len(diag["recent_errors"]), 0)
        # New turn works and old content is not replayed by the new session.
        handle2 = _start_turn(device, new_token, "turn-2", text="NEW_TEXT", segment_id="seg-2")
        self.assertEqual(device.active_playback_handle, handle2)
        events2 = device.drain_events(new_token)
        self.assertTrue(
            all(
                getattr(event, "turn_id", None) != "turn-1"
                for event in events2
            )
        )
        device.stop(new_token)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))
        self.assertEqual(device.close()["cleanup"]["close_errors"], 0)

    def test_reconnect_same_id_repeated_switch_and_old_resume(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "turn-a")
        reconnect = device.reconnect(token, event_seq=1, observed_ms=10)
        token2 = reconnect["token"]
        self.assertEqual(reconnect["terminal_receipt"]["state"], "interrupted")
        self.assertEqual(reconnect["terminal_receipt"]["reason"], "same_id_reconnect")
        self.assertGreater(token2.generation, token.generation)
        self.assertEqual(device.device_id, "v13-test-device")
        self.assertEqual(device.session_id, "v13-test-session")
        _assert_error(self, "stale_generation", lambda: device.reconnect(token))
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.append_text_segment(
                "x", handle=dataclasses.replace(
                    DevicePlaybackHandle(token=token, playback_id=1, turn_id="turn-a")
                )
            ),
        )
        _start_turn(device, token2, "turn-b")
        switch1 = device.switch_route("r1", token2, event_seq=2, observed_ms=20)
        token3 = switch1["token"]
        self.assertEqual(switch1["terminal_receipt"]["reason"], "route_switch")
        _start_turn(device, token3, "turn-c")
        switch2 = device.switch_route("r2", token3, event_seq=3, observed_ms=30)
        token4 = switch2["token"]
        self.assertGreater(token4.generation, token3.generation)
        self.assertGreater(token3.generation, token2.generation)
        receipts = [switch1["terminal_receipt"], switch2["terminal_receipt"]]
        self.assertEqual(len(receipts), 2)
        self.assertNotEqual(
            receipts[0]["generation"], receipts[1]["generation"]
        )
        self.assertEqual(
            [r["turn_id"] for r in receipts], ["turn-b", "turn-c"]
        )
        for old_token in (token, token2, token3):
            _assert_error(
                self,
                "stale_generation",
                lambda old=old_token: device.push_input(b"\x00\x00", token=old),
            )
        # Repeated identical current-state call that is not idempotent creates
        # a normal new generation, never a silent reuse.
        _start_turn(device, token4, "turn-d")
        switch3 = device.switch_route("r3", token4, event_seq=4, observed_ms=40)
        self.assertGreater(switch3["token"].generation, token4.generation)
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["reconnects"], 1)
        self.assertEqual(counters["route_switches"], 3)
        self.assertEqual(counters["session_creations"], 5)
        self.assertEqual(counters["cleanup_errors"], 0)
        device.close(event_seq=5, observed_ms=50)
        self.assertTrue(device.closed)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_system_interrupt_duplicate_out_of_order_and_resume_rejection(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "interrupt-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        start = device.system_interrupt_start(
            token,
            "system_focus",
            event_seq=10,
            observed_ms=100,
            device_id=device.device_id,
        )
        self.assertEqual(start["state"], "interrupted")
        self.assertEqual(start["terminal_receipt"]["state"], "interrupted")
        self.assertTrue(start["cleanup"]["session_closed"])
        self.assertEqual(start["cleanup"]["resources_closed"], {"tts": True, "asr": True})
        self.assertEqual(start["terminal_receipt"]["consumed_frames"], 240)
        interrupt_token = start["token"]
        _assert_error(
            self,
            "duplicate_event",
            lambda: device.system_interrupt_start(
                interrupt_token,
                "system_focus",
                event_seq=10,
                observed_ms=100,
            ),
        )
        duplicate = device.system_interrupt_start(
            interrupt_token,
            "system_focus",
            event_seq=11,
            observed_ms=110,
        )
        self.assertTrue(duplicate["duplicate"])
        self.assertIsNone(duplicate["terminal_receipt"])
        self.assertEqual(device.state, "interrupted")
        _assert_error(
            self,
            "out_of_order_event",
            lambda: device.system_interrupt_start(
                interrupt_token,
                "system_focus",
                event_seq=9,
                observed_ms=120,
            ),
        )
        _assert_error(
            self,
            "out_of_order_event",
            lambda: device.device_lost(
                interrupt_token,
                event_seq=12,
                observed_ms=105,
            ),
        )
        _assert_error(
            self,
            "foreign_device",
            lambda: device.system_interrupt_start(
                interrupt_token,
                "system_focus",
                event_seq=12,
                observed_ms=130,
                device_id="other-device",
            ),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "device_interrupted",
            lambda: device.push_input(b"\x00\x00", token=interrupt_token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.system_interrupt_end(
                interrupt_token,
                event_seq=12,
                observed_ms=130,
                lifecycle_generation=interrupt_token.generation - 1,
            ),
        )
        end = device.system_interrupt_end(
            interrupt_token,
            event_seq=12,
            observed_ms=130,
            lifecycle_generation=interrupt_token.generation,
        )
        self.assertEqual(end["state"], "running")
        resumed_token = end["token"]
        self.assertGreater(resumed_token.generation, interrupt_token.generation)
        # Old interrupt resume and old pre-interrupt controls cannot revive or
        # mutate the new generation.
        _assert_error(
            self,
            "stale_generation",
            lambda: device.system_interrupt_end(interrupt_token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.system_interrupt_start(interrupt_token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(self, "device_already_running", device.recover)
        self.assertEqual(device.state, "running")
        diag = device.diagnostics()
        self.assertEqual(diag["clock"]["last_event_seq"], 12)
        self.assertEqual(diag["clock"]["last_event_observed_ms"], 130)
        counters = diag["counters"]
        self.assertEqual(counters["interrupt_starts"], 1)
        self.assertEqual(counters["interrupt_ends"], 1)
        self.assertEqual(counters["duplicate_events"], 2)
        self.assertEqual(counters["out_of_order_events"], 2)
        self.assertEqual(counters["foreign_device_rejections"], 1)
        self.assertEqual(counters["stale_event_generation_rejections"], 1)
        device.close(event_seq=13, observed_ms=140)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_device_lost_stream_disconnected_duplicates_and_recover(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "lost-turn")
        lost = device.device_lost(token, "unplugged", event_seq=1, observed_ms=1)
        self.assertEqual(lost["state"], "error")
        self.assertEqual(lost["failure_code"], "device_lost")
        self.assertEqual(lost["terminal_receipt"]["state"], "interrupted")
        self.assertEqual(lost["terminal_receipt"]["reason"], "unplugged")
        error_token = lost["token"]
        self.assertEqual(lost["cleanup"]["resources_closed"], {"tts": True, "asr": True})
        duplicate = device.device_lost(error_token, event_seq=2, observed_ms=2)
        self.assertTrue(duplicate["duplicate"])
        self.assertIsNone(duplicate["terminal_receipt"])
        _assert_error(self, "recovery_required", device.start)
        recovered = device.recover(error_token, event_seq=4, observed_ms=4)
        self.assertEqual(recovered["state"], "running")
        token2 = recovered["token"]
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _start_turn(device, token2, "stream-turn")
        stream = device.stream_disconnected(
            token2, "network_gap", event_seq=5, observed_ms=5
        )
        self.assertEqual(stream["state"], "error")
        self.assertEqual(stream["failure_code"], "stream_disconnected")
        self.assertEqual(stream["terminal_receipt"]["state"], "interrupted")
        self.assertEqual(stream["terminal_receipt"]["reason"], "network_gap")
        stream_token = stream["token"]
        duplicate_stream = device.stream_disconnected(
            stream_token,
            "network_gap",
            event_seq=6,
            observed_ms=6,
        )
        self.assertTrue(duplicate_stream["duplicate"])
        self.assertIsNone(duplicate_stream["terminal_receipt"])
        recovered2 = device.recover(stream_token, event_seq=7, observed_ms=7)
        self.assertEqual(recovered2["state"], "running")
        _assert_error(
            self,
            "stale_generation",
            lambda: device.device_lost(stream_token),
        )
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["device_lost_events"], 1)
        self.assertEqual(counters["stream_disconnected_events"], 1)
        self.assertEqual(counters["recoveries"], 2)
        self.assertEqual(counters["duplicate_events"], 2)
        device.close(event_seq=8, observed_ms=8)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_format_rejection_safe_disable_and_recovery(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "format-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        try:
            device.format_change(
                token,
                input_format=PcmFormat(sample_rate=48000),
                event_seq=1,
                observed_ms=10,
            )
        except DeviceVoiceError as exc:
            self.assertEqual(exc.code, "format_unsupported")
            transition = exc.transition
            self.assertIsNotNone(transition)
        else:
            self.fail("unsupported format accepted")
        self.assertEqual(transition["state"], "error")
        self.assertEqual(transition["failure_code"], "format_unsupported")
        self.assertEqual(transition["terminal_receipt"]["state"], "interrupted")
        self.assertEqual(transition["terminal_receipt"]["reason"], "format_unsupported")
        self.assertTrue(transition["cleanup"]["session_closed"])
        self.assertEqual(transition["cleanup"]["resources_closed"], {"tts": True, "asr": True})
        error_token = device.token
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(
            self,
            "stale_generation",
            lambda: device.format_change(token),
        )
        recovered = device.recover(error_token, event_seq=2, observed_ms=20)
        self.assertEqual(recovered["state"], "running")
        token2 = recovered["token"]
        _start_turn(device, token2, "format-turn-2")
        changed = device.format_change(
            token2,
            input_format=PcmFormat(sample_rate=16000),
            output_format=PcmFormat(sample_rate=24000),
            route_id="format-route",
            event_seq=3,
            observed_ms=30,
        )
        self.assertEqual(changed["state"], "running")
        self.assertEqual(changed["terminal_receipt"]["state"], "interrupted")
        self.assertEqual(changed["terminal_receipt"]["reason"], "format_change")
        self.assertEqual(changed["token"].route_id, "format-route")
        self.assertGreater(changed["token"].generation, token2.generation)
        self.assertTrue(changed["cleanup"]["session_closed"])
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["format_rejections"], 1)
        self.assertEqual(counters["format_changes"], 1)
        self.assertEqual(counters["cleanup_errors"], 0)
        device.close(event_seq=4, observed_ms=40)

    def test_clock_regression_jump_and_recovery(self) -> None:
        pool = _TransportPool()
        device = pool.device(max_clock_jump_ms=500)
        token = device.start()["token"]
        _start_turn(device, token, "clock-turn-1")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        _assert_error(
            self,
            "invalid_clock",
            lambda: device.advance_output(
                10, token=token, device_clock_ms=20, clock_ms=21
            ),
        )
        _assert_error(
            self,
            "invalid_clock",
            lambda: device.advance_output(10, token=token, device_clock_ms=-1),
        )
        with self.assertRaises(ValueError):
            device.advance_output(-1, token=token)
        try:
            device.advance_output(10, token=token, device_clock_ms=5)
        except DeviceVoiceError as exc:
            self.assertEqual(exc.code, "clock_regression")
            reg = exc.transition
        else:
            self.fail("clock regression accepted")
        self.assertEqual(reg["state"], "error")
        self.assertEqual(reg["failure_code"], "clock_regression")
        self.assertEqual(reg["terminal_receipt"]["state"], "interrupted")
        self.assertEqual(reg["terminal_receipt"]["reason"], "clock_regression")
        self.assertTrue(reg["cleanup"]["session_closed"])
        self.assertEqual(reg["cleanup"]["resources_closed"], {"tts": True, "asr": True})
        error_token = device.token
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        recovered = device.recover(error_token)
        token2 = recovered["token"]
        _start_turn(device, token2, "clock-turn-2")
        _push_odd(device, token2, b"\x00\x00" * 320)
        device.advance_output(10, token=token2, device_clock_ms=10)
        _assert_error(
            self,
            "invalid_clock",
            lambda: device.drain(
                10, token=token2, device_clock_ms=20, clock_ms=21
            ),
        )
        try:
            device.advance_output(10, token=token2, device_clock_ms=1000)
        except DeviceVoiceError as exc:
            self.assertEqual(exc.code, "clock_jump")
            jump = exc.transition
        else:
            self.fail("clock jump accepted")
        self.assertEqual(jump["state"], "error")
        self.assertEqual(jump["failure_code"], "clock_jump")
        self.assertEqual(jump["terminal_receipt"]["state"], "interrupted")
        self.assertEqual(jump["terminal_receipt"]["reason"], "clock_jump")
        self.assertTrue(jump["cleanup"]["session_closed"])
        error_token2 = device.token
        recovered2 = device.recover(error_token2)
        token3 = recovered2["token"]
        # New generation clock starts at zero and accepts a valid tick.
        _start_turn(device, token3, "clock-turn-3")
        _push_odd(device, token3, b"\x00\x00" * 320)
        device.advance_output(10, token=token3, device_clock_ms=10)
        self.assertEqual(device.diagnostics()["clock"]["device_clock_ms"], 10)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.recover(error_token2),
        )
        _assert_error(self, "device_already_running", device.recover)
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["clock_regressions"], 1)
        self.assertEqual(counters["clock_jumps"], 1)
        self.assertEqual(counters["recoveries"], 2)
        self.assertEqual(counters["cleanup_errors"], 0)
        device.close()
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_underlying_fatal_failure_fails_closed_and_recovers(self) -> None:
        from voice_session import VoiceSessionError

        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "fatal-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        # Inject a real V10 fatal fail-closed state in the current session.
        inner = _require_attr(
            _require_attr(device._session, "_session"), "_mark_duplex_failed"
        )
        with self.assertRaises(VoiceSessionError) as injected:
            inner("duplex_test_failure", "injected_fault")
        self.assertEqual(getattr(injected.exception, "code", None), "duplex_test_failure")
        with self.assertRaises(DeviceVoiceError) as ctx:
            device.advance_output(10, token=token, device_clock_ms=20)
        self.assertEqual(ctx.exception.code, "duplex_test_failure")
        transition = ctx.exception.transition
        self.assertIsNotNone(transition)
        self.assertEqual(transition["state"], "error")
        self.assertEqual(transition["failure_code"], "duplex_test_failure")
        receipts = device.diagnostics()["terminal_receipts"]
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["terminal"], True)
        self.assertEqual(receipts[0]["state"], "cancelled")
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"], 1
        )
        self.assertTrue(transition["cleanup"]["session_closed"])
        self.assertTrue(transition["cleanup"]["lip_zero"])
        self.assertEqual(
            transition["cleanup"]["resources_closed"],
            {"tts": True, "asr": True},
        )
        self.assertEqual(device.state, "error")
        self.assertIsNone(device.active_playback_handle)
        self.assertTrue(pool.tts[0].closed)
        self.assertTrue(pool.asr[0].closed)
        error_token = device.token
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        _assert_error(self, "recovery_required", device.start)
        recovered = device.recover(error_token)
        self.assertEqual(recovered["state"], "running")
        self.assertGreater(
            recovered["token"].generation, error_token.generation
        )
        self.assertEqual(device.diagnostics()["counters"]["cleanup_errors"], 0)
        device.close()

    def test_revoke_and_close_block_old_resume_and_are_idempotent(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "revoke-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        interrupt = device.system_interrupt_start(
            token, event_seq=1, observed_ms=1
        )
        interrupt_token = interrupt["token"]
        revoked = device.revoke("consent_removed", event_seq=2, observed_ms=2)
        self.assertEqual(revoked["state"], "revoked")
        self.assertTrue(device.revoked)
        self.assertFalse(device.closed)
        self.assertTrue(revoked["cleanup"]["session_closed"] or revoked["cleanup"].get("no_active_session"))
        duplicate_revoke = device.revoke("consent_removed", event_seq=3, observed_ms=3)
        self.assertTrue(duplicate_revoke["duplicate"])
        _assert_error(
            self,
            "revoked",
            lambda: device.system_interrupt_end(interrupt_token),
        )
        _assert_error(
            self,
            "revoked",
            lambda: device.recover(interrupt_token),
        )
        _assert_error(self, "revoked", device.start)
        self.assertEqual(device.state, "revoked")
        _assert_error(
            self,
            "revoked",
            lambda: device.push_input(b"\x00\x00", token=interrupt_token),
        )
        closed = device.close(event_seq=4, observed_ms=4)
        self.assertEqual(closed["state"], "closed")
        self.assertTrue(device.closed)
        duplicate_close = device.close()
        self.assertTrue(duplicate_close["duplicate"])
        _assert_error(
            self,
            "closed",
            lambda: device.system_interrupt_end(interrupt_token),
        )
        _assert_error(
            self,
            "closed",
            lambda: device.revoke("again"),
        )
        _assert_error(self, "closed", device.start)
        self.assertFalse(device.revoked is False)
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["revokes"], 1)
        self.assertEqual(counters["closes"], 1)
        self.assertEqual(counters["cleanup_errors"], 0)
        self.assertEqual(device.diagnostics()["histories"]["transition_history"], 6)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_revoke_and_close_while_active_stop_once_and_cleanup(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        handle = _start_turn(device, token, "active-revoke")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        self.assertIsNotNone(device.active_playback_handle)
        revoked = device.revoke("consent_removed")
        self.assertEqual(revoked["state"], "revoked")
        self.assertTrue(revoked["cleanup"]["session_closed"])
        self.assertTrue(revoked["cleanup"]["lip_zero"])
        self.assertEqual(revoked["cleanup"]["current_mouth"], 0.0)
        self.assertEqual(
            revoked["cleanup"]["resources_closed"], {"tts": True, "asr": True}
        )
        self.assertEqual(revoked["terminal_receipt"]["state"], "cancelled")
        self.assertEqual(revoked["terminal_receipt"]["reason"], "consent_removed")
        self.assertEqual(revoked["terminal_receipt"]["generation"], token.generation)
        self.assertTrue(revoked["terminal_receipt"]["terminal"])
        _assert_error(
            self,
            "revoked",
            lambda: device.append_text_segment("x", "x", handle=handle),
        )
        _assert_error(
            self,
            "revoked",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.current_mouth, 0.0)
        self.assertEqual(device.buffered_samples, 0)
        closed = device.close()
        self.assertEqual(closed["state"], "closed")
        self.assertIsNone(closed["terminal_receipt"])
        self.assertTrue(device.closed)

        # Closing directly during active playback also yields one cancelled
        # terminal receipt and closes all caller resources.
        pool2 = _TransportPool()
        device2 = pool2.device()
        token2 = device2.start()["token"]
        _start_turn(device2, token2, "active-close")
        _push_odd(device2, token2, b"\x00\x02" * 320 + b"\xEE")
        device2.advance_output(10, token=token2, device_clock_ms=10)
        closed2 = device2.close()
        self.assertEqual(closed2["state"], "closed")
        self.assertEqual(closed2["terminal_receipt"]["state"], "cancelled")
        self.assertEqual(closed2["terminal_receipt"]["reason"], "device_closed")
        self.assertEqual(closed2["terminal_receipt"]["generation"], token2.generation)
        self.assertTrue(closed2["cleanup"]["session_closed"])
        self.assertTrue(closed2["cleanup"]["lip_zero"])
        self.assertGreaterEqual(
            closed2["cleanup"]["buffer"]["input_accounting"][
                "dropped_incomplete_bytes_total"
            ],
            1,
        )
        duplicate = device2.close()
        self.assertTrue(duplicate["duplicate"])
        self.assertIsNone(duplicate["terminal_receipt"])
        self.assertTrue(device2.closed)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))
        self.assertTrue(all(t.closed for t in pool2.tts))
        self.assertTrue(all(t.closed for t in pool2.asr))

    def test_route_switch_during_system_interrupt_keeps_hold(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "held-turn")
        started = device.system_interrupt_start(
            token, event_seq=1, observed_ms=10
        )
        held_token = started["token"]
        switched = device.switch_route(
            "route-held",
            held_token,
            input_format=PcmFormat(sample_rate=16000),
            event_seq=2,
            observed_ms=20,
        )
        self.assertEqual(switched["state"], "interrupted")
        self.assertEqual(switched["token"].route_id, "route-held")
        self.assertGreater(
            switched["token"].generation, held_token.generation
        )
        new_held = switched["token"]
        _assert_error(
            self,
            "stale_generation",
            lambda: device.system_interrupt_end(held_token),
        )
        _assert_error(
            self,
            "device_interrupted",
            lambda: device.push_input(b"\x00\x00", token=new_held),
        )
        resumed = device.system_interrupt_end(
            new_held, event_seq=3, observed_ms=30
        )
        self.assertEqual(resumed["state"], "running")
        self.assertEqual(resumed["token"].route_id, "route-held")
        self.assertEqual(device.route_id, "route-held")
        self.assertGreater(
            resumed["token"].generation, new_held.generation
        )
        device.close(event_seq=4, observed_ms=40)


    def test_interrupt_hold_blocks_loss_format_and_recovery_bypass(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "held-active")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        held = device.system_interrupt_start(
            token, event_seq=1, observed_ms=10
        )
        hold_token = held["token"]
        self.assertEqual(device.state, "interrupted")
        receipts_before = device.diagnostics()["counters"][
            "terminal_receipts_total"
        ]
        # Stacked loss during interrupt stays held; no error state yet.
        lost = device.device_lost(
            hold_token, event_seq=2, observed_ms=20
        )
        self.assertEqual(lost["state"], "interrupted")
        self.assertEqual(lost["token"], hold_token)
        self.assertEqual(lost["failure_code"], "device_lost")
        self.assertTrue(lost["cleanup"]["interrupt_held"])
        self.assertEqual(
            lost["cleanup"]["interrupt_loss_code"], "device_lost"
        )
        duplicate_lost = device.device_lost(
            hold_token, event_seq=3, observed_ms=30
        )
        self.assertTrue(duplicate_lost["duplicate"])
        self.assertEqual(duplicate_lost["state"], "interrupted")
        self.assertEqual(duplicate_lost["token"], hold_token)
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.token, hold_token)
        self.assertIsNone(device.failure_code)
        self.assertTrue(device.diagnostics()["interrupt_held"])
        self.assertEqual(
            device.diagnostics()["interrupt_loss_code"], "device_lost"
        )
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"],
            receipts_before,
        )
        # recover/reconnect/format_change cannot bypass interrupt.
        _assert_error(
            self, "device_interrupted", lambda: device.recover(hold_token)
        )
        _assert_error(
            self, "device_interrupted", lambda: device.reconnect(hold_token)
        )
        _assert_error(
            self,
            "device_interrupted",
            lambda: device.format_change(hold_token),
        )
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.token, hold_token)
        # Invalid/unsupported format during hold is rejected without leaving
        # interrupt, without rotating the token, and without consuming seq.
        with self.assertRaises(DeviceVoiceError) as bad_fmt:
            device.switch_route(
                "route-bad",
                hold_token,
                input_format=PcmFormat(sample_rate=48000),
                event_seq=4,
                observed_ms=40,
            )
        self.assertEqual(bad_fmt.exception.code, "format_unsupported")
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.token, hold_token)
        self.assertEqual(device.route_id, "default")
        self.assertEqual(device.failure_code, None)
        # Reuse seq=4 for a valid route update during interrupt.
        updated = device.switch_route(
            "route-held", hold_token, event_seq=4, observed_ms=40
        )
        route_token = updated["token"]
        self.assertEqual(updated["state"], "interrupted")
        self.assertEqual(route_token.route_id, "route-held")
        self.assertGreater(route_token.generation, hold_token.generation)
        self.assertTrue(updated["cleanup"]["route_updated_while_interrupted"])
        self.assertTrue(device.diagnostics()["interrupt_held"])
        self.assertEqual(
            device.diagnostics()["interrupt_loss_code"], "device_lost"
        )
        # Explicit interrupt end releases hold to error (loss must be
        # recovered explicitly; no automatic session resurrection).
        released = device.system_interrupt_end(
            route_token,
            route_id="route-final",
            event_seq=5,
            observed_ms=50,
        )
        self.assertEqual(released["state"], "error")
        self.assertEqual(released["failure_code"], "device_lost")
        self.assertIsNone(released["terminal_receipt"])
        self.assertTrue(released["cleanup"]["interrupt_released_to_error"])
        self.assertTrue(released["cleanup"]["requires_recovery"])
        self.assertEqual(
            released["cleanup"]["interrupt_loss_code"], "device_lost"
        )
        error_token = released["token"]
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "device_lost")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(device.diagnostics()["counters"]["session_creations"], 1)
        self.assertEqual(device.diagnostics()["counters"]["session_closures"], 1)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=route_token),
        )
        # Explicit recover after ending interrupt creates a fresh empty gen.
        recovered = device.recover(
            error_token, event_seq=6, observed_ms=60
        )
        self.assertEqual(recovered["state"], "running")
        self.assertEqual(recovered["token"].route_id, "route-final")
        self.assertIsNone(device.active_playback_handle)
        self.assertEqual(
            device.diagnostics()["counters"]["session_creations"], 2
        )
        counters = device.diagnostics()["counters"]
        self.assertEqual(counters["device_lost_events"], 1)
        self.assertEqual(counters["duplicate_events"], 1)
        self.assertEqual(counters["format_rejections"], 1)
        self.assertEqual(counters["interrupt_starts"], 1)
        self.assertEqual(counters["interrupt_ends"], 1)
        device.close(event_seq=7, observed_ms=70)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_normal_interrupt_end_resumes_without_loss(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        _start_turn(device, token, "normal-held")
        _push_odd(device, token, b"\x00\x00" * 320)
        device.advance_output(10, token=token, device_clock_ms=10)
        held = device.system_interrupt_start(
            token, event_seq=1, observed_ms=10
        )
        hold_token = held["token"]
        with self.assertRaises(DeviceVoiceError) as fmt_ctx:
            device.system_interrupt_end(
                hold_token,
                input_format=PcmFormat(sample_rate=48000),
                event_seq=2,
                observed_ms=20,
            )
        self.assertEqual(fmt_ctx.exception.code, "format_unsupported")
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.token, hold_token)
        resumed = device.system_interrupt_end(
            hold_token,
            route_id="route-resumed",
            event_seq=2,
            observed_ms=20,
        )
        self.assertEqual(resumed["state"], "running")
        self.assertEqual(resumed["token"].route_id, "route-resumed")
        self.assertTrue(resumed["cleanup"]["resumed_from_interrupt"])
        self.assertIsNone(device.active_playback_handle)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.system_interrupt_end(hold_token),
        )
        device.close(event_seq=3, observed_ms=30)

    def test_argument_and_envelope_validation_preserves_state_and_seq(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        token2 = device.switch_route(
            "r-1", token, event_seq=1, observed_ms=10
        )["token"]
        # Invalid route_id on format_change does not consume seq/state.
        with self.assertRaises(ValueError):
            device.format_change(
                token2, route_id="", event_seq=2, observed_ms=20
            )
        self.assertEqual(device.token, token2)
        self.assertEqual(device.route_id, "r-1")
        token3 = device.format_change(
            token2, route_id="r-format", event_seq=2, observed_ms=20
        )["token"]
        self.assertEqual(token3.route_id, "r-format")
        # Invalid route_id on recover does not consume seq/stopped state.
        stopped = device.stop(token3, event_seq=3, observed_ms=30)
        stopped_token = stopped["token"]
        with self.assertRaises(ValueError):
            device.recover(
                stopped_token,
                route_id="",
                event_seq=4,
                observed_ms=40,
            )
        self.assertEqual(device.state, "stopped")
        self.assertEqual(device.token, stopped_token)
        recovered = device.recover(
            stopped_token,
            route_id="r-recover",
            event_seq=4,
            observed_ms=40,
        )
        token4 = recovered["token"]
        self.assertEqual(token4.route_id, "r-recover")
        # Invalid route_id on reconnect does not consume seq/state.
        with self.assertRaises(ValueError):
            device.reconnect(
                token4, route_id="", event_seq=5, observed_ms=50
            )
        self.assertEqual(device.token, token4)
        token5 = device.reconnect(
            token4, route_id="r-reconnect", event_seq=5, observed_ms=50
        )["token"]
        self.assertEqual(token5.route_id, "r-reconnect")
        # Invalid route_id on system_interrupt_end does not consume seq/state.
        held = device.system_interrupt_start(
            token5, event_seq=6, observed_ms=60
        )
        hold_token = held["token"]
        with self.assertRaises(ValueError):
            device.system_interrupt_end(
                hold_token,
                route_id="",
                event_seq=7,
                observed_ms=70,
            )
        self.assertEqual(device.state, "interrupted")
        self.assertEqual(device.token, hold_token)
        token6 = device.system_interrupt_end(
            hold_token,
            route_id="r-end",
            event_seq=7,
            observed_ms=70,
        )["token"]
        self.assertEqual(token6.route_id, "r-end")
        # Invalid format type does not consume seq/state.
        with self.assertRaises(TypeError):
            device.switch_route(
                "r-type",
                token6,
                input_format="not-format",  # type: ignore[arg-type]
                event_seq=8,
                observed_ms=80,
            )
        self.assertEqual(device.token, token6)
        token7 = device.switch_route(
            "r-valid", token6, event_seq=8, observed_ms=80
        )["token"]
        self.assertEqual(token7.route_id, "r-valid")
        # Invalid envelopes reject without consuming seq/state.
        for expected_code, kwargs in (
            ("duplicate_event", {"event_seq": 8, "observed_ms": 80}),
            ("out_of_order_event", {"event_seq": 7, "observed_ms": 80}),
            (
                "stale_generation",
                {
                    "event_seq": 9,
                    "observed_ms": 90,
                    "lifecycle_generation": 999,
                },
            ),
            (
                "foreign_device",
                {
                    "event_seq": 9,
                    "observed_ms": 90,
                    "device_id": "other-device",
                },
            ),
            ("invalid_event_seq", {"event_seq": -1, "observed_ms": 90}),
            ("invalid_observed_ms", {"event_seq": 9, "observed_ms": -1}),
            ("out_of_order_event", {"event_seq": 9, "observed_ms": 5}),
        ):
            with self.subTest(expected_code=expected_code, kwargs=kwargs):
                with self.assertRaises(DeviceVoiceError) as ctx:
                    device.reconnect(token7, **kwargs)
                self.assertEqual(ctx.exception.code, expected_code)
                self.assertEqual(device.state, "running")
                self.assertEqual(device.token, token7)
        self.assertEqual(device.diagnostics()["clock"]["last_event_seq"], 8)
        self.assertEqual(
            device.diagnostics()["clock"]["last_event_observed_ms"], 80
        )
        # Reusing seq=9/observed=95 proves rejected envelopes did not consume.
        token8 = device.reconnect(
            token7, event_seq=9, observed_ms=95
        )["token"]
        self.assertEqual(device.diagnostics()["clock"]["last_event_seq"], 9)
        # Unsupported format in error/stopped recover preserves state/seq/token.
        lost = device.device_lost(
            token8, event_seq=10, observed_ms=100
        )
        error_token = lost["token"]
        with self.assertRaises(DeviceVoiceError) as recover_fmt:
            device.recover(
                error_token,
                input_format=PcmFormat(sample_rate=48000),
                event_seq=11,
                observed_ms=110,
            )
        self.assertEqual(recover_fmt.exception.code, "format_unsupported")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.token, error_token)
        self.assertEqual(device.failure_code, "device_lost")
        self.assertEqual(device.diagnostics()["clock"]["last_event_seq"], 10)
        recovered2 = device.recover(
            error_token, event_seq=11, observed_ms=110
        )
        self.assertEqual(recovered2["state"], "running")
        self.assertEqual(device.diagnostics()["clock"]["last_event_seq"], 11)
        device.close(event_seq=12, observed_ms=120)

    def test_delayed_interrupt_and_cancel_handle_exact_match(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        handle_a = _start_turn(device, token, "same-business-id")
        self.assertTrue(
            device.cancel_playback(
                token, "cancel-a", handle=handle_a
            )
        )
        handle_b = _start_turn(device, token, "same-business-id")
        receipts_before = device.diagnostics()["counters"][
            "terminal_receipts_total"
        ]
        stale_before = device.diagnostics()["counters"][
            "stale_handle_rejections"
        ]
        # Old playback control with same device generation + same turn_id
        # must not touch the newer playback.
        self.assertFalse(
            device.interrupt_playback(
                token, "late-interrupt", handle=handle_a
            )
        )
        self.assertFalse(
            device.cancel_playback(
                token, "late-cancel", handle=handle_a
            )
        )
        self.assertEqual(device.active_playback_handle, handle_b)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"],
            receipts_before,
        )
        self.assertEqual(
            device.diagnostics()["counters"]["stale_handle_rejections"],
            stale_before + 2,
        )
        # Exact current handle matches and stops only that playback.
        self.assertTrue(
            device.cancel_playback(
                token, "exact-cancel-b", handle=handle_b
            )
        )
        self.assertIsNone(device.active_playback_handle)
        handle_c = _start_turn(device, token, "same-business-id")
        # No-handle explicit current-turn semantics still interrupts current.
        self.assertTrue(
            device.interrupt_playback(token, "current-turn-interrupt")
        )
        self.assertIsNone(device.active_playback_handle)
        handle_d = _start_turn(device, token, "same-business-id")
        self.assertTrue(
            device.cancel_playback(token, "current-turn-cancel")
        )
        self.assertIsNone(device.active_playback_handle)
        handle_e = _start_turn(device, token, "same-business-id")
        switched = device.switch_route("r-late", token)
        token2 = switched["token"]
        self.assertEqual(
            switched["terminal_receipt"]["state"], "interrupted"
        )
        handle_f = _start_turn(device, token2, "same-business-id")
        receipts_before2 = device.diagnostics()["counters"][
            "terminal_receipts_total"
        ]
        # Old-generation delayed handle also returns False without harm.
        self.assertFalse(
            device.cancel_playback(
                token2, "old-gen-late", handle=handle_e
            )
        )
        self.assertEqual(device.active_playback_handle, handle_f)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"],
            receipts_before2,
        )
        self.assertTrue(
            device.interrupt_playback(
                token2, "exact-f", handle=handle_f
            )
        )
        receipts = device.diagnostics()["terminal_receipts"]
        reasons = [
            (item["turn_id"], item["state"], item["reason"])
            for item in receipts
        ]
        self.assertIn(
            ("same-business-id", "cancelled", "cancel-a"), reasons
        )
        self.assertIn(
            ("same-business-id", "cancelled", "exact-cancel-b"), reasons
        )
        self.assertIn(
            ("same-business-id", "interrupted", "current-turn-interrupt"),
            reasons,
        )
        self.assertIn(
            ("same-business-id", "cancelled", "current-turn-cancel"),
            reasons,
        )
        self.assertIn(("same-business-id", "interrupted", "exact-f"), reasons)
        # Foreign/invalid handles still raise ownership/type errors.
        other_pool = _TransportPool()
        other = other_pool.device(device_id="other-device")
        other_token = other.start()["token"]
        other_handle = _start_turn(other, other_token, "same-business-id")
        _assert_error(
            self,
            "foreign_playback_handle",
            lambda: device.interrupt_playback(
                token2, handle=other_handle
            ),
        )
        _assert_error(
            self,
            "invalid_playback_handle",
            lambda: device.cancel_playback(
                token2, handle="not-handle"  # type: ignore[arg-type]
            ),
        )
        other.close()
        device.close()

    def test_token_and_handle_require_original_process_identity(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        handle = _start_turn(device, token, "same-business-id")
        self.assertIsInstance(handle.token, DeviceToken)
        self.assertIs(handle.token, token)

        # Reconstructed same-value token is not a valid capability.
        same_token = dataclasses.replace(token)
        self.assertEqual(same_token, token)
        self.assertIsNot(same_token, token)
        for action in (
            lambda: device.push_input(b"\x00\x00", token=same_token),
            lambda: device.advance_output(10, token=same_token),
            lambda: device.switch_route("r-forged", same_token),
            lambda: device.stop(same_token),
            lambda: device.system_interrupt_start(same_token),
            lambda: device.device_lost(same_token),
            lambda: device.stream_disconnected(same_token),
            lambda: device.format_change(same_token),
            lambda: device.recover(same_token),
            lambda: device.start_text_turn("forged", token=same_token),
        ):
            _assert_error(self, "stale_generation", action)
        self.assertEqual(device.state, "running")
        self.assertEqual(device.token, token)
        self.assertIs(device.token, token)
        self.assertIs(device.active_playback_handle, handle)

        # Reconstructed same-value handle is rejected for exact playback
        # mutation and does not steer delayed controls.
        same_handle = DevicePlaybackHandle(
            token=token,
            playback_id=handle.playback_id,
            turn_id=handle.turn_id,
        )
        self.assertEqual(same_handle, handle)
        self.assertIsNot(same_handle, handle)
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.append_text_segment("X", "x", handle=same_handle),
        )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=same_handle),
        )
        receipts_before = device.diagnostics()["counters"][
            "terminal_receipts_total"
        ]
        stale_handles_before = device.diagnostics()["counters"][
            "stale_handle_rejections"
        ]
        self.assertFalse(
            device.interrupt_playback(token, handle=same_handle)
        )
        self.assertFalse(
            device.cancel_playback(token, handle=same_handle)
        )
        self.assertIs(device.active_playback_handle, handle)
        self.assertEqual(
            device.diagnostics()["counters"]["terminal_receipts_total"],
            receipts_before,
        )
        self.assertGreater(
            device.diagnostics()["counters"]["stale_handle_rejections"],
            stale_handles_before,
        )

        # Invalid handle.token values raise stable DeviceVoiceError, never
        # AttributeError, on all handle entries including delayed controls.
        for bad_token in ("bad-token", None, 123, object()):
            bad_handle = DevicePlaybackHandle(
                token=bad_token,  # type: ignore[arg-type]
                playback_id=1,
                turn_id="bad",
            )
            for name, action in (
                (
                    "append",
                    lambda h=bad_handle: device.append_text_segment(
                        "X", "x", handle=h
                    ),
                ),
                (
                    "end",
                    lambda h=bad_handle: device.end_text_input(handle=h),
                ),
                (
                    "interrupt",
                    lambda h=bad_handle: device.interrupt_playback(
                        token, handle=h
                    ),
                ),
                (
                    "cancel",
                    lambda h=bad_handle: device.cancel_playback(
                        token, handle=h
                    ),
                ),
            ):
                with self.subTest(name=name, bad_token=bad_token):
                    with self.assertRaises(DeviceVoiceError) as bad_ctx:
                        action()
                    self.assertEqual(
                        bad_ctx.exception.code, "invalid_playback_handle"
                    )
        self.assertEqual(device.state, "running")
        self.assertIs(device.active_playback_handle, handle)

        # Old-generation token forged to the predicted new generation's
        # fields is still rejected; only the original issued token works.
        switched = device.switch_route("r-next", token)
        token2 = switched["token"]
        self.assertIsNot(token2, token)
        old_handle = handle
        forged_next = dataclasses.replace(
            token,
            owner_id=token2.owner_id,
            device_id=token2.device_id,
            session_id=token2.session_id,
            route_id=token2.route_id,
            generation=token2.generation,
            state=token2.state,
        )
        self.assertEqual(forged_next, token2)
        self.assertIsNot(forged_next, token2)
        for bad_token in (token, forged_next):
            _assert_error(
                self,
                "stale_generation",
                lambda t=bad_token: device.push_input(
                    b"\x00\x00", token=t
                ),
            )
            _assert_error(
                self,
                "stale_generation",
                lambda t=bad_token: device.switch_route("r-stale", t),
            )
            _assert_error(
                self,
                "stale_generation",
                lambda t=bad_token: device.stop(t),
            )
            _assert_error(
                self,
                "stale_generation",
                lambda t=bad_token: device.system_interrupt_start(t),
            )
        _assert_error(
            self,
            "stale_playback_handle",
            lambda: device.end_text_input(handle=old_handle),
        )
        self.assertFalse(
            device.interrupt_playback(token2, handle=old_handle)
        )
        self.assertEqual(device.state, "running")
        self.assertIs(device.token, token2)
        # Current original token/session works normally after rejections.
        handle2 = _start_turn(device, token2, "same-business-id")
        self.assertIs(handle2.token, token2)
        _push_odd(device, token2, b"\x00\x00" * 320)
        device.advance_output(10, token=token2, device_clock_ms=10)
        self.assertTrue(
            device.interrupt_playback(
                token2, "current-after-forged", handle=handle2
            )
        )
        handle3 = device.start_text_turn(
            "after-forged", token=token2
        )
        device.append_text_segment("OK", "ok", handle=handle3)
        device.end_text_input(handle=handle3)

        # Same-value forged error token cannot recover; original token can.
        lost = device.device_lost(token2)
        error_token = lost["token"]
        forged_error = dataclasses.replace(error_token)
        self.assertEqual(forged_error, error_token)
        _assert_error(
            self,
            "stale_generation",
            lambda: device.recover(forged_error),
        )
        self.assertEqual(device.state, "error")
        self.assertIs(device.token, error_token)
        recovered = device.recover(error_token)
        self.assertEqual(recovered["state"], "running")
        self.assertIs(device.token, recovered["token"])

        # Cross-session ownership semantics remain unchanged for forged
        # foreign tokens/handles.
        other_pool = _TransportPool()
        other = other_pool.device(device_id="other-device")
        other_token = other.start()["token"]
        forged_foreign_token = dataclasses.replace(
            other_token, owner_id=recovered["token"].owner_id
        )
        _assert_error(
            self,
            "foreign_token",
            lambda: device.push_input(
                b"\x00\x00", token=other_token
            ),
        )
        _assert_error(
            self,
            "foreign_token",
            lambda: device.push_input(
                b"\x00\x00", token=forged_foreign_token
            ),
        )
        other_handle = _start_turn(other, other_token, "other")
        _assert_error(
            self,
            "foreign_playback_handle",
            lambda: device.append_text_segment(
                "x", "x", handle=other_handle
            ),
        )
        _assert_error(
            self,
            "foreign_playback_handle",
            lambda: device.interrupt_playback(
                recovered["token"], handle=other_handle
            ),
        )
        other.close()
        device.close()

    def test_format_change_only_running_and_close_disables_voice(self) -> None:
        pool = _TransportPool()
        device = pool.device()
        token = device.start()["token"]
        self.assertTrue(device.voice_enabled)

        # Stopped state must not revive via format_change; explicit start or
        # recover is required.
        stopped = device.stop(token)
        stopped_token = stopped["token"]
        creations_before = device.diagnostics()["counters"][
            "session_creations"
        ]
        for kwargs in ({}, {"input_format": PcmFormat(sample_rate=48000)}):
            with self.subTest(state="stopped", kwargs=kwargs):
                with self.assertRaises(DeviceVoiceError) as ctx:
                    device.format_change(stopped_token, **kwargs)
                self.assertEqual(ctx.exception.code, "device_not_running")
                self.assertEqual(device.state, "stopped")
                self.assertIs(device.token, stopped_token)
                self.assertFalse(
                    device.diagnostics()["active_session"]
                )
                self.assertEqual(
                    device.diagnostics()["counters"]["session_creations"],
                    creations_before,
                )
        recovered = device.recover(stopped_token)
        token2 = recovered["token"]
        self.assertEqual(recovered["state"], "running")

        # Error state (lost device requiring explicit recovery) must not
        # revive via format_change, and rejection must not consume seq.
        lost = device.device_lost(token2, event_seq=1, observed_ms=10)
        error_token = lost["token"]
        creations_after_lost = device.diagnostics()["counters"][
            "session_creations"
        ]
        with self.assertRaises(DeviceVoiceError) as lost_ctx:
            device.format_change(
                error_token, event_seq=2, observed_ms=20
            )
        self.assertEqual(lost_ctx.exception.code, "device_not_running")
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "device_lost")
        self.assertIs(device.token, error_token)
        self.assertFalse(device.diagnostics()["active_session"])
        self.assertEqual(
            device.diagnostics()["counters"]["session_creations"],
            creations_after_lost,
        )
        self.assertEqual(device.diagnostics()["clock"]["last_event_seq"], 1)
        recovered2 = device.recover(
            error_token, event_seq=2, observed_ms=20
        )
        token3 = recovered2["token"]
        self.assertEqual(recovered2["state"], "running")

        # Running format_change still succeeds and rebuilds normally.
        changed = device.format_change(
            token3,
            route_id="r-format-running",
            event_seq=3,
            observed_ms=30,
        )
        token4 = changed["token"]
        self.assertEqual(changed["state"], "running")
        self.assertEqual(token4.route_id, "r-format-running")
        self.assertTrue(changed["cleanup_ok"])

        # Closed device must not report voice capability available.
        self.assertTrue(device.voice_enabled)
        device.set_voice_enabled(True, token=token4)
        self.assertTrue(device.voice_enabled)
        closed = device.close(event_seq=4, observed_ms=40)
        self.assertEqual(closed["state"], "closed")
        self.assertTrue(device.closed)
        self.assertFalse(device.voice_enabled)
        diag = device.diagnostics()
        self.assertEqual(diag["state"], "closed")
        self.assertFalse(diag["voice_enabled"])
        self.assertIsNone(diag["current_session"])
        self.assertFalse(diag["active_session"])
        _assert_error(
            self,
            "closed",
            lambda: device.set_voice_enabled(True, token=token4),
        )


class DeviceReentrancyAndIsolationTests(unittest.TestCase):
    def test_factory_and_transport_reentry_rejected_and_guard_released(self) -> None:
        holder: Dict[str, object] = {}
        codes: List[Tuple[str, str]] = []
        seen: List[Tuple[str, str]] = []

        def tts_factory() -> object:
            device = holder.get("device")
            if device is not None and not holder.get("entered"):
                holder["entered"] = True
                for name, action in (
                    ("close", device.close),
                    ("start", device.start),
                    ("revoke", lambda: device.revoke("factory")),
                    ("recover", device.recover),
                ):
                    try:
                        action()
                    except DeviceVoiceError as exc:
                        codes.append((name, exc.code))
                diag = device.diagnostics()
                seen.append((diag["schema"], device.state))
            return BoundedSyntheticTransport(chunk_ms=10, segment_ms=200)

        def asr_factory() -> object:
            return BoundedNullAsrTransport()

        device = DeviceVoiceSession(
            device_id="v13-factory-reentry",
            tts_transport_factory=tts_factory,
            asr_transport_factory=asr_factory,
            session_options=_options(),
        )
        holder["device"] = device
        token = device.start()["token"]
        self.assertEqual(device.state, "running")
        self.assertEqual(
            codes,
            [
                ("close", "callback_reentrant"),
                ("start", "callback_reentrant"),
                ("revoke", "callback_reentrant"),
                ("recover", "callback_reentrant"),
            ],
        )
        self.assertEqual(
            seen,
            [("v13.device-voice.diagnostics.v1", "initialized")],
        )
        self.assertGreaterEqual(
            device.diagnostics()["counters"][
                "callback_reentrant_rejections"
            ],
            4,
        )
        self.assertEqual(device.token, token)
        device.close()
        self.assertTrue(device.closed)
        self.assertEqual(device.state, "closed")

        # Uncaught factory reentry fails the build cleanly and releases guard.
        holder2: Dict[str, object] = {}

        def bad_tts_factory() -> object:
            target = holder2.get("device")
            if target is not None:
                target.close()
            return BoundedSyntheticTransport(chunk_ms=10, segment_ms=200)

        bad_device = DeviceVoiceSession(
            device_id="v13-factory-reentry-uncaught",
            tts_transport_factory=bad_tts_factory,
            asr_transport_factory=asr_factory,
            session_options=_options(),
        )
        holder2["device"] = bad_device
        with self.assertRaises(DeviceVoiceError) as bad_ctx:
            bad_device.start()
        self.assertEqual(bad_ctx.exception.code, "callback_reentrant")
        self.assertEqual(bad_device.state, "error")
        self.assertEqual(bad_device.failure_code, "callback_reentrant")
        self.assertFalse(bad_device.diagnostics()["active_session"])
        self.assertGreaterEqual(
            bad_device.diagnostics()["counters"][
                "callback_reentrant_rejections"
            ],
            1,
        )
        closed = bad_device.close()
        self.assertEqual(closed["state"], "closed")
        self.assertTrue(bad_device.closed)

        # Transport poll/stop/close callbacks also run under the outer guard.
        holder3: Dict[str, object] = {}
        hook_codes: List[Tuple[str, str]] = []
        hook_reads: List[str] = []

        def transport_hook() -> None:
            target = holder3.get("device")
            if target is None:
                return
            for name, action in (
                ("close", target.close),
                ("revoke", lambda: target.revoke("transport")),
                ("reconnect", lambda: target.reconnect(target.token)),
                ("start", target.start),
            ):
                try:
                    action()
                except DeviceVoiceError as exc:
                    hook_codes.append((name, exc.code))
            diag = target.diagnostics()
            hook_reads.append(diag["schema"])
            hook_reads.append(target.state)

        def hook_tts_factory() -> object:
            return _HookSyntheticTransport(
                chunk_ms=10,
                segment_ms=200,
                hooks={
                    "poll": transport_hook,
                    "stop": transport_hook,
                    "close": transport_hook,
                },
            )

        hooked = DeviceVoiceSession(
            device_id="v13-transport-reentry",
            tts_transport_factory=hook_tts_factory,
            asr_transport_factory=asr_factory,
            session_options=_options(),
        )
        holder3["device"] = hooked
        hooked_token = hooked.start()["token"]
        handle = _start_turn(hooked, hooked_token, "hook-turn")
        _push_odd(hooked, hooked_token, b"\x00\x00" * 320)
        hooked.advance_output(10, token=hooked_token, device_clock_ms=10)
        self.assertEqual(hooked.state, "running")
        self.assertEqual(hooked.token, hooked_token)
        self.assertIsNotNone(hooked.active_playback_handle)
        self.assertTrue(hook_codes)
        self.assertEqual(
            {code for _, code in hook_codes}, {"callback_reentrant"}
        )
        self.assertIn("v13.device-voice.diagnostics.v1", hook_reads)
        self.assertIn("running", hook_reads)
        self.assertGreaterEqual(
            hooked.diagnostics()["counters"][
                "callback_reentrant_rejections"
            ],
            len(hook_codes),
        )
        stopped = hooked.stop(hooked_token)
        self.assertEqual(stopped["state"], "stopped")
        self.assertTrue(stopped["cleanup_ok"])
        self.assertTrue(stopped["cleanup"]["cleanup_ok"])
        self.assertEqual(stopped["cleanup"]["close_errors"], 0)
        self.assertIsNone(hooked.active_playback_handle)
        self.assertEqual(hooked.state, "stopped")
        self.assertIsNotNone(handle)
        # Guard is released after cleanup failure/rejection paths too.
        hooked.close()
        self.assertTrue(hooked.closed)

    def test_transport_close_failure_reported_not_silent_success(self) -> None:
        created: Dict[str, List[object]] = {"tts": [], "asr": []}

        def tts_factory() -> object:
            if not created["tts"]:
                transport = _CloseFailingTransport(
                    chunk_ms=10, segment_ms=200
                )
            else:
                transport = BoundedSyntheticTransport(
                    chunk_ms=10, segment_ms=200
                )
            created["tts"].append(transport)
            return transport

        def asr_factory() -> object:
            transport = BoundedNullAsrTransport()
            created["asr"].append(transport)
            return transport

        device = DeviceVoiceSession(
            device_id="v13-cleanup-failure",
            tts_transport_factory=tts_factory,
            asr_transport_factory=asr_factory,
            session_options=_options(),
        )
        token = device.start()["token"]
        _start_turn(device, token, "cleanup-turn")
        with self.assertRaises(DeviceVoiceError) as switch_ctx:
            device.switch_route("r-after-failure", token)
        self.assertEqual(switch_ctx.exception.code, "cleanup_failed")
        transition = switch_ctx.exception.transition
        self.assertIsNotNone(transition)
        self.assertEqual(transition["state"], "error")
        self.assertEqual(transition["failure_code"], "cleanup_failed")
        self.assertFalse(transition["cleanup_ok"])
        self.assertTrue(transition["cleanup_failed"])
        self.assertGreaterEqual(transition["cleanup"]["close_errors"], 1)
        self.assertFalse(transition["cleanup"]["cleanup_ok"])
        self.assertTrue(transition["cleanup"]["cleanup_failed"])
        self.assertIsNotNone(transition["terminal_receipt"])
        self.assertEqual(device.state, "error")
        self.assertEqual(device.failure_code, "cleanup_failed")
        counters = device.diagnostics()["counters"]
        self.assertGreaterEqual(counters["cleanup_errors"], 1)
        self.assertEqual(counters["session_creations"], 1)
        self.assertEqual(counters["session_closures"], 1)
        self.assertFalse(device.diagnostics()["active_session"])
        self.assertIsNone(device.active_playback_handle)
        error_token = device.token
        _assert_error(
            self,
            "stale_generation",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        recovered = device.recover(error_token)
        self.assertEqual(recovered["state"], "running")
        self.assertTrue(recovered["cleanup_ok"])
        self.assertTrue(recovered["cleanup"]["cleanup_ok"])
        closed = device.close()
        self.assertEqual(closed["state"], "closed")
        self.assertTrue(closed["cleanup_ok"])
        self.assertEqual(closed["cleanup"]["close_errors"], 0)

        # Terminal close cleanup failure must not look like clean success.
        pool = _TransportPool()
        # Replace factory with a single close-failing TTS transport.
        pool.tts_factory = (  # type: ignore[method-assign]
            lambda: (
                pool.tts.append(
                    _CloseFailingTransport(chunk_ms=10, segment_ms=200)
                )
                or pool.tts[-1]
            )
        )
        failing = pool.device(device_id="v13-close-cleanup-failure")
        failing_token = failing.start()["token"]
        _start_turn(failing, failing_token, "close-fail-turn")
        with self.assertRaises(DeviceVoiceError) as close_ctx:
            failing.close()
        self.assertEqual(close_ctx.exception.code, "cleanup_failed")
        close_transition = close_ctx.exception.transition
        self.assertIsNotNone(close_transition)
        self.assertEqual(close_transition["state"], "closed")
        self.assertEqual(close_transition["failure_code"], "cleanup_failed")
        self.assertFalse(close_transition["cleanup_ok"])
        self.assertTrue(close_transition["cleanup_failed"])
        self.assertGreaterEqual(
            close_transition["cleanup"]["close_errors"], 1
        )
        self.assertTrue(failing.closed)
        self.assertEqual(failing.state, "closed")
        self.assertGreaterEqual(
            failing.diagnostics()["counters"]["cleanup_errors"], 1
        )
        _assert_error(
            self,
            "closed",
            lambda: failing.push_input(b"\x00\x00", token=failing_token),
        )
        duplicate = failing.close()
        self.assertTrue(duplicate["duplicate"])
        self.assertEqual(duplicate["state"], "closed")
        self.assertTrue(failing.closed)

    def test_uncaught_destruction_reentry_is_rejected_and_cleanup_failed(self) -> None:
        holder: Dict[str, object] = {}
        nested_codes: List[str] = []

        def close_hook() -> None:
            target = holder.get("device")
            if target is None:
                return
            try:
                target.close()
            except DeviceVoiceError as exc:
                nested_codes.append(exc.code)
                raise

        def hook_tts_factory() -> object:
            return _HookSyntheticTransport(
                chunk_ms=10,
                segment_ms=200,
                hooks={"close": close_hook},
            )

        device = DeviceVoiceSession(
            device_id="v13-destruction-reentry",
            tts_transport_factory=hook_tts_factory,
            asr_transport_factory=lambda: BoundedNullAsrTransport(),
            session_options=_options(),
        )
        holder["device"] = device
        token = device.start()["token"]
        _start_turn(device, token, "destroy-turn")
        with self.assertRaises(DeviceVoiceError) as close_ctx:
            device.close()
        self.assertEqual(close_ctx.exception.code, "cleanup_failed")
        self.assertGreaterEqual(len(nested_codes), 1)
        self.assertEqual(set(nested_codes), {"callback_reentrant"})
        transition = close_ctx.exception.transition
        self.assertIsNotNone(transition)
        self.assertEqual(transition["state"], "closed")
        self.assertFalse(transition["cleanup_ok"])
        self.assertTrue(transition["cleanup_failed"])
        self.assertGreaterEqual(
            transition["cleanup"]["close_errors"], 1
        )
        self.assertTrue(device.closed)
        self.assertEqual(device.state, "closed")
        self.assertGreaterEqual(
            device.diagnostics()["counters"]["cleanup_errors"], 1
        )
        self.assertGreaterEqual(
            device.diagnostics()["counters"][
                "callback_reentrant_rejections"
            ],
            1,
        )
        _assert_error(
            self,
            "closed",
            lambda: device.push_input(b"\x00\x00", token=token),
        )
        duplicate = device.close()
        self.assertTrue(duplicate["duplicate"])
        self.assertTrue(device.closed)

    def test_callback_reentrancy_rejected_and_observer_read_only(self) -> None:
        pool = _TransportPool()
        state: Dict[str, object] = {"token": None, "rejected": [], "reads": []}
        device_holder: Dict[str, DeviceVoiceSession] = {}

        def observer(frame: bytes, meta: Dict[str, object]) -> None:
            device = device_holder.get("device")
            token = state["token"]
            if device is None or token is None:
                return
            state["reads"].append(device.state)
            for name, action in (
                ("push", lambda: device.push_input(b"\x00\x00", token=token)),
                ("advance", lambda: device.advance_output(10, token=token)),
                ("stop", lambda: device.stop(token)),
                ("switch", lambda: device.switch_route("r", token)),
                ("close", device.close),
            ):
                try:
                    action()
                except DeviceVoiceError as exc:
                    state["rejected"].append((name, exc.code))

        pool = _TransportPool(
            options=_options(frame_observer=observer)
        )
        device = pool.device()
        device_holder["device"] = device
        token = device.start()["token"]
        state["token"] = token
        _start_turn(device, token, "reentry-turn")
        _push_odd(device, token, b"\x00\x00" * 320)
        events = device.advance_output(10, token=token, device_clock_ms=10)
        self.assertTrue(events)
        self.assertEqual(device.state, "running")
        self.assertEqual(device.token, token)
        rejected = state["rejected"]
        self.assertGreaterEqual(len(rejected), 5)
        self.assertEqual(
            {code for _, code in rejected}, {"callback_reentrant"}
        )
        self.assertIn("running", state["reads"])
        counters = device.diagnostics()["counters"]
        self.assertGreaterEqual(counters["callback_reentrant_rejections"], 5)
        self.assertEqual(counters["stops"], 0)
        self.assertEqual(counters["closes"], 0)
        self.assertEqual(counters["route_switches"], 0)
        # Normal operation resumes after the callback.
        device.advance_output(10, token=token, device_clock_ms=20)
        self.assertEqual(device.state, "running")
        device.close()
        self.assertTrue(device.closed)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))

    def test_cross_session_tokens_and_handles_are_isolated(self) -> None:
        pool_a = _TransportPool()
        pool_b = _TransportPool()
        device_a = pool_a.device(device_id="shared-id", session_id="shared-session")
        device_b = pool_b.device(device_id="shared-id", session_id="shared-session")
        token_a = device_a.start()["token"]
        token_b = device_b.start()["token"]
        handle_a = _start_turn(device_a, token_a, "turn-a")
        handle_b = _start_turn(device_b, token_b, "turn-b")
        self.assertNotEqual(token_a.owner_id, token_b.owner_id)
        self.assertEqual(token_a.device_id, token_b.device_id)
        _assert_error(
            self,
            "foreign_token",
            lambda: device_a.push_input(b"\x00\x00", token=token_b),
        )
        _assert_error(
            self,
            "foreign_token",
            lambda: device_a.advance_output(10, token=token_b),
        )
        _assert_error(
            self,
            "foreign_token",
            lambda: device_a.switch_route("x", token_b),
        )
        _assert_error(
            self,
            "foreign_playback_handle",
            lambda: device_a.append_text_segment("x", "x", handle=handle_b),
        )
        _assert_error(
            self,
            "foreign_playback_handle",
            lambda: device_b.end_text_input(handle=handle_a),
        )
        forged_handle = dataclasses.replace(
            handle_a,
            token=dataclasses.replace(token_a, owner_id=token_b.owner_id),
        )
        _assert_error(
            self,
            "foreign_playback_handle",
            lambda: device_a.append_text_segment("x", "x", handle=forged_handle),
        )
        self.assertEqual(device_a.state, "running")
        self.assertEqual(device_b.state, "running")
        self.assertEqual(
            device_a.diagnostics()["counters"]["turns_started"], 1
        )
        self.assertEqual(
            device_b.diagnostics()["counters"]["turns_started"], 1
        )
        # A's transition does not affect B and tokens remain owner-isolated.
        device_a.switch_route("r2", token_a)
        _assert_error(
            self,
            "foreign_token",
            lambda: device_a.push_input(b"\x00\x00", token=token_b),
        )
        _assert_error(
            self,
            "foreign_token",
            lambda: device_b.push_input(b"\x00\x00", token=token_a),
        )
        self.assertEqual(device_b.state, "running")
        self.assertIsNotNone(device_b.active_playback_handle)
        device_a.close()
        device_b.close()
        counters_a = device_a.diagnostics()["counters"]
        counters_b = device_b.diagnostics()["counters"]
        self.assertEqual(counters_a["foreign_token_rejections"], 4)
        self.assertEqual(counters_b["foreign_token_rejections"], 1)
        self.assertEqual(counters_a["foreign_handle_rejections"], 2)
        self.assertEqual(counters_b["foreign_handle_rejections"], 1)
        self.assertEqual(counters_a["cleanup_errors"], 0)
        self.assertEqual(counters_b["cleanup_errors"], 0)

    def test_bounded_diagnostics_and_history_caps(self) -> None:
        pool = _TransportPool()
        device = pool.device(
            max_transitions=4,
            max_receipts=3,
            max_recent_errors=2,
        )
        token = device.start()["token"]
        for cycle in range(10):
            _start_turn(device, token, "turn-%d" % cycle)
            # Repeated input_finished errors are bounded in recent_errors.
            device.finish_input(token=token)
            for _ in range(3):
                try:
                    device.advance_output(10, token=token)
                except DeviceVoiceError as exc:
                    self.assertEqual(exc.code, "input_finished")
            action = cycle % 3
            if action == 0:
                token = device.switch_route(
                    "route-%d" % cycle, token,
                    event_seq=cycle * 2 + 1, observed_ms=cycle * 10,
                )["token"]
            elif action == 1:
                token = device.reconnect(
                    token,
                    event_seq=cycle * 2 + 1, observed_ms=cycle * 10,
                )["token"]
            else:
                tr = device.system_interrupt_start(
                    token,
                    event_seq=cycle * 2 + 1, observed_ms=cycle * 10,
                )
                token = device.system_interrupt_end(
                    tr["token"],
                    event_seq=cycle * 2 + 2, observed_ms=cycle * 10 + 1,
                )["token"]
        diag = device.diagnostics()
        histories = diag["histories"]
        self.assertLessEqual(histories["transition_history"], 4)
        self.assertEqual(histories["transition_history_capacity"], 4)
        self.assertLessEqual(histories["terminal_receipts"], 3)
        self.assertEqual(histories["terminal_receipts_capacity"], 3)
        self.assertLessEqual(histories["recent_errors"], 2)
        self.assertEqual(histories["recent_errors_capacity"], 2)
        self.assertLessEqual(len(diag["transition_history"]), 4)
        self.assertLessEqual(len(diag["terminal_receipts"]), 3)
        self.assertLessEqual(len(diag["recent_errors"]), 2)
        dumped = json.dumps(diag, sort_keys=True)
        for forbidden in (
            "/Volumes",
            "/Users",
            "helper_path",
            "DASHSCOPE",
            "SYNTH_V13_TEXT",
            '"pcm"',
        ):
            self.assertNotIn(forbidden, dumped)
        device.close()
        self.assertLessEqual(
            device.diagnostics()["histories"]["transition_history"], 4
        )


class DeviceAudioPipelineTests(unittest.TestCase):
    def test_real_fixture_active_playback_asr_echo_lip_and_barge(self) -> None:
        ticks = 30
        barge_tick = 14
        remote, mic = _fixture(
            2,
            ticks,
            near=True,
            near_start_tick=10,
            near_duration_ticks=12,
            stop_tick=barge_tick,
        )
        holder = {"remote": remote}
        tts_objects: List[SimulatedTransport] = []
        asr_objects: List[ScriptedAsrTransport] = []

        def tts_factory() -> SimulatedTransport:
            transport = SimulatedTransport(
                chunk_ms=20,
                plan_on_start=True,
                audio_factory=lambda segment, fmt: holder["remote"],
            )
            tts_objects.append(transport)
            return transport

        def asr_factory() -> ScriptedAsrTransport:
            transport = ScriptedAsrTransport(
                [
                    AsrScript(
                        partials=("V13_NEAR_PARTIAL",),
                        final="V13_NEAR_FINAL",
                    )
                ],
                auto_emit=True,
            )
            asr_objects.append(transport)
            return transport

        device = DeviceVoiceSession(
            device_id="v13-audio-device",
            session_id="v13-audio-session",
            scope_id="v13-audio-scope",
            tts_transport_factory=tts_factory,
            asr_transport_factory=asr_factory,
            session_options=_options(
                echo_enabled=True,
                barge_in_enabled=True,
                startup_fill_samples=160,
                max_queue_samples=6000,
                adaptive_clock=True,
                adaptive_window_ticks=20,
                adaptive_estimate_interval_ticks=1,
                adaptive_target_samples=162,
                adaptive_min_ppm=-2000,
                adaptive_max_ppm=2000,
                max_events=512,
                max_lipsync_history=128,
                max_segment_receipts=64,
                max_turn_receipts=16,
                max_asr_results=16,
            ),
        )
        token = device.start()["token"]
        handle = _start_turn(
            device,
            token,
            "double-talk-turn",
            text="SYNTH_V13_DOUBLE_TALK",
            arm_barge_in=True,
        )
        tts_objects[0].deliver_all()
        events: List[VoiceSessionEvent] = []
        for tick in range(ticks):
            _push_odd(device, token, mic[tick])
            base = tick * 10
            events.extend(
                device.advance_output(
                    3, token=token, device_clock_ms=base + 3
                )
            )
            events.extend(
                device.advance_output(
                    7, token=token, device_clock_ms=base + 10
                )
            )
        transcripts = [e for e in events if e.type == "transcript"]
        finals = [e for e in transcripts if e.is_final]
        self.assertEqual(
            [e.text for e in finals if e.text is not None],
            ["V13_NEAR_FINAL"],
        )
        self.assertTrue(
            any(
                not e.is_final and e.text == "V13_NEAR_PARTIAL"
                for e in transcripts
            )
        )
        barge = [e for e in events if e.type == "barge_in"]
        self.assertEqual(len(barge), 1)
        self.assertEqual(barge[0].state, "interrupted")
        lip_audio = [
            e for e in events if e.type == "lip" and e.state == "audio"
        ]
        lip_reset = [
            e for e in events if e.type == "lip" and e.state == "reset"
        ]
        self.assertGreater(len(lip_audio), 0)
        self.assertGreater(max(float(e.lip_value or 0.0) for e in lip_audio), 0.0)
        self.assertGreaterEqual(len(lip_reset), 1)
        errors = [e for e in events if e.type == "error"]
        self.assertEqual([e.error_code for e in errors], [])
        diag = device.diagnostics()
        current = diag["current_session"]
        self.assertGreater(
            current["duplex"]["rendered_24k_frames_total"], 0
        )
        self.assertGreater(
            current["duplex"]["reference_16k_frames_total"], 0
        )
        echo = current["duplex"]["echo"]
        self.assertTrue(echo["effective_enabled"])
        self.assertGreater(echo["processed_frames"], 0)
        self.assertFalse(echo["echo_error"])
        adaptive = current["buffer"]["adaptive"]
        self.assertTrue(adaptive["enabled"])
        self.assertEqual(adaptive["mode"], "adaptive_clock")
        self.assertEqual(adaptive["state"], "active")
        self.assertGreaterEqual(adaptive["history_points"], 1)
        receipts = diag["terminal_receipts"]
        self.assertEqual(len(receipts), 1)
        self.assertEqual(receipts[0]["state"], "interrupted")
        self.assertEqual(receipts[0]["reason"], "barge_in")
        self.assertEqual(receipts[0]["turn_id"], handle.turn_id)
        self.assertGreater(receipts[0]["consumed_frames"], 0)
        self.assertEqual(receipts[0]["position_ms"], 140.0)
        self.assertIsNone(device.active_playback_handle)
        stop = device.stop(token)
        self.assertEqual(stop["cleanup"]["close_errors"], 0)
        self.assertTrue(stop["cleanup"]["session_closed"])
        self.assertTrue(stop["cleanup"]["lip_zero"])
        self.assertEqual(device.current_mouth, 0.0)
        device.close()

    def test_real_v12_adaptive_convergence_and_fresh_reconnect(self) -> None:
        source = synthetic_voice_pcm(
            16000,
            sample_rate=16000,
            seed=13,
            amp=0.008,
            env_hz=(2.3, 4.7),
        )
        source_len = len(source)
        pool = _TransportPool(
            segment_ms=5000,
            options=_options(
                echo_enabled=False,
                startup_fill_samples=320,
                max_queue_samples=2000,
                adaptive_clock=True,
                adaptive_window_ticks=120,
                adaptive_estimate_interval_ticks=1,
                adaptive_target_samples=320,
                adaptive_min_ppm=-2000,
                adaptive_max_ppm=2000,
            ),
        )
        device = pool.device()
        token = device.start()["token"]

        def drive(token_arg: DeviceToken, ticks: int, true_ppm: int) -> None:
            pos = 0
            acc = 0
            produced = 0
            delivered = 0

            def read(nbytes: int) -> bytes:
                nonlocal pos
                out = bytearray()
                while len(out) < nbytes:
                    take = min(nbytes - len(out), source_len - pos)
                    out.extend(source[pos : pos + take])
                    pos = (pos + take) % source_len
                return bytes(out)

            def push(data: bytes) -> None:
                idx = 0
                kidx = 0
                while idx < len(data):
                    size = STABILITY_CHUNK_SIZES[
                        kidx % len(STABILITY_CHUNK_SIZES)
                    ]
                    device.push_input(
                        data[idx : idx + size], token=token_arg
                    )
                    idx += size
                    kidx += 1

            push(read(640))
            _start_turn(device, token_arg, "adapt-turn", text="ADAPT")
            for tick in range(1, ticks + 1):
                device.advance_output(
                    10, token=token_arg, device_clock_ms=tick * 10
                )
                acc += 160 * (1_000_000 + true_ppm)
                inc = acc // 1_000_000
                acc %= 1_000_000
                produced += inc
                delta = produced - delivered
                if delta > 0:
                    push(read(delta * 2))
                    delivered += delta

        drive(token, 400, 500)
        adaptive = device.diagnostics()["current_session"]["buffer"]["adaptive"]
        self.assertTrue(adaptive["enabled"])
        self.assertEqual(adaptive["mode"], "adaptive_clock")
        self.assertTrue(adaptive["locked"])
        self.assertGreaterEqual(adaptive["lock_events"], 1)
        self.assertLessEqual(abs(adaptive["estimate_ppm"] - 500.0), 15.0)
        self.assertLessEqual(adaptive["history_points"], adaptive["history_capacity"])
        reconnect = device.reconnect(
            token, event_seq=1, observed_ms=10
        )
        token2 = reconnect["token"]
        old_adaptive = reconnect["cleanup"]["buffer"]["adaptive"]
        self.assertEqual(old_adaptive["state"], "closed")
        self.assertTrue(old_adaptive["frozen"])
        fresh = device.diagnostics()["current_session"]["buffer"]["adaptive"]
        self.assertTrue(fresh["enabled"])
        self.assertFalse(fresh["locked"])
        self.assertEqual(fresh["history_points"], 0)
        self.assertEqual(fresh["lock_events"], 0)
        self.assertEqual(fresh["estimate_ppm"], 0.0)
        drive(token2, 400, 500)
        adaptive2 = device.diagnostics()["current_session"]["buffer"]["adaptive"]
        self.assertTrue(adaptive2["locked"])
        self.assertGreaterEqual(adaptive2["lock_events"], 1)
        self.assertLessEqual(abs(adaptive2["estimate_ppm"] - 500.0), 15.0)
        self.assertLessEqual(adaptive2["history_points"], adaptive2["history_capacity"])
        self.assertTrue(pool.tts[0].closed)
        self.assertTrue(pool.asr[0].closed)
        self.assertFalse(pool.tts[1].closed)
        self.assertEqual(device.diagnostics()["counters"]["cleanup_errors"], 0)
        device.close()

    def test_stress_100_lifecycle_cycles_bounded_cleanup(self) -> None:
        pool = _TransportPool(
            segment_ms=200,
            options=_options(startup_fill_samples=320, max_queue_samples=640),
        )
        device = pool.device(
            max_transitions=32, max_receipts=32, max_recent_errors=8
        )
        fd_before = (
            len(os.listdir("/dev/fd"))
            if os.path.isdir("/dev/fd")
            else None
        )
        token = device.start()["token"]
        event_seq = 0
        cycles = 100
        try:
            for cycle in range(cycles):
                self.assertEqual(device.state, "running")
                _start_turn(
                    device,
                    token,
                    "stress-turn-%d" % cycle,
                    text="STRESS",
                    segment_id="stress-seg-%d" % cycle,
                )
                # Bounded queue fill plus an odd tail byte; every transition
                # must clear it and stay within max_queue_samples.
                _push_odd(device, token, b"\x00\x00" * 300 + b"\xEE")
                mode = cycle % 7
                if mode == 0:
                    event_seq += 1
                    old = token
                    token = device.switch_route(
                        "stress-route-%d" % (cycle % 3),
                        token,
                        event_seq=event_seq,
                        observed_ms=cycle * 10,
                    )["token"]
                elif mode == 1:
                    event_seq += 1
                    old = token
                    token = device.reconnect(
                        token,
                        event_seq=event_seq,
                        observed_ms=cycle * 10,
                    )["token"]
                elif mode == 2:
                    event_seq += 1
                    old = token
                    tr = device.system_interrupt_start(
                        token,
                        event_seq=event_seq,
                        observed_ms=cycle * 10,
                    )
                    event_seq += 1
                    token = device.system_interrupt_end(
                        tr["token"],
                        event_seq=event_seq,
                        observed_ms=cycle * 10 + 1,
                    )["token"]
                elif mode == 3:
                    event_seq += 1
                    old = token
                    tr = device.device_lost(
                        token,
                        event_seq=event_seq,
                        observed_ms=cycle * 10,
                    )
                    event_seq += 1
                    token = device.recover(
                        tr["token"],
                        event_seq=event_seq,
                        observed_ms=cycle * 10 + 1,
                    )["token"]
                elif mode == 4:
                    event_seq += 1
                    old = token
                    tr = device.stream_disconnected(
                        token,
                        event_seq=event_seq,
                        observed_ms=cycle * 10,
                    )
                    event_seq += 1
                    token = device.recover(
                        tr["token"],
                        event_seq=event_seq,
                        observed_ms=cycle * 10 + 1,
                    )["token"]
                elif mode == 5:
                    event_seq += 1
                    old = token
                    try:
                        device.format_change(
                            token,
                            input_format=PcmFormat(sample_rate=48000),
                            event_seq=event_seq,
                            observed_ms=cycle * 10,
                        )
                    except DeviceVoiceError as exc:
                        self.assertEqual(exc.code, "format_unsupported")
                        old = token
                    else:
                        self.fail("stress unsupported format accepted")
                    event_seq += 1
                    token = device.recover(
                        event_seq=event_seq,
                        observed_ms=cycle * 10 + 1,
                    )["token"]
                else:
                    event_seq += 1
                    old = token
                    stop = device.stop(
                        token,
                        event_seq=event_seq,
                        observed_ms=cycle * 10,
                    )
                    event_seq += 1
                    token = device.start()["token"]
                _assert_error(
                    self,
                    "stale_generation",
                    lambda old=old: device.push_input(b"\x00\x00", token=old),
                )
                diag = device.diagnostics()
                histories = diag["histories"]
                self.assertLessEqual(
                    histories["transition_history"],
                    histories["transition_history_capacity"],
                )
                self.assertLessEqual(
                    histories["terminal_receipts"],
                    histories["terminal_receipts_capacity"],
                )
                self.assertLessEqual(
                    histories["recent_errors"],
                    histories["recent_errors_capacity"],
                )
                current = diag["current_session"]
                self.assertEqual(
                    current["buffer"]["input_accounting"][
                        "buffered_samples"
                    ],
                    0,
                )
            final = device.close(
                event_seq=event_seq + 1, observed_ms=cycles * 10 + 10
            )
        finally:
            if not device.closed:
                device.close()
        diag = device.diagnostics()
        counters = diag["counters"]
        self.assertTrue(device.closed)
        self.assertFalse(diag["active_session"])
        self.assertEqual(counters["session_creations"], cycles + 1)
        self.assertEqual(counters["session_closures"], cycles + 1)
        self.assertEqual(counters["cleanup_errors"], 0)
        self.assertGreaterEqual(counters["terminal_receipts_total"], cycles)
        self.assertLessEqual(len(diag["terminal_receipts"]), 32)
        self.assertLessEqual(len(diag["transition_history"]), 32)
        self.assertLessEqual(len(diag["recent_errors"]), 8)
        self.assertEqual(final["cleanup"]["close_errors"], 0)
        last_cleanup = final["cleanup"]
        self.assertTrue(last_cleanup["session_closed"] or last_cleanup.get("no_active_session"))
        # All caller-created transports from every generation are closed;
        # no orphan resources or history growth remain.
        self.assertEqual(len(pool.tts), cycles + 1)
        self.assertEqual(len(pool.asr), cycles + 1)
        self.assertTrue(all(t.closed for t in pool.tts))
        self.assertTrue(all(t.closed for t in pool.asr))
        fd_after = (
            len(os.listdir("/dev/fd"))
            if os.path.isdir("/dev/fd")
            else None
        )
        if fd_before is not None and fd_after is not None:
            self.assertLessEqual(abs(fd_after - fd_before), 4)
        # Pure Python backend spawns no helper processes.
        self.assertEqual(
            diag["last_session_cleanup"]["duplex"]["sink"]["native_cleanup"],
            {},
        )
        for forbidden in ("/Volumes", "/Users", "helper_path", "DASHSCOPE", '"pcm"'):
            self.assertNotIn(forbidden, json.dumps(diag, sort_keys=True))


class DeviceDemoAndStabilityCliTests(unittest.TestCase):
    @staticmethod
    def _run_json(args: Sequence[str]) -> Tuple[int, Dict[str, object], str]:
        proc = subprocess.run(
            [sys.executable, *args],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            timeout=120,
        )
        data = json.loads(proc.stdout)
        return proc.returncode, data, proc.stdout + proc.stderr

    def _assert_sanitized(self, raw: str) -> None:
        for forbidden in (
            "/Volumes",
            "/Users",
            "helper_path",
            "helper_info",
            "macos_audio_renderer",
            '"pcm"',
            "DASHSCOPE",
            "live01",
            "live-final",
        ):
            self.assertNotIn(forbidden, raw)

    def test_demo_pure_python_and_native_paths(self) -> None:
        rc, data, raw = self._run_json(
            [str(DEMO_PATH), "--offline-only", "--json"]
        )
        self.assertEqual(rc, 0, raw)
        self.assertTrue(data["ok"])
        self.assertEqual(data["backend"], "python_silent")
        self.assertEqual(data["schema"], "v13.device-demo-report.v1")
        summary = data["summary"]
        self.assertTrue(summary["cleanup"]["all_transitions_cleaned"])
        self.assertEqual(summary["generations"], 8)
        self.assertEqual(summary["sessions_created"], 8)
        self.assertEqual(summary["sessions_closed"], 8)
        self.assertEqual(summary["cleanup"]["cleanup_errors"], 0)
        self.assertFalse(summary["cleanup"]["active_session"])
        self.assertGreater(summary["metrics"]["consumed_frames_total"], 0)
        self.assertGreater(
            summary["metrics"]["echo_processed_frames_cleaned_total"], 0
        )
        self.assertGreater(
            summary["metrics"]["rendered_24k_frames_cleaned_total"], 0
        )
        self.assertGreater(
            summary["metrics"]["reference_16k_frames_cleaned_total"], 0
        )
        self.assertGreater(summary["counts"]["turns_completed"], 0)
        self.assertGreater(summary["counts"]["turns_interrupted"], 0)
        self.assertGreater(summary["counts"]["stale_token_rejections"], 0)
        self.assertGreater(summary["counts"]["stale_handle_rejections"], 0)
        self._assert_sanitized(raw)
        # Missing helper is an explicit failure (exit 3), never silent fallback.
        missing = "/tmp/v13-demo-no-such-helper"
        rc_missing, data_missing, raw_missing = self._run_json(
            [
                str(DEMO_PATH),
                "--require-native",
                "--helper-path",
                missing,
                "--json",
            ]
        )
        self.assertEqual(rc_missing, 3)
        self.assertFalse(data_missing["ok"])
        self.assertIsNone(data_missing["summary"])
        self.assertEqual(data_missing["error"], "native_unavailable")
        self._assert_sanitized(raw_missing)
        self.assertNotIn(missing, raw_missing)
        if not NATIVE_READY:
            return
        rc_nat, data_nat, raw_nat = self._run_json(
            [str(DEMO_PATH), "--require-native", "--json"]
        )
        self.assertEqual(rc_nat, 0, raw_nat)
        self.assertTrue(data_nat["ok"])
        self.assertEqual(data_nat["backend"], "v06_native_silent")
        nat = data_nat["summary"]
        self.assertTrue(nat["cleanup"]["all_transitions_cleaned"])
        self.assertEqual(nat["sessions_created"], 8)
        self.assertEqual(nat["sessions_closed"], 8)
        self.assertEqual(nat["cleanup"]["cleanup_errors"], 0)
        native_transitions = [
            item
            for item in nat["transition_summaries"]
            if item["cleanup"].get("native_cleanup")
        ]
        self.assertEqual(len(native_transitions), 8)
        for item in native_transitions:
            nc = item["cleanup"]["native_cleanup"]
            nm = item["cleanup"]["native_metrics"]
            self.assertTrue(nc["helper_started"])
            self.assertTrue(nc["helper_exited"])
            self.assertEqual(nc["helper_exit_code"], 0)
            self.assertEqual(nc["cleanup_errors"], 0)
            self.assertFalse(nc["aborted"])
            self.assertTrue(nc["queue_empty"])
            self.assertTrue(nm["native_sample_time_continuous"])
            self.assertEqual(nm["native_sample_time_mismatch_count"], 0)
            self.assertEqual(nm["native_max_abs_waveform_error_lsb"], 0)
            self.assertFalse(nm["failed"])
        self._assert_sanitized(raw_nat)

    def test_stability_v13_short_wall_clock_cli_is_sanitized_and_bounded(self) -> None:
        rc, report, raw = self._run_json(
            [
                str(STABILITY_PATH),
                "--seconds",
                "2",
                "--json",
            ]
        )
        self.assertEqual(rc, 0, raw)
        self.assertTrue(report["ok"])
        self.assertEqual(report["schema"], "v13.stability-report.v1")
        self.assertEqual(report["requested_seconds"], 2.0)
        self.assertGreaterEqual(report["monotonic_elapsed_s"], 2.0)
        self.assertGreaterEqual(report["processed_output_ticks"], 100)
        self.assertGreaterEqual(report["actions_observed"], 1)
        self.assertGreaterEqual(
            report["lifecycle"]["session_creations"], 2
        )
        self.assertEqual(
            report["lifecycle"]["session_creations"],
            report["lifecycle"]["session_closures"],
        )
        self.assertTrue(report["cleanup"]["device_closed"])
        self.assertFalse(report["cleanup"]["active_session"])
        self.assertEqual(report["cleanup"]["cleanup_errors_total"], 0)
        self.assertEqual(report["exceptions"], [])
        self.assertTrue(all(report["pass_conditions"].values()))
        self.assertGreater(report["resource"]["maxrss_kib"], 0.0)
        self.assertGreaterEqual(report["resource"]["cpu_total_s"], 0.0)
        self.assertGreater(report["playback"]["consumed_frames_total"], 0)
        self.assertGreater(
            report["playback"]["completed_consumed_frames_total"], 0
        )
        self.assertEqual(
            report["playback"]["failed_consumed_frames_total"], 0
        )
        self.assertEqual(report["lifecycle"]["events_error"], 0)
        self.assertEqual(report["lifecycle"]["nonfatal_errors"], 0)
        self.assertEqual(report["lifecycle"]["turns_failed"], 0)
        self.assertEqual(
            report["lifecycle"]["turns_started"],
            report["lifecycle"]["terminal_receipts_total"],
        )
        self.assertEqual(
            report["lifecycle"]["turns_interrupted"],
            report["actions_observed"],
        )
        action_playback = report["action_playback"]
        self.assertEqual(
            action_playback["actions_with_active_playback"],
            report["actions_observed"],
        )
        self.assertEqual(
            action_playback["actions_with_consuming_receipt"],
            report["actions_observed"],
        )
        self.assertEqual(
            action_playback["actions_without_active_playback"], 0
        )
        self.assertEqual(
            action_playback["action_receipt_zero_consumed"], 0
        )
        self.assertGreater(
            action_playback["action_receipt_min_consumed_frames"], 0
        )
        self.assertEqual(
            report["cleanup"]["cleanup_failed_transitions"], 0
        )
        self.assertGreater(report["playback"]["lip_audio_events_total"], 0)
        self.assertGreater(report["playback"]["lip_reset_events_total"], 0)
        self.assertEqual(report["playback"]["current_mouth"], 0.0)
        self.assertGreater(
            report["input"]["accepted_samples_cleaned_total"], 0
        )
        self.assertLessEqual(
            report["input"]["queue_peak_max"],
            report["input"]["max_queue_samples"],
        )
        self.assertLessEqual(
            report["bounded_histories"]["transition_history"],
            report["bounded_histories"]["transition_history_capacity"],
        )
        self.assertTrue(
            any("1800" in note for note in report["notes"])
        )
        self._assert_sanitized(raw)
        for forbidden in ("/tmp", "/dev/fd", "SYNTHETIC_V13"):
            self.assertNotIn(forbidden, raw)

    def test_stability_v13_invalid_arguments_rejected(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(STABILITY_PATH), "--seconds", "0", "--json"],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc.returncode, 2)
        data = json.loads(proc.stdout)
        self.assertFalse(data["ok"])
        self.assertEqual(data["schema"], "v13.stability-report.v1")
        proc2 = subprocess.run(
            [
                sys.executable,
                str(STABILITY_PATH),
                "--seconds",
                "0.2",
                "--cycle-seconds",
                "0",
                "--json",
            ],
            cwd=str(HERE),
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(proc2.returncode, 2)
        self.assertFalse(json.loads(proc2.stdout)["ok"])

    def test_readme_v13_example_runs_offline_and_closes(self) -> None:
        readme = (HERE / "README.md").read_text(encoding="utf-8")
        marker = "## 18. V13 设备生命周期、系统中断/断流恢复与代次隔离"
        self.assertIn(marker, readme)
        section = readme.split(marker, 1)[1]
        start = section.index("```python")
        start = section.index("\n", start) + 1
        end = section.index("```", start)
        code = section[start:end]
        namespace = {"__name__": "__readme_v13_example__"}
        exec(compile(code, "README.md#v13", "exec"), namespace)
        device = namespace.get("device")
        self.assertIsNotNone(device)
        self.assertTrue(device.closed)
        diag = device.diagnostics()
        self.assertEqual(diag["schema"], DEVICE_DIAGNOSTICS_SCHEMA)
        self.assertEqual(diag["counters"]["cleanup_errors"], 0)
        self.assertFalse(diag["active_session"])
        self.assertGreater(diag["counters"]["route_switches"], 0)
        self.assertGreater(diag["counters"]["recoveries"], 0)
        self.assertTrue(namespace.get("transition") is not None)
        self.assertIsInstance(namespace.get("events"), list)


def _require_attr(obj: object, name: str) -> object:
    value = getattr(obj, name)
    return value


if __name__ == "__main__":
    unittest.main()
