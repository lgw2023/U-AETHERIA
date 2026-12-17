#!/usr/bin/env python3
"""V13 offline device-lifecycle / recovery demo (pure Python or V06 native).

Exercises the explicit V13 DeviceVoiceSession wrapper over fresh V12 adaptive
BufferedVoiceSession generations: active playback + ASR recognition + echo
reference + lip, route switch, stop/start, system interrupt start/end,
device-lost/recover, unsupported format reject/recover, clock regression/jump
recover, revoke/close, stale token/handle rejection and full cleanup.
Sanitized summary only (no raw audio, paths, credentials, helper details).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from device_voice import (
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
from native_audio import DEFAULT_HELPER_PATH, NativeAudioError, NativeAudioUnavailableError
from native_scene import V06_VAD_CONFIG
from simulated_transport import SimulatedTransport
from streaming_asr import AsrConfig, AsrScript, ScriptedAsrTransport
from voice_engine import PcmFormat
from voice_session import VoiceSessionEvent


DEMO_REPORT_SCHEMA = "v13.device-demo-report.v1"
DEMO_SUMMARY_SCHEMA = "v13.device-demo.v1"
_ODD_CHUNK_SIZES = (1, 3, 17, 63, 101, 257)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _fixture(
    seed: int,
    total_ticks: int,
    *,
    near: bool = False,
    near_start_tick: int = 10,
    near_duration_ticks: int = 12,
    source_ticks: Optional[int] = None,
) -> Tuple[bytes, List[bytes]]:
    source_tick_count = (
        total_ticks
        if source_ticks is None
        else max(1, min(total_ticks, source_ticks))
    )
    remote = synthetic_voice_pcm(
        source_tick_count * 240,
        sample_rate=24000,
        seed=seed,
        amp=0.35,
        env_hz=(2.1 + 0.23 * (seed % 5), 4.1 + 0.17 * (seed % 3)),
    )
    planned = plan_rendered_24k_ticks(
        remote, total_ticks=total_ticks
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


def _push_odd(device: DeviceVoiceSession, token: DeviceToken, data: bytes) -> int:
    index = 0
    chunk_index = 0
    calls = 0
    while index < len(data):
        size = _ODD_CHUNK_SIZES[chunk_index % len(_ODD_CHUNK_SIZES)]
        device.push_input(data[index : index + size], token=token)
        index += size
        chunk_index += 1
        calls += 1
    return calls


class _Stream:
    def __init__(
        self,
        device: DeviceVoiceSession,
        token: DeviceToken,
        mic_ticks: Sequence[bytes],
    ) -> None:
        self.device = device
        self.token = token
        self.mic_ticks = list(mic_ticks)
        self.tick = 0

    def push_next(self) -> int:
        data = self.mic_ticks[self.tick]
        self.tick += 1
        return _push_odd(self.device, self.token, data)

    def advance_ticks(
        self, count: int, *, clock_base: Optional[int] = None
    ) -> List[VoiceSessionEvent]:
        events: List[VoiceSessionEvent] = []
        for _ in range(count):
            self.push_next()
            clock = (
                self.tick * 10
                if clock_base is None
                else clock_base + self.tick * 10
            )
            events.extend(
                self.device.advance_output(
                    10, token=self.token, device_clock_ms=clock
                )
            )
        return events


def _event_summary(events: Sequence[VoiceSessionEvent]) -> Dict[str, object]:
    transcripts = [e for e in events if e.type == "transcript"]
    finals = [e for e in transcripts if e.is_final]
    lip = [e for e in events if e.type == "lip"]
    lip_audio = [e for e in lip if e.state == "audio"]
    lip_reset = [e for e in lip if e.state == "reset"]
    errors = [e for e in events if e.type == "error"]
    barge = [e for e in events if e.type == "barge_in"]
    return {
        "event_count": len(events),
        "transcript_partial_count": len(
            [e for e in transcripts if not e.is_final]
        ),
        "transcript_final_count": len(finals),
        "transcript_final_texts": [
            e.text for e in finals if e.text is not None
        ],
        "lip_audio_count": len(lip_audio),
        "lip_reset_count": len(lip_reset),
        "lip_max_value": max(
            [float(e.lip_value or 0.0) for e in lip_audio] or [0.0]
        ),
        "barge_in_count": len(barge),
        "error_codes": [
            e.error_code for e in errors if e.error_code is not None
        ],
    }


def _transition_summary(transition: Dict[str, object]) -> Dict[str, object]:
    cleanup = transition.get("cleanup", {})
    if not isinstance(cleanup, dict):
        cleanup = {}
    duplex = cleanup.get("duplex", {})
    if not isinstance(duplex, dict):
        duplex = {}
    sink = duplex.get("sink", {})
    if not isinstance(sink, dict):
        sink = {}
    buffer = cleanup.get("buffer", {})
    if not isinstance(buffer, dict):
        buffer = {}
    acct = buffer.get("input_accounting", {})
    if not isinstance(acct, dict):
        acct = {}
    return {
        "operation": transition.get("operation"),
        "state": transition.get("state"),
        "generation": transition.get("generation"),
        "route_id": transition.get("route_id"),
        "duplicate": transition.get("duplicate"),
        "failure_code": transition.get("failure_code"),
        "terminal_receipt": transition.get("terminal_receipt"),
        "cleanup": {
            "session_closed": cleanup.get("session_closed"),
            "close_errors": cleanup.get("close_errors"),
            "cleanup_ok": cleanup.get("cleanup_ok"),
            "cleanup_failed": cleanup.get("cleanup_failed"),
            "cancelled_input_count": cleanup.get("cancelled_input_count"),
            "active_turn_terminated": cleanup.get(
                "active_turn_terminated"
            ),
            "echo_closed": cleanup.get("echo_closed"),
            "lip_closed": cleanup.get("lip_closed"),
            "barge_closed": cleanup.get("barge_closed"),
            "current_mouth": cleanup.get("current_mouth"),
            "lip_zero": cleanup.get("lip_zero"),
            "resources_closed": cleanup.get("resources_closed"),
            "no_active_session": cleanup.get("no_active_session"),
            "buffer_pending_odd_bytes": acct.get(
                "dropped_incomplete_bytes_total"
            ),
            "buffer_buffered_samples": acct.get("buffered_samples"),
            "native_cleanup": sink.get("native_cleanup"),
            "native_metrics": sink.get("native_metrics"),
        },
    }


def run_device_demo(
    *,
    backend: str = "python_silent",
    helper_path: Optional[str] = None,
) -> Dict[str, object]:
    if backend not in ("python_silent", "v06_native_silent"):
        raise ValueError("backend must be python_silent or v06_native_silent")
    is_native = backend == "v06_native_silent"
    helper = helper_path if helper_path is not None else DEFAULT_HELPER_PATH
    remote_holder: Dict[str, bytes] = {"remote": b""}
    transport_stats = {"tts_created": 0, "asr_created": 0}
    asr_calls = 0
    last_tts: Dict[str, object] = {"transport": None}

    def tts_factory() -> object:
        transport_stats["tts_created"] += 1
        transport = SimulatedTransport(
            chunk_ms=20,
            plan_on_start=True,
            audio_factory=lambda segment, out_fmt: remote_holder["remote"],
        )
        last_tts["transport"] = transport
        return transport

    def asr_factory() -> object:
        nonlocal asr_calls
        asr_calls += 1
        transport_stats["asr_created"] += 1
        if asr_calls == 1:
            return ScriptedAsrTransport(
                [
                    AsrScript(
                        partials=("V13_NEAR_PARTIAL",),
                        final="V13_NEAR_FINAL",
                    )
                ],
                auto_emit=True,
            )
        return ScriptedAsrTransport([], auto_emit=False)

    observer_stats = {"frames": 0, "by_kind": {}}

    def observer(frame: bytes, meta: Dict[str, object]) -> None:
        observer_stats["frames"] += 1
        kind = str(meta.get("kind"))
        by_kind = observer_stats["by_kind"]
        by_kind[kind] = by_kind.get(kind, 0) + 1

    options = {
        "render_backend": "python" if not is_native else "native",
        "helper_path": helper if is_native else None,
        "echo_enabled": True,
        "voice_enabled": True,
        "lip_capable": True,
        "barge_in_enabled": True,
        "vad_config": V06_VAD_CONFIG,
        "asr_config": AsrConfig(final_timeout_ms=None),
        "input_generation": 1,
        "input_turn_id": "v13-demo-input",
        "character_id": "synthetic-character",
        "input_clock_ppm": 0,
        "startup_fill_samples": 160,
        "max_queue_samples": 6000,
        "frame_observer": observer,
        "adaptive_clock": True,
        "adaptive_window_ticks": 20,
        "adaptive_estimate_interval_ticks": 1,
        "adaptive_target_samples": 162,
        "adaptive_min_ppm": -2000,
        "adaptive_max_ppm": 2000,
        "max_events": 512,
        "max_lipsync_history": 128,
        "max_segment_receipts": 64,
        "max_turn_receipts": 16,
        "max_asr_results": 16,
    }
    device = DeviceVoiceSession(
        device_id="v13-demo-device",
        session_id="v13-demo-session-%s" % backend,
        scope_id="v13-demo-scope",
        route_id="route-initial",
        tts_transport_factory=tts_factory,
        asr_transport_factory=asr_factory,
        session_options=options,
    )
    transitions: List[Dict[str, object]] = []
    stale_checks: Dict[str, str] = {}
    gen_metrics: List[Dict[str, object]] = []
    generation_events: Dict[int, List[VoiceSessionEvent]] = {}

    def record(transition: Dict[str, object]) -> Dict[str, object]:
        transitions.append(_transition_summary(transition))
        return transition

    def check_cleanup(
        transition: Dict[str, object], *, expect_active: bool
    ) -> None:
        cleanup = transition.get("cleanup", {})
        _require(isinstance(cleanup, dict), "demo_cleanup_missing")
        _require(
            int(cleanup.get("close_errors") or 0) == 0,
            "demo_cleanup_close_errors",
        )
        _require(
            cleanup.get("cleanup_ok") is True
            and cleanup.get("cleanup_failed") is False
            and transition.get("cleanup_ok") is True
            and transition.get("cleanup_failed") is False,
            "demo_cleanup_failed",
        )
        _require(
            cleanup.get("session_closed") is True
            or cleanup.get("no_active_session") is True,
            "demo_cleanup_session_not_closed",
        )
        if expect_active:
            receipt = transition.get("terminal_receipt")
            _require(
                isinstance(receipt, dict)
                and receipt.get("terminal") is True
                and receipt.get("state")
                in ("interrupted", "cancelled", "failed"),
                "demo_terminal_receipt_missing",
            )
            _require(
                cleanup.get("echo_closed") is True
                and cleanup.get("lip_closed") is True
                and cleanup.get("barge_closed") is True
                and cleanup.get("lip_zero") is True
                and abs(float(cleanup.get("current_mouth") or 0.0))
                <= 1e-12,
                "demo_cleanup_bindings_not_closed",
            )
            resources = cleanup.get("resources_closed", {})
            _require(
                isinstance(resources, dict)
                and resources.get("tts") is True
                and resources.get("asr") is True,
                "demo_cleanup_resources_not_closed",
            )
        duplex = cleanup.get("duplex", {})
        sink = duplex.get("sink", {}) if isinstance(duplex, dict) else {}
        if is_native:
            native_cleanup = (
                sink.get("native_cleanup", {})
                if isinstance(sink, dict)
                else {}
            )
            native_metrics = (
                sink.get("native_metrics", {})
                if isinstance(sink, dict)
                else {}
            )
            _require(
                isinstance(native_cleanup, dict)
                and native_cleanup.get("helper_started") is True
                and native_cleanup.get("helper_exited") is True
                and native_cleanup.get("helper_exit_code") == 0
                and native_cleanup.get("cleanup_errors") == 0
                and native_cleanup.get("aborted") is False
                and native_cleanup.get("queue_empty") is True,
                "demo_native_cleanup_failed",
            )
            _require(
                isinstance(native_metrics, dict)
                and native_metrics.get(
                    "native_sample_time_continuous"
                )
                is True
                and native_metrics.get(
                    "native_sample_time_mismatch_count"
                )
                == 0
                and native_metrics.get(
                    "native_max_abs_waveform_error_lsb"
                )
                == 0
                and native_metrics.get("failed") is False,
                "demo_native_metrics_failed",
            )

    def start_turn_for(
        token: DeviceToken, turn_id: str, text: str, segment_id: str
    ) -> DevicePlaybackHandle:
        handle = device.start_text_turn(
            turn_id, token=token, arm_barge_in=False
        )
        device.append_text_segment(text, segment_id, handle=handle)
        transport = last_tts.get("transport")
        _require(transport is not None, "demo_transport_missing")
        if isinstance(transport, SimulatedTransport):
            transport.deliver_all()
        device.end_text_input(handle=handle)
        return handle

    def gen_snapshot(token: DeviceToken, events: Sequence[VoiceSessionEvent]) -> Dict[str, object]:
        diag = device.diagnostics()
        current = diag.get("current_session", {})
        buffer = current.get("buffer", {}) if isinstance(current, dict) else {}
        duplex = current.get("duplex", {}) if isinstance(current, dict) else {}
        echo = duplex.get("echo", {}) if isinstance(duplex, dict) else {}
        adaptive = buffer.get("adaptive", {}) if isinstance(buffer, dict) else {}
        return {
            "generation": token.generation,
            "route_id": token.route_id,
            "events": _event_summary(events),
            "buffer": {
                "accepted_samples": buffer.get("input_accounting", {}).get(
                    "accepted_samples_total"
                )
                if isinstance(buffer.get("input_accounting"), dict)
                else None,
                "buffered_samples": device.buffered_samples,
                "pending_odd_bytes": device.pending_odd_bytes,
                "overflow_rejections": buffer.get("input_accounting", {}).get(
                    "overflow_rejections"
                )
                if isinstance(buffer.get("input_accounting"), dict)
                else None,
            },
            "adaptive": {
                "enabled": adaptive.get("enabled"),
                "mode": adaptive.get("mode"),
                "state": adaptive.get("state"),
                "lock_events": adaptive.get("lock_events"),
                "effective_ppm": adaptive.get("effective_ppm"),
            },
            "duplex": {
                "render_backend": duplex.get("render_backend"),
                "steps_completed": duplex.get("steps_completed"),
                "rendered_24k_frames_total": duplex.get(
                    "rendered_24k_frames_total"
                ),
                "reference_16k_frames_total": duplex.get(
                    "reference_16k_frames_total"
                ),
                "echo_processed_frames": echo.get("processed_frames"),
                "echo_effective_enabled": echo.get("effective_enabled"),
            },
            "current_mouth": round(device.current_mouth, 6),
        }

    try:
        # Generation 1: first short turn completes with near-end ASR
        # recognition; second turn is active playback with echo reference and
        # lip at the route switch.
        started = record(device.start())
        token1 = started["token"]
        remote1a, mic1a = _fixture(
            68,
            20,
            near=True,
            near_start_tick=1,
            near_duration_ticks=4,
            source_ticks=6,
        )
        remote_holder["remote"] = remote1a
        start_turn_for(
            token1,
            "v13-gen1-asr-turn",
            "SYNTH_V13_GEN1_ASR",
            "gen1-asr-seg",
        )
        stream1a = _Stream(device, token1, mic1a)
        events1 = stream1a.advance_ticks(20)
        remote1, mic1 = _fixture(60, 20, source_ticks=20)
        remote_holder["remote"] = remote1
        handle1 = start_turn_for(
            token1, "v13-gen1-turn", "SYNTH_V13_GEN1", "gen1-seg"
        )
        stream1 = _Stream(device, token1, mic1)
        events1.extend(stream1.advance_ticks(8, clock_base=200))
        _require(
            device.active_playback_handle is not None,
            "demo_gen1_playback_not_active",
        )
        gen1_before = gen_snapshot(token1, events1)
        _require(
            gen1_before["events"]["transcript_final_count"] >= 1
            and "V13_NEAR_FINAL"
            in gen1_before["events"]["transcript_final_texts"],
            "demo_gen1_asr_recognition_missing",
        )
        _require(
            int(gen1_before["duplex"]["echo_processed_frames"] or 0) > 0
            and int(gen1_before["duplex"]["rendered_24k_frames_total"] or 0)
            > 0
            and int(
                gen1_before["duplex"]["reference_16k_frames_total"] or 0
            )
            > 0,
            "demo_gen1_echo_reference_missing",
        )
        _require(
            gen1_before["events"]["lip_audio_count"] > 0
            and float(gen1_before["events"]["lip_max_value"]) > 0.0,
            "demo_gen1_lip_missing",
        )
        _require(
            gen1_before["adaptive"]["enabled"] is True
            and gen1_before["adaptive"]["mode"] == "adaptive_clock",
            "demo_gen1_adaptive_pipeline_missing",
        )
        gen_metrics.append({"name": "gen1_active", **gen1_before})

        route = record(device.switch_route("route-b", token1))
        check_cleanup(route, expect_active=True)
        _require(
            route["terminal_receipt"]["state"] == "interrupted"
            and route["terminal_receipt"]["reason"] == "route_switch",
            "demo_route_switch_receipt_wrong",
        )
        token2 = route["token"]
        _require(token2.generation > token1.generation, "demo_gen_not_monotonic")
        try:
            device.push_input(b"\x00\x00", token=token1)
        except DeviceVoiceError as exc:
            stale_checks["old_token_push"] = exc.code
        else:
            raise RuntimeError("demo_stale_token_accepted")
        for name, action in (
            (
                "old_token_advance",
                lambda: device.advance_output(10, token=token1),
            ),
            (
                "old_handle_append",
                lambda: device.append_text_segment(
                    "LATE", "late-seg", handle=handle1
                ),
            ),
            (
                "old_handle_end",
                lambda: device.end_text_input(handle=handle1),
            ),
        ):
            try:
                action()
            except DeviceVoiceError as exc:
                stale_checks[name] = exc.code
            else:
                raise RuntimeError("demo_stale_control_accepted")
        _require(
            stale_checks.get("old_token_push") == "stale_generation"
            and stale_checks.get("old_token_advance") == "stale_generation"
            and stale_checks.get("old_handle_append")
            == "stale_playback_handle"
            and stale_checks.get("old_handle_end")
            == "stale_playback_handle",
            "demo_stale_rejection_codes_wrong",
        )

        # Generation 2: fresh route/session, old content not replayed; then
        # explicit stop while active and explicit fresh start.
        remote2, mic2 = _fixture(41, 40)
        remote_holder["remote"] = remote2
        handle2 = start_turn_for(
            token2, "v13-gen2-turn", "SYNTH_V13_GEN2", "gen2-seg"
        )
        stream2 = _Stream(device, token2, mic2)
        events2 = stream2.advance_ticks(20)
        gen2_before = gen_snapshot(token2, events2)
        _require(
            device.active_playback_handle is not None,
            "demo_gen2_playback_not_active",
        )
        _require(
            int(gen2_before["duplex"]["rendered_24k_frames_total"] or 0)
            > 0
            and int(gen2_before["duplex"]["echo_processed_frames"] or 0)
            > 0,
            "demo_gen2_not_rendering",
        )
        _require(
            all(
                getattr(event, "turn_id", None) != "v13-gen1-turn"
                for event in events2
            ),
            "demo_gen2_replayed_old_turn",
        )
        gen_metrics.append({"name": "gen2_recovered", **gen2_before})
        stop2 = record(device.stop(token2))
        check_cleanup(stop2, expect_active=True)
        _require(
            stop2["terminal_receipt"]["state"] == "cancelled"
            and stop2["terminal_receipt"]["reason"] == "device_stopped",
            "demo_stop_receipt_wrong",
        )
        _require(
            device.state == "stopped" and device.active_playback_handle is None,
            "demo_stop_state_wrong",
        )
        duplicate_stop = record(device.stop(stop2["token"]))
        _require(
            duplicate_stop["duplicate"] is True
            and duplicate_stop["terminal_receipt"] is None,
            "demo_duplicate_stop_wrong",
        )
        _require(device.current_mouth == 0.0, "demo_lip_not_zero_after_stop")
        start3 = record(device.start())
        token3 = start3["token"]
        _require(
            token3.generation > token2.generation, "demo_gen3_not_monotonic"
        )

        # Generation 3: system interrupt start (duplicate idempotent) and
        # explicit end -> fresh generation 4.
        remote3, mic3 = _fixture(53, 12)
        remote_holder["remote"] = remote3
        start_turn_for(
            token3, "v13-gen3-turn", "SYNTH_V13_GEN3", "gen3-seg"
        )
        stream3 = _Stream(device, token3, mic3)
        stream3.advance_ticks(5)
        _require(
            device.active_playback_handle is not None,
            "demo_gen3_playback_not_active",
        )
        interrupt_start = record(
            device.system_interrupt_start(token3, "v13_demo_interrupt")
        )
        check_cleanup(interrupt_start, expect_active=True)
        _require(
            interrupt_start["state"] == "interrupted"
            and interrupt_start["terminal_receipt"]["state"] == "interrupted",
            "demo_interrupt_start_wrong",
        )
        interrupt_token = interrupt_start["token"]
        duplicate_interrupt = record(
            device.system_interrupt_start(
                interrupt_token, "v13_demo_interrupt"
            )
        )
        _require(
            duplicate_interrupt["duplicate"] is True
            and duplicate_interrupt["terminal_receipt"] is None
            and duplicate_interrupt["token"] == interrupt_token,
            "demo_duplicate_interrupt_wrong",
        )
        try:
            device.push_input(b"\x00\x00", token=token3)
        except DeviceVoiceError as exc:
            stale_checks["interrupted_old_token"] = exc.code
        else:
            raise RuntimeError("demo_interrupt_old_token_accepted")
        interrupt_end = record(device.system_interrupt_end(interrupt_token))
        token4 = interrupt_end["token"]
        _require(
            token4.generation > interrupt_token.generation
            and device.state == "running",
            "demo_interrupt_end_wrong",
        )
        try:
            device.system_interrupt_end(interrupt_token)
        except DeviceVoiceError as exc:
            stale_checks["stale_interrupt_end"] = exc.code
        else:
            raise RuntimeError("demo_stale_interrupt_end_accepted")
        _require(
            stale_checks["stale_interrupt_end"] == "stale_generation",
            "demo_stale_interrupt_code_wrong",
        )

        # Generation 4: device lost + duplicate + explicit recover -> gen5.
        remote4, mic4 = _fixture(61, 12)
        remote_holder["remote"] = remote4
        start_turn_for(
            token4, "v13-gen4-turn", "SYNTH_V13_GEN4", "gen4-seg"
        )
        stream4 = _Stream(device, token4, mic4)
        stream4.advance_ticks(5)
        lost = record(device.device_lost(token4, "v13_demo_device_lost"))
        check_cleanup(lost, expect_active=True)
        _require(
            lost["state"] == "error"
            and lost["failure_code"] == "device_lost"
            and lost["terminal_receipt"]["state"] == "interrupted",
            "demo_device_lost_wrong",
        )
        error_token4 = lost["token"]
        duplicate_lost = record(device.device_lost(error_token4))
        _require(
            duplicate_lost["duplicate"] is True
            and duplicate_lost["terminal_receipt"] is None,
            "demo_duplicate_lost_wrong",
        )
        try:
            device.system_interrupt_end(error_token4)
        except DeviceVoiceError as exc:
            stale_checks["lost_token_resume"] = exc.code
        else:
            raise RuntimeError("demo_lost_token_resume_accepted")
        recover5 = record(device.recover(error_token4))
        token5 = recover5["token"]
        _require(
            device.state == "running"
            and token5.generation > error_token4.generation,
            "demo_recover5_wrong",
        )

        # Generation 5: unsupported format change must reject and safely stop
        # old session/resources; explicit recover -> gen6.
        remote5, mic5 = _fixture(67, 12)
        remote_holder["remote"] = remote5
        start_turn_for(
            token5, "v13-gen5-turn", "SYNTH_V13_GEN5", "gen5-seg"
        )
        stream5 = _Stream(device, token5, mic5)
        stream5.advance_ticks(5)
        try:
            device.format_change(
                token5, input_format=PcmFormat(sample_rate=48000)
            )
        except DeviceVoiceError as exc:
            _require(
                exc.code == "format_unsupported"
                and exc.transition is not None,
                "demo_format_reject_code_wrong",
            )
            format_reject = record(exc.transition)
        else:
            raise RuntimeError("demo_unsupported_format_accepted")
        check_cleanup(format_reject, expect_active=True)
        _require(
            format_reject["state"] == "error"
            and format_reject["failure_code"] == "format_unsupported"
            and format_reject["terminal_receipt"]["state"] == "interrupted",
            "demo_format_reject_state_wrong",
        )
        error_token5 = device.token
        _require(error_token5 is not None, "demo_error_token_missing")
        try:
            device.push_input(b"\x00\x00", token=token5)
        except DeviceVoiceError as exc:
            stale_checks["format_old_token"] = exc.code
        else:
            raise RuntimeError("demo_format_old_token_accepted")
        recover6 = record(device.recover(error_token5))
        token6 = recover6["token"]

        # Generation 6: clock regression safely stops old session; recover.
        remote6, mic6 = _fixture(71, 12)
        remote_holder["remote"] = remote6
        start_turn_for(
            token6, "v13-gen6-turn", "SYNTH_V13_GEN6", "gen6-seg"
        )
        _push_odd(device, token6, mic6[0])
        device.advance_output(10, token=token6, device_clock_ms=10)
        try:
            device.advance_output(10, token=token6, device_clock_ms=5)
        except DeviceVoiceError as exc:
            _require(
                exc.code == "clock_regression"
                and exc.transition is not None,
                "demo_clock_regression_code_wrong",
            )
            clock_regression = record(exc.transition)
        else:
            raise RuntimeError("demo_clock_regression_accepted")
        check_cleanup(clock_regression, expect_active=True)
        _require(
            clock_regression["state"] == "error"
            and clock_regression["failure_code"] == "clock_regression",
            "demo_clock_regression_state_wrong",
        )
        recover7 = record(device.recover(device.token))
        token7 = recover7["token"]

        # Generation 7: clock big jump safely stops old session; recover.
        remote7, mic7 = _fixture(73, 12)
        remote_holder["remote"] = remote7
        start_turn_for(
            token7, "v13-gen7-turn", "SYNTH_V13_GEN7", "gen7-seg"
        )
        _push_odd(device, token7, mic7[0])
        device.advance_output(10, token=token7, device_clock_ms=10)
        try:
            device.advance_output(10, token=token7, device_clock_ms=100000)
        except DeviceVoiceError as exc:
            _require(
                exc.code == "clock_jump"
                and exc.transition is not None,
                "demo_clock_jump_code_wrong",
            )
            clock_jump = record(exc.transition)
        else:
            raise RuntimeError("demo_clock_jump_accepted")
        check_cleanup(clock_jump, expect_active=True)
        _require(
            clock_jump["state"] == "error"
            and clock_jump["failure_code"] == "clock_jump",
            "demo_clock_jump_state_wrong",
        )
        recover8 = record(device.recover(device.token))
        token8 = recover8["token"]

        # Generation 8: a first short turn completes (actual end-to-end
        # completion + consumption + echo + lip), then a second active turn
        # is interrupted -> revoke -> close; old resume cannot revive.
        remote8, mic8 = _fixture(79, 12, source_ticks=4)
        remote_holder["remote"] = remote8
        start_turn_for(
            token8, "v13-gen8-turn", "SYNTH_V13_GEN8", "gen8-seg"
        )
        stream8 = _Stream(device, token8, mic8)
        events8 = stream8.advance_ticks(8)
        while (
            device.active_playback_handle is not None
            and stream8.tick < len(mic8)
        ):
            events8.extend(stream8.advance_ticks(1))
        _require(
            device.active_playback_handle is None
            and device.diagnostics()["counters"]["turns_completed"] >= 1,
            "demo_gen8_completed_turn_missing",
        )
        start_turn_for(
            token8,
            "v13-gen8-active-turn",
            "SYNTH_V13_GEN8_ACTIVE",
            "gen8-active-seg",
        )
        events8.extend(stream8.advance_ticks(1))
        _require(
            device.active_playback_handle is not None,
            "demo_gen8_active_turn_missing",
        )
        gen8_before = gen_snapshot(token8, events8)
        _require(
            int(gen8_before["duplex"]["rendered_24k_frames_total"] or 0)
            > 0
            and int(gen8_before["duplex"]["echo_processed_frames"] or 0)
            > 0
            and gen8_before["events"]["lip_audio_count"] > 0,
            "demo_gen8_media_missing",
        )
        gen_metrics.append({"name": "gen8_final_media", **gen8_before})
        interrupt8 = record(
            device.system_interrupt_start(token8, "v13_demo_pre_revoke")
        )
        check_cleanup(interrupt8, expect_active=True)
        interrupted8_token = interrupt8["token"]
        revoked = record(device.revoke("v13_demo_revoke"))
        _require(
            revoked["state"] == "revoked"
            and device.revoked is True
            and revoked["terminal_receipt"] is None,
            "demo_revoke_wrong",
        )
        duplicate_revoke = record(device.revoke("v13_demo_revoke"))
        _require(
            duplicate_revoke["duplicate"] is True,
            "demo_duplicate_revoke_wrong",
        )
        try:
            device.system_interrupt_end(interrupted8_token)
        except DeviceVoiceError as exc:
            stale_checks["revoked_resume"] = exc.code
        else:
            raise RuntimeError("demo_revoked_resume_accepted")
        _require(
            device.state == "revoked"
            and stale_checks["revoked_resume"] == "revoked",
            "demo_revoked_resume_state_wrong",
        )
        closed = record(device.close())
        _require(
            closed["state"] == "closed" and device.closed is True,
            "demo_close_wrong",
        )
        duplicate_close = record(device.close())
        _require(
            duplicate_close["duplicate"] is True and device.closed is True,
            "demo_duplicate_close_wrong",
        )
        try:
            device.push_input(b"\x00\x00", token=token8)
        except DeviceVoiceError as exc:
            stale_checks["closed_old_token"] = exc.code
        else:
            raise RuntimeError("demo_closed_old_token_accepted")
        _require(
            stale_checks["closed_old_token"] == "closed",
            "demo_closed_old_token_code_wrong",
        )

        diagnostics = device.diagnostics()
        counters = diagnostics["counters"]
        _require(
            diagnostics["active_session"] is False
            and counters["session_creations"]
            == counters["session_closures"]
            == 8
            and counters["cleanup_errors"] == 0
            and counters["stale_token_rejections"] >= 4
            and counters["stale_handle_rejections"] >= 2
            and counters["format_rejections"] >= 1,
            "demo_diagnostics_gate_failed",
        )
        _require(
            diagnostics["histories"]["transition_history"]
            <= diagnostics["histories"]["transition_history_capacity"]
            and diagnostics["histories"]["terminal_receipts"]
            <= diagnostics["histories"]["terminal_receipts_capacity"]
            and diagnostics["histories"]["recent_errors"]
            <= diagnostics["histories"]["recent_errors_capacity"],
            "demo_histories_unbounded",
        )
        _require(
            counters["turns_interrupted"] >= 7
            and counters["turns_cancelled"] >= 1
            and counters["turns_completed"] >= 1
            and diagnostics["metrics"]["consumed_frames_total"] > 0
            and diagnostics["metrics"]["lip_audio_events_total"] > 0
            and diagnostics["metrics"]["lip_reset_events_total"] > 0,
            "demo_effective_playback_gate_failed",
        )
        _require(
            device.current_mouth == 0.0
            and device.buffered_samples == 0
            and device.pending_odd_bytes == 0,
            "demo_final_media_state_not_clear",
        )
        summary = {
            "schema": DEMO_SUMMARY_SCHEMA,
            "backend": backend,
            "generations": 8,
            "sessions_created": counters["session_creations"],
            "sessions_closed": counters["session_closures"],
            "transitions_recorded": len(transitions),
            "transition_summaries": transitions,
            "generations_media": gen_metrics,
            "stale_checks": stale_checks,
            "counts": {
                "route_switches": counters["route_switches"],
                "reconnects": counters["reconnects"],
                "stops": counters["stops"],
                "starts": counters["starts"],
                "interrupt_starts": counters["interrupt_starts"],
                "interrupt_ends": counters["interrupt_ends"],
                "device_lost_events": counters["device_lost_events"],
                "recoveries": counters["recoveries"],
                "format_rejections": counters["format_rejections"],
                "clock_regressions": counters["clock_regressions"],
                "clock_jumps": counters["clock_jumps"],
                "revokes": counters["revokes"],
                "closes": counters["closes"],
                "duplicate_events": counters["duplicate_events"],
                "turns_started": counters["turns_started"],
                "turns_completed": counters["turns_completed"],
                "turns_interrupted": counters["turns_interrupted"],
                "turns_cancelled": counters["turns_cancelled"],
                "turns_failed": counters["turns_failed"],
                "terminal_receipts_total": counters[
                    "terminal_receipts_total"
                ],
                "stale_token_rejections": counters[
                    "stale_token_rejections"
                ],
                "stale_handle_rejections": counters[
                    "stale_handle_rejections"
                ],
                "lip_audio_events": counters["lip_audio_events"],
                "lip_reset_events": counters["lip_reset_events"],
            },
            "metrics": {
                "consumed_frames_total": diagnostics["metrics"][
                    "consumed_frames_total"
                ],
                "lip_max_value": diagnostics["lip_max_value"],
                "rendered_24k_frames_cleaned_total": diagnostics["metrics"][
                    "rendered_24k_frames_cleaned_total"
                ],
                "reference_16k_frames_cleaned_total": diagnostics["metrics"][
                    "reference_16k_frames_cleaned_total"
                ],
                "echo_processed_frames_cleaned_total": diagnostics["metrics"][
                    "echo_processed_frames_cleaned_total"
                ],
                "accepted_samples_cleaned_total": diagnostics["metrics"][
                    "accepted_samples_cleaned_total"
                ],
                "retired_samples_cleaned_total": diagnostics["metrics"][
                    "retired_samples_cleaned_total"
                ],
                "dropped_queued_samples_cleaned_total": diagnostics["metrics"][
                    "dropped_queued_samples_cleaned_total"
                ],
            },
            "histories": diagnostics["histories"],
            "cleanup": {
                "device_closed": device.closed,
                "active_session": diagnostics["active_session"],
                "session_creations": counters["session_creations"],
                "session_closures": counters["session_closures"],
                "cleanup_errors": counters["cleanup_errors"],
                "final_mouth": round(device.current_mouth, 6),
                "buffered_samples": device.buffered_samples,
                "pending_odd_bytes": device.pending_odd_bytes,
                "transport_factories": transport_stats,
                "frame_observer_frames": observer_stats["frames"],
                "frame_observer_by_kind": observer_stats["by_kind"],
                "all_transitions_cleaned": all(
                    int(item["cleanup"].get("close_errors") or 0) == 0
                    and item["cleanup"].get("cleanup_ok") is True
                    and item["cleanup"].get("cleanup_failed") is False
                    and (
                        item["cleanup"].get("session_closed") is True
                        or item["cleanup"].get("no_active_session") is True
                    )
                    for item in transitions
                ),
            },
        }
    finally:
        if not device.closed:
            try:
                device.close()
            except Exception:
                pass
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": True,
        "backend": backend,
        "summary": summary,
    }


def _unavailable_report(backend: str, code: str) -> Dict[str, object]:
    return {
        "schema": DEMO_REPORT_SCHEMA,
        "ok": False,
        "backend": backend,
        "error": code,
        "summary": None,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="V13 device lifecycle/recovery offline demo"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--offline-only",
        action="store_true",
        help="run pure-Python silent rendered path (default)",
    )
    mode.add_argument(
        "--require-native",
        action="store_true",
        help="require V06 native offline AVFoundation rendering; exit 3 on failure",
    )
    parser.add_argument(
        "--helper-path",
        default=None,
        help="optional V06 native helper path (requires --require-native)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit sanitized JSON report"
    )
    args = parser.parse_args(argv)
    if args.helper_path is not None and not args.require_native:
        parser.error("--helper-path requires --require-native")
    backend = "v06_native_silent" if args.require_native else "python_silent"
    exit_code = 0
    try:
        report = run_device_demo(
            backend=backend, helper_path=args.helper_path
        )
    except DeviceVoiceError as exc:
        report = _unavailable_report(backend, exc.code)
        exit_code = 3 if args.require_native else 1
    except (NativeAudioUnavailableError, NativeAudioError) as exc:
        report = _unavailable_report(
            backend, getattr(exc, "code", None) or "native_error"
        )
        exit_code = 3 if args.require_native else 1
    except Exception:
        report = _unavailable_report(backend, "demo_validation_failed")
        exit_code = 3 if args.require_native else 1
    if args.json:
        print(json.dumps(report, ensure_ascii=False, sort_keys=True))
    else:
        if report.get("ok"):
            s = report["summary"]
            print(
                "V13 device demo OK: backend=%s generations=%d "
                "transitions=%d consumed_frames=%d echo_frames=%d "
                "turns_completed=%d turns_interrupted=%d cleanup_errors=%d"
                % (
                    backend,
                    int(s["generations"]),
                    int(s["transitions_recorded"]),
                    int(s["metrics"]["consumed_frames_total"]),
                    int(
                        s["metrics"][
                            "echo_processed_frames_cleaned_total"
                        ]
                    ),
                    int(s["counts"]["turns_completed"]),
                    int(s["counts"]["turns_interrupted"]),
                    int(s["cleanup"]["cleanup_errors"]),
                )
            )
        else:
            print(
                "V13 device demo failed: backend=%s error=%s"
                % (backend, report.get("error"))
            )
            exit_code = exit_code or 1
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
