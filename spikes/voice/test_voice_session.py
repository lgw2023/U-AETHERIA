"""V09 VoiceSession regression tests (synthetic PCM, scripted ASR/TTS only)."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Dict, List, Optional

from audio_input import VadConfig, VadEvent
from demo_v09_voice_session import run_voice_session_demo
from echo_canceller import DuplexEchoSuppressor
from native_audio import (
    DEFAULT_HELPER_PATH,
    MacOSNativeAudioOutput,
    NativeAudioUnavailableError,
)
from lip_timeline import LipSyncProcessor
from simulated_transport import SimulatedTransport
from streaming_asr import (
    AsrConfig,
    AsrScript,
    ScriptedAsrTransport,
)
from voice_engine import (
    IncrementalStreamError,
    PcmFormat,
    SegmentSpec,
    StalePlaybackError,
)
from voice_session import (
    MAX_ADVANCE_MS,
    VOICE_SESSION_EVENT_TYPES,
    VoiceSession,
    VoiceSessionError,
)


def tone_pcm(
    sample_rate: int,
    duration_ms: int,
    *,
    frequency: float = 440.0,
    amplitude: float = 0.4,
) -> bytes:
    frames = sample_rate * duration_ms // 1000
    values = [
        int(round(math.sin(2 * math.pi * frequency * i / sample_rate) * amplitude * 32768))
        for i in range(frames)
    ]
    return struct.pack(f"<{frames}h", *values)


def utterance_pcm(sample_rate: int = 16000) -> bytes:
    return tone_pcm(sample_rate, 220, amplitude=0.42) + bytes(
        sample_rate * 100 // 1000 * 2
    )


def tts_factory(
    duration_ms: int = 120, frequency: float = 520.0
):
    def factory(segment: SegmentSpec, fmt: PcmFormat) -> bytes:
        return tone_pcm(
            fmt.sample_rate,
            duration_ms,
            frequency=frequency + (segment.seq % 2) * 80.0,
            amplitude=0.3,
        )

    return factory


def vad_config() -> VadConfig:
    return VadConfig(
        onset_frames=2,
        min_silence_ms=60,
        pre_roll_ms=40,
        max_utterance_ms=2000,
    )


def make_session(
    scripts: Optional[List[AsrScript]] = None,
    *,
    audio_ms: int = 120,
    auto_emit: bool = True,
    session_kwargs: Optional[Dict[str, object]] = None,
) -> tuple:
    if scripts is None:
        scripts = [
            AsrScript(
                partials=("SYNTHETIC_PARTIAL_1",),
                final="SYNTHETIC_FINAL_1",
            )
        ]
    asr = ScriptedAsrTransport(scripts, auto_emit=auto_emit)
    tts = SimulatedTransport(chunk_ms=20, audio_factory=tts_factory(audio_ms))
    kwargs: Dict[str, object] = {
        "asr_transport": asr,
        "tts_transport": tts,
        "vad_config": vad_config(),
        "character_id": "synthetic-character",
        "session_id": "test-session",
        "scope_id": "test-scope",
        "voice_enabled": True,
        "lip_capable": True,
    }
    if session_kwargs:
        kwargs.update(session_kwargs)
    session = VoiceSession(**kwargs)
    return session, asr, tts


class VoiceSessionEndToEndTests(unittest.TestCase):
    def test_handle_ownership_cross_session_reuse_and_control_filters(self) -> None:
        session_a, _, tts_a = make_session(
            scripts=[AsrScript()],
            audio_ms=60,
            session_kwargs={"session_id": "same-session", "scope_id": "same-scope"},
        )
        session_b, _, tts_b = make_session(
            scripts=[AsrScript()],
            audio_ms=60,
            session_kwargs={"session_id": "same-session", "scope_id": "same-scope"},
        )
        try:
            handle_a = session_a.start_text_turn("shared-business-id")
            handle_b = session_b.start_text_turn("shared-business-id")
            self.assertEqual(handle_a, handle_b)
            self.assertIsNot(handle_a, handle_b)
            self.assertIs(session_a.active_playback_handle, handle_a)
            self.assertIs(session_a.active_playback_handle, handle_a)
            self.assertIs(session_b.active_playback_handle, handle_b)
            self.assertIsNot(session_a.playback_engine.active_handle, handle_a)
            # Owned active-getter object works; foreign/engine-fresh objects fail.
            session_a.append_text_segment(
                "A_SEG1", "a1", handle=session_a.active_playback_handle
            )
            for bad in (handle_b, session_a.playback_engine.active_handle):
                with self.assertRaises(StalePlaybackError):
                    session_a.append_text_segment("BAD", handle=bad)
                with self.assertRaises(StalePlaybackError):
                    session_a.end_text_input(handle=bad)
                self.assertFalse(session_a.cancel_playback("bad", handle=bad))
                self.assertFalse(session_a.interrupt_playback("bad", handle=bad))
            self.assertIs(session_a.active_playback_handle, handle_a)
            session_a.append_text_segment("A_SEG2", "a2", handle=handle_a)
            tts_a.deliver_all()
            self.assertTrue(session_a.end_text_input(handle=handle_a))
            session_a.advance(200)
            self.assertEqual(session_a.turn_receipts[-1].state, "completed")
            self.assertIsNone(session_a.active_playback_handle)

            # B's segment, seal, and control remain unaffected by wrong handles.
            session_b.append_text_segment("B_SEG1", "b1", handle=handle_b)
            for bad in (handle_a, session_b.playback_engine.active_handle):
                with self.assertRaises(StalePlaybackError):
                    session_b.append_text_segment("BAD", handle=bad)
                with self.assertRaises(StalePlaybackError):
                    session_b.end_text_input(handle=bad)
                self.assertFalse(session_b.cancel_playback("bad", handle=bad))
                self.assertFalse(session_b.interrupt_playback("bad", handle=bad))
            self.assertIs(session_b.active_playback_handle, handle_b)
            session_b.append_text_segment("B_SEG2", "b2", handle=handle_b)
            tts_b.deliver_all()
            self.assertTrue(session_b.end_text_input(handle=handle_b))
            session_b.advance(20)
            self.assertTrue(
                session_b.cancel_playback("cancel_with_handle", handle=handle_b)
            )
            self.assertEqual(session_b.turn_receipts[-1].state, "cancelled")
            self.assertEqual(
                session_b.turn_receipts[-1].playback_id, handle_b.playback_id
            )
            # Old handle is stale after terminal state.
            with self.assertRaises(StalePlaybackError):
                session_b.append_text_segment("OLD", handle=handle_b)
            with self.assertRaises(StalePlaybackError):
                session_b.end_text_input(handle=handle_b)
            self.assertFalse(session_b.cancel_playback("old", handle=handle_b))
            self.assertFalse(session_b.interrupt_playback("old", handle=handle_b))

            handle_b2 = session_b.start_text_turn("shared-business-id")
            self.assertNotEqual(handle_b2, handle_b)
            self.assertIsNot(handle_b2, handle_b)
            self.assertIs(session_b.active_playback_handle, handle_b2)
            session_b.append_text_segment("NEW", "new", handle=handle_b2)
            for bad in (handle_b, session_b.playback_engine.active_handle):
                with self.assertRaises(StalePlaybackError):
                    session_b.append_text_segment("OLD", handle=bad)
                with self.assertRaises(StalePlaybackError):
                    session_b.end_text_input(handle=bad)
                self.assertFalse(session_b.cancel_playback("old", handle=bad))
                self.assertFalse(session_b.interrupt_playback("old", handle=bad))
            self.assertIs(session_b.active_playback_handle, handle_b2)
            tts_b.deliver_all()
            self.assertTrue(session_b.end_text_input(handle=handle_b2))
            session_b.advance(20)
            self.assertTrue(
                session_b.interrupt_playback("interrupt_with_handle", handle=handle_b2)
            )
            self.assertEqual(session_b.turn_receipts[-1].state, "interrupted")
            self.assertEqual(
                session_b.turn_receipts[-1].playback_id, handle_b2.playback_id
            )

            # No-handle control keeps explicit current-turn semantics.
            session_b.start_text_turn("no-handle-turn")
            session_b.append_text_segment("NO_HANDLE", "nh")
            tts_b.deliver_all()
            session_b.end_text_input()
            session_b.advance(10)
            self.assertTrue(session_b.cancel_playback("current_cancel"))
            self.assertEqual(session_b.turn_receipts[-1].turn_id, "no-handle-turn")
            self.assertEqual(session_b.turn_receipts[-1].state, "cancelled")
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "stale_playback"
                    for e in session_b.events
                )
            )
        finally:
            session_a.close()
            session_b.close()

    def test_input_transcript_explicit_text_playback_receipts_and_lip(self) -> None:
        session, asr, tts = make_session()
        try:
            fed = session.feed_input_pcm(utterance_pcm())
            self.assertTrue(fed)
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.turn_receipts, [])
            transcripts = [e for e in session.events if e.type == "transcript"]
            self.assertEqual(
                [e.text for e in transcripts],
                ["SYNTHETIC_PARTIAL_1", "SYNTHETIC_FINAL_1"],
            )
            self.assertEqual(
                [(e.state, e.is_final, e.terminal) for e in transcripts],
                [
                    ("partial", False, False),
                    ("completed", True, True),
                ],
            )
            self.assertEqual(session.now_ms, 0)
            self.assertEqual(session.playback_engine.now_ms, 0)
            self.assertEqual(session.diagnostics()["asr"]["now_ms"], 0)

            handle = session.start_text_turn("turn-1")
            self.assertEqual(handle.playback_id, 1)
            session.append_text_segment("SECRET_SUBMITTED_TEXT_1", "seg-1")
            self.assertEqual(tts.deliver_all(), 7)  # 6 audio chunks (20 ms) + end
            advanced = session.advance(40)
            self.assertTrue(any(e.type == "lip" for e in advanced))
            self.assertGreater(session.current_mouth, 0.0)
            session.append_text_segment("SECRET_SUBMITTED_TEXT_2", "seg-2")
            self.assertEqual(tts.deliver_all(), 7)
            self.assertTrue(session.end_text_input())
            self.assertFalse(session.end_text_input())  # idempotent duplicate seal
            session.advance(300)
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.now_ms, 340)
            self.assertEqual(session.playback_engine.now_ms, 340)
            self.assertEqual(session.diagnostics()["asr"]["now_ms"], 340)
            self.assertEqual(session.current_mouth, 0.0)
            receipts = session.turn_receipts
            self.assertEqual(len(receipts), 1)
            receipt = receipts[0]
            self.assertEqual(receipt.state, "completed")
            self.assertEqual(receipt.reason, "completed")
            self.assertEqual(receipt.consumed_frames, 2 * 120 * 24)
            self.assertEqual(receipt.received_bytes, receipt.consumed_bytes)
            segments = [
                e for e in session.events
                if e.type == "segment_receipt" and e.terminal
            ]
            self.assertEqual({e.segment_id for e in segments}, {"seg-1", "seg-2"})
            lip_events = [e for e in session.events if e.type == "lip"]
            self.assertTrue(lip_events)
            self.assertGreater(max(e.lip_value or 0.0 for e in lip_events), 0.0)
            self.assertEqual(lip_events[-1].state, "reset")
            self.assertEqual(lip_events[-1].reason, "completed")
            self.assertEqual(lip_events[-1].lip_value, 0.0)
            self.assertEqual(
                [e.state for e in lip_events if e.playback_id == handle.playback_id][-1],
                "reset",
            )
            self.assertTrue(all(e.type in VOICE_SESSION_EVENT_TYPES for e in session.events))
            self.assertEqual([e for e in session.events if e.type == "error"], [])
            # Upstream submitted TTS text is not echoed into engineering events.
            serialized = json.dumps(
                [e.to_dict() for e in session.events], ensure_ascii=False
            )
            self.assertNotIn("SECRET_SUBMITTED_TEXT_1", serialized)
            self.assertNotIn("SECRET_SUBMITTED_TEXT_2", serialized)
            self.assertNotIn('"pcm"', serialized)
            # V08 timeline/fixture are real and terminal zero.
            timeline = session.export_lip_timeline()
            self.assertTrue(timeline["window"]["complete"])
            self.assertEqual(timeline["points"][-1]["value"], 0.0)
            fixture = session.export_lip_fixture(fps=30)
            self.assertEqual(fixture["timeline"][-1]["value"], 0.0)
            self.assertIn("render_time_error_bound_ms", fixture["error_bounds"])
            # Draining unread does not remove retained history.
            self.assertTrue(session.drain_events())
            self.assertEqual(session.drain_events(), [])
            self.assertTrue(session.events)
        finally:
            session.close()
        self.assertTrue(session.closed)
        self.assertTrue(asr.closed)
        self.assertTrue(tts.closed)
        self.assertTrue(session.lip_processor.closed)

    def test_on_event_callback_errors_and_reentrancy_are_contained(self) -> None:
        holder: Dict[str, object] = {"session": None, "mutations": 0, "codes": []}

        def on_event(event: object) -> None:
            if event.type == "vad" and event.state == "speech_start":
                holder["mutations"] += 1
                try:
                    holder["session"].start_text_turn("callback-turn")
                except VoiceSessionError as exc:
                    holder["codes"].append(exc.code)
                raise RuntimeError("caller callback failure")

        session, asr, tts = make_session(session_kwargs={"on_event": on_event})
        holder["session"] = session
        try:
            fed = session.feed_input_pcm(utterance_pcm())
            self.assertTrue(fed)
            self.assertEqual(holder["mutations"], 1)
            self.assertEqual(holder["codes"], ["callback_reentrant"])
            self.assertIsNone(session.active_playback_handle)
            self.assertGreaterEqual(session.diagnostics()["event_callback_errors"], 1)
            self.assertTrue(
                any(e.type == "transcript" and e.is_final for e in session.events)
            )
        finally:
            session.close()

    def test_barge_in_interrupt_recovery_and_stale_handle(self) -> None:
        session, asr, tts = make_session(
            scripts=[
                AsrScript(partials=("U1",), final="FINAL_1"),
                AsrScript(partials=("U2",), final="FINAL_2"),
            ],
            audio_ms=300,
            session_kwargs={"barge_in_enabled": True},
        )
        try:
            session.feed_input_pcm(utterance_pcm())
            self.assertIsNone(session.active_playback_handle)
            first = session.start_text_turn("business-turn", arm_barge_in=True)
            self.assertEqual(first.playback_id, 1)
            old_binding = session.barge_in_controller.binding
            session.append_text_segment("SYNTHETIC_FIRST", "first")
            tts.deliver_all()
            session.end_text_input()
            session.advance(60)
            self.assertGreater(session.current_mouth, 0.0)
            self.assertEqual(session.barge_in_controller.binding.playback_id, 1)

            text_before = len([e for e in session.events if e.type == "transcript"])
            fed = session.feed_input_pcm(utterance_pcm())
            self.assertTrue(any(e.type == "barge_in" for e in fed))
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            receipt_interrupted = session.turn_receipts[-1]
            self.assertEqual(receipt_interrupted.state, "interrupted")
            self.assertEqual(receipt_interrupted.reason, "barge_in")
            self.assertEqual(receipt_interrupted.turn_id, "business-turn")
            self.assertEqual(receipt_interrupted.playback_id, 1)
            new_transcripts = [
                e for e in session.events[text_before:]
                if e.type == "transcript" and e.text == "FINAL_2"
            ]
            self.assertTrue(new_transcripts)
            barge_events = [e for e in session.events if e.type == "barge_in"]
            self.assertEqual(
                (barge_events[-1].state, barge_events[-1].reason, barge_events[-1].turn_id),
                ("interrupted", "interrupted", "business-turn"),
            )

            recovery = session.start_text_turn(
                "business-turn", arm_barge_in=True
            )
            self.assertEqual(recovery.turn_id, "business-turn")
            self.assertGreater(recovery.playback_id, first.playback_id)
            self.assertEqual(
                session.barge_in_controller.binding.playback_id,
                recovery.playback_id,
            )
            session.append_text_segment("SYNTHETIC_RECOVERY", "recovery")
            tts.deliver_all()
            session.end_text_input()
            # A late event carrying the old barge-in binding is stale while the
            # new recovery generation is active and cannot interrupt it.
            stale_result = session.barge_in_controller.on_vad_event(
                old_binding,
                VadEvent(
                    type="speech_start",
                    utterance_id=99,
                    input_generation=1,
                    sample_rate=16000,
                    start_sample=0,
                    end_sample=160,
                    start_ms=0.0,
                    end_ms=10.0,
                ),
            )
            self.assertEqual(stale_result.action, "ignored")
            self.assertEqual(stale_result.reason, "stale_binding")
            self.assertIsNotNone(session.active_playback_handle)
            session.advance(350)
            self.assertIsNone(session.active_playback_handle)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            self.assertEqual(session.turn_receipts[-1].turn_id, "business-turn")
            self.assertEqual(session.turn_receipts[-1].playback_id, recovery.playback_id)
            lip_events = [e for e in session.events if e.type == "lip"]
            self.assertEqual(lip_events[-1].lip_value, 0.0)
            self.assertEqual(lip_events[-1].state, "reset")

            # Late event from the old playback generation is dropped.
            receipt_count = len(session.turn_receipts)
            event_count = len(session.events)
            self.assertTrue(tts.emit_chunk(first.playback_id, 0, b"\x00\x00\x01\x00"))
            session.advance(10)
            self.assertGreater(
                session.playback_engine.diagnostics().dropped_events, 0
            )
            self.assertEqual(len(session.turn_receipts), receipt_count)
            self.assertEqual(len(session.events), event_count)
            # A stale upstream handle is rejected and reported without harming state.
            with self.assertRaises(StalePlaybackError):
                session.append_text_segment("STALE", handle=first)
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "stale_playback"
                    for e in session.events
                )
            )
            self.assertEqual(len(session.turn_receipts), receipt_count)
        finally:
            session.close()

    def test_barge_in_disabled_gate_never_interrupts_playback(self) -> None:
        session, asr, tts = make_session(
            scripts=[
                AsrScript(final="PRE"),
                AsrScript(final="INTERJECTION"),
            ],
            audio_ms=300,
            session_kwargs={"barge_in_enabled": False},
        )
        try:
            session.feed_input_pcm(utterance_pcm())
            handle = session.start_text_turn("gate-turn", arm_barge_in=True)
            session.append_text_segment("GATED", "g")
            tts.deliver_all()
            session.end_text_input()
            session.advance(40)
            self.assertIsNotNone(session.active_playback_handle)
            session.feed_input_pcm(utterance_pcm())
            barge_events = [e for e in session.events if e.type == "barge_in"]
            self.assertEqual(barge_events[-1].state, "ignored")
            self.assertEqual(barge_events[-1].reason, "disabled")
            active = session.active_playback_handle
            self.assertIsNotNone(active)
            self.assertEqual(active.playback_id, handle.playback_id)
            session.advance(300)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
        finally:
            session.close()

    def test_cancel_input_disarms_old_barge_in_binding(self) -> None:
        session, asr, tts = make_session(
            scripts=[AsrScript(final="INTERJECT")],
            audio_ms=300,
            session_kwargs={"barge_in_enabled": True},
        )
        try:
            handle = session.start_text_turn("barge-cancel", arm_barge_in=True)
            session.append_text_segment("LONG", "l")
            tts.deliver_all()
            session.end_text_input()
            session.advance(50)
            self.assertGreater(session.current_mouth, 0.0)
            self.assertEqual(
                session.barge_in_controller.binding.playback_id,
                handle.playback_id,
            )
            session.cancel_input("cancel_input")
            self.assertIsNone(session.barge_in_controller.binding)
            # Next confirmed speech onset must not interrupt the active turn.
            session.feed_input_pcm(utterance_pcm())
            self.assertIsNotNone(session.active_playback_handle)
            self.assertEqual(
                session.active_playback_handle.playback_id, handle.playback_id
            )
            self.assertFalse(
                any(
                    e.type == "barge_in" and e.state == "interrupted"
                    for e in session.events
                )
            )
            self.assertTrue(
                any(
                    e.type == "transcript"
                    and e.is_final
                    and e.text == "INTERJECT"
                    for e in session.events
                )
            )
            session.advance(300)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
        finally:
            session.close()


class VoiceSessionCapabilityAndEchoTests(unittest.TestCase):
    def test_explicit_opt_in_defaults_external_lip_and_close_capabilities(self) -> None:
        asr = ScriptedAsrTransport([AsrScript(final="FINAL")], auto_emit=True)
        tts = SimulatedTransport(chunk_ms=20, audio_factory=tts_factory(120))
        session = VoiceSession(
            asr_transport=asr,
            tts_transport=tts,
            vad_config=vad_config(),
            character_id="default-off",
        )
        try:
            self.assertFalse(session.voice_enabled)
            self.assertFalse(session.lip_capable)
            self.assertFalse(session.diagnostics()["voice_enabled"])
            self.assertFalse(session.diagnostics()["lip_capable"])
            with self.assertRaises(VoiceSessionError) as ctx:
                session.feed_input_pcm(utterance_pcm())
            self.assertEqual(ctx.exception.code, "voice_disabled")
            # Text playback remains allowed; refined lip stays closed.
            session.start_text_turn("text-only")
            session.append_text_segment("TEXT", "t")
            tts.deliver_all()
            session.end_text_input()
            session.advance(200)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            self.assertEqual(session.current_mouth, 0.0)
            lip_events = [e for e in session.events if e.type == "lip"]
            self.assertTrue(all((e.lip_value or 0.0) == 0.0 for e in lip_events))
            self.assertFalse(session.diagnostics()["lip"]["active"])
            self.assertFalse(session.diagnostics()["lip"]["lip_capable"])
            self.assertFalse(session.diagnostics()["lip"]["voice_enabled"])
        finally:
            session.close()
        self.assertFalse(session.voice_enabled)
        self.assertFalse(session.lip_capable)
        diag = session.diagnostics()
        self.assertFalse(diag["voice_enabled"])
        self.assertFalse(diag["lip_capable"])
        self.assertFalse(diag["lip"]["lip_capable"])
        self.assertFalse(diag["lip"]["voice_enabled"])
        self.assertFalse(diag["lip"]["active"])
        self.assertEqual(diag["lip"]["current_openness"], 0.0)
        self.assertFalse(diag["echo_enabled"])

        # External enabled V08 processor cannot bypass explicit session gates.
        external = LipSyncProcessor(
            enabled=True,
            voice_enabled=True,
            lip_capable=True,
            scope_id="external",
            character_id="ext-char",
        )
        try:
            for voice_flag, lip_flag in ((False, False), (False, True), (True, False)):
                with self.assertRaises(ValueError):
                    VoiceSession(
                        asr_transport=ScriptedAsrTransport([]),
                        tts_transport=SimulatedTransport(audio_factory=tts_factory()),
                        lip_processor=external,
                        voice_enabled=voice_flag,
                        lip_capable=lip_flag,
                    )
        finally:
            external.close()

        external2 = LipSyncProcessor(
            enabled=True,
            voice_enabled=True,
            lip_capable=True,
            scope_id="external-2",
            character_id="ext-char",
        )
        asr2 = ScriptedAsrTransport([], auto_emit=True)
        tts2 = SimulatedTransport(chunk_ms=20, audio_factory=tts_factory(120))
        gated = VoiceSession(
            asr_transport=asr2,
            tts_transport=tts2,
            vad_config=vad_config(),
            character_id="ext-char",
            lip_processor=external2,
            voice_enabled=True,
            lip_capable=True,
        )
        try:
            gated.start_text_turn("ext-lip-on")
            gated.append_text_segment("OPEN", "o")
            tts2.deliver_all()
            gated.end_text_input()
            gated.advance(200)
            on_lip = [
                e.lip_value for e in gated.events
                if e.type == "lip" and e.playback_id == 1
            ]
            self.assertGreater(max(v or 0.0 for v in on_lip), 0.0)
            gated.set_lip_capable(False)
            self.assertFalse(gated.lip_capable)
            # Even if the external processor is externally re-marked capable,
            # the VoiceSession wrapper gate suppresses lip for new playback.
            external2.set_character("ext-char", lip_capable=True)
            gated.start_text_turn("ext-lip-off")
            gated.append_text_segment("CLOSED", "c")
            tts2.deliver_all()
            gated.end_text_input()
            gated.advance(200)
            self.assertEqual(gated.current_mouth, 0.0)
            off_lip = [
                e.lip_value for e in gated.events
                if e.type == "lip" and e.playback_id == 2
            ]
            self.assertTrue(all((v or 0.0) == 0.0 for v in off_lip))
            self.assertFalse(gated.diagnostics()["lip"]["active"])
        finally:
            gated.close()
        self.assertTrue(external2.closed)
        self.assertFalse(gated.voice_enabled)
        self.assertFalse(gated.lip_capable)

    def test_fixed_tts_asr_profile_validation(self) -> None:
        from simulated_transport import SimulatedTransport
        from streaming_asr import ScriptedAsrTransport

        def build(tts_attr=None, asr_attr=None):
            tts = SimulatedTransport(audio_factory=tts_factory())
            asr = ScriptedAsrTransport([])
            for name, value in (tts_attr or {}).items():
                setattr(tts, name, value)
            for name, value in (asr_attr or {}).items():
                setattr(asr, name, value)
            return tts, asr

        good_tts = {
            "service": "dashscope-cn-beijing",
            "model": "qwen3-tts-flash-realtime",
            "voice": "Momo",
            "endpoint": (
                "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
                "?model=qwen3-tts-flash-realtime"
            ),
        }
        good_asr = {
            "service": "dashscope-cn-beijing",
            "model": "qwen3-asr-flash-realtime",
            "endpoint": (
                "wss://dashscope.aliyuncs.com/api-ws/v1/realtime"
                "?model=qwen3-asr-flash-realtime"
            ),
            "sample_rate": 16000,
        }
        tts, asr = build(good_tts, good_asr)
        session = VoiceSession(
            asr_transport=asr,
            tts_transport=tts,
            vad_config=vad_config(),
            character_id="profile",
        )
        session.close()
        for bad_tts in (
            {"model": "other-model"},
            {"voice": "Other"},
            {"service": "other-region"},
            {"endpoint": "wss://example.invalid/realtime"},
        ):
            tts, asr = build(bad_tts, good_asr)
            with self.assertRaises(ValueError):
                VoiceSession(
                    asr_transport=asr,
                    tts_transport=tts,
                    vad_config=vad_config(),
                )
        for bad_asr in (
            {"model": "other-asr"},
            {"service": "other-region"},
            {"endpoint": "wss://example.invalid/realtime"},
            {"sample_rate": 24000},
        ):
            tts, asr = build(good_tts, bad_asr)
            with self.assertRaises(ValueError):
                VoiceSession(
                    asr_transport=asr,
                    tts_transport=tts,
                    vad_config=vad_config(),
                )

    def test_voice_and_lip_capability_character_gates(self) -> None:
        session, asr, tts = make_session(
            scripts=[
                AsrScript(final="VOICE_BACK"),
                AsrScript(final="SECOND"),
            ],
            audio_ms=120,
            session_kwargs={"voice_enabled": False, "lip_capable": True},
        )
        try:
            with self.assertRaises(VoiceSessionError) as ctx:
                session.feed_input_pcm(utterance_pcm())
            self.assertEqual(ctx.exception.code, "voice_disabled")
            self.assertTrue(
                any(e.type == "error" and e.error_code == "voice_disabled" for e in session.events)
            )
            # Text playback remains possible; lip stays closed while Voice is off.
            handle = session.start_text_turn("gated-text")
            session.append_text_segment("TEXT", "s")
            tts.deliver_all()
            session.end_text_input()
            session.advance(200)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            self.assertEqual(session.current_mouth, 0.0)
            lip_events = [e for e in session.events if e.type == "lip"]
            self.assertTrue(all((e.lip_value or 0.0) == 0.0 for e in lip_events))
            # Enabling Voice requires a new explicit playback binding before lip opens.
            session.set_voice_enabled(True)
            session.feed_input_pcm(utterance_pcm())
            self.assertTrue(
                any(e.type == "transcript" and e.text == "VOICE_BACK" for e in session.events)
            )
            session.start_text_turn("lip-on")
            session.append_text_segment("OPEN", "s")
            tts.deliver_all()
            session.end_text_input()
            session.advance(200)
            lip_values = [
                e.lip_value for e in session.events
                if e.type == "lip" and e.playback_id == 2
            ]
            self.assertGreater(max(v or 0.0 for v in lip_values), 0.0)
            self.assertEqual(lip_values[-1], 0.0)

            session.set_lip_capable(False)
            self.assertFalse(session.lip_capable)
            session.start_text_turn("lip-off")
            session.append_text_segment("CLOSED", "s")
            tts.deliver_all()
            session.end_text_input()
            session.advance(200)
            off_values = [
                e.lip_value for e in session.events
                if e.type == "lip" and e.playback_id == 3
            ]
            self.assertTrue(all((v or 0.0) == 0.0 for v in off_values))
            self.assertEqual(session.current_mouth, 0.0)

            session.set_character("character-b", lip_capable=True)
            self.assertEqual(session.character_id, "character-b")
            self.assertEqual(session.lip_processor.character_id, "character-b")
            session.feed_input_pcm(utterance_pcm())
            session.start_text_turn("char-b-turn")
            session.append_text_segment("CHAR_B", "s")
            tts.deliver_all()
            session.end_text_input()
            session.advance(200)
            char_values = [
                e.lip_value for e in session.events
                if e.type == "lip" and e.playback_id == 4
            ]
            self.assertGreater(max(v or 0.0 for v in char_values), 0.0)
            self.assertEqual(char_values[-1], 0.0)
        finally:
            session.close()

    def test_optional_echo_processing_gates_and_reference_backlog(self) -> None:
        # Disabled-by-default path has no echo processor.
        plain, _, _ = make_session(
            session_kwargs={"echo_enabled": False}
        )
        try:
            self.assertIsNone(plain.echo_processor)
            with self.assertRaises(VoiceSessionError) as ctx:
                plain.push_reference_pcm(bytes(320))
            self.assertEqual(ctx.exception.code, "echo_unavailable")
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "echo_unavailable"
                    for e in plain.events
                )
            )
            plain.feed_input_pcm(utterance_pcm())
            self.assertTrue(
                any(e.type == "transcript" and e.is_final for e in plain.events)
            )
        finally:
            plain.close()

        # External enabled echo processor cannot bypass echo_enabled=False.
        with self.assertRaises(ValueError):
            make_session(
                session_kwargs={
                    "echo_processor": DuplexEchoSuppressor(enabled=True),
                    "echo_enabled": False,
                }
            )

        # External disabled echo processor stays gated until explicit opt-in.
        disabled_echo = DuplexEchoSuppressor(enabled=False)
        session, asr, tts = make_session(
            session_kwargs={
                "echo_processor": disabled_echo,
                "echo_enabled": False,
                "max_reference_frames": 64,
            }
        )
        try:
            with self.assertRaises(VoiceSessionError) as ctx_gate:
                session.push_reference_pcm(bytes(len(utterance_pcm())))
            self.assertEqual(ctx_gate.exception.code, "echo_unavailable")
            self.assertFalse(session.diagnostics()["echo_enabled"])
            session.feed_input_pcm(utterance_pcm())
            self.assertTrue(
                any(e.type == "transcript" and e.is_final for e in session.events)
            )
            self.assertEqual(session.diagnostics()["echo_frames_processed"], 0)
            self.assertEqual(session.diagnostics()["echo_modes"], {})
            self.assertTrue(session.echo_processor.diagnostics()["enabled"] is False)
            session.set_echo_enabled(True)
            self.assertTrue(session.echo_processor.enabled)
            self.assertTrue(session.diagnostics()["echo_enabled"])
            session.begin_input_turn("echo-turn-2")
            session.push_reference_pcm(bytes(len(utterance_pcm())))
            session.feed_input_pcm(utterance_pcm())
            self.assertIn("active", session.diagnostics()["echo_modes"])
            # New playback generation discards queued stale reference frames.
            session.push_reference_pcm(bytes(320))
            session.start_text_turn("echo-playback")
            self.assertGreater(
                session.diagnostics()["reference_frames_dropped"], 0
            )
            self.assertEqual(session.diagnostics()["reference_frames_queued"], 0)
            session.close()
            self.assertTrue(disabled_echo.closed)
        finally:
            if not session.closed:
                session.close()

        # Explicit echo_enabled=True with a disabled external processor opts in.
        enabled_external = DuplexEchoSuppressor(enabled=False)
        opted_in, _, _ = make_session(
            session_kwargs={
                "echo_processor": enabled_external,
                "echo_enabled": True,
                "max_reference_frames": 64,
            }
        )
        try:
            self.assertTrue(enabled_external.enabled)
            self.assertTrue(opted_in.diagnostics()["echo_enabled"])
        finally:
            opted_in.close()

        # Reference queue and per-push bound.
        bounded, _, _ = make_session(
            session_kwargs={"echo_enabled": True, "max_reference_frames": 1}
        )
        try:
            self.assertEqual(bounded.push_reference_pcm(bytes(320)), 1)
            with self.assertRaises(VoiceSessionError) as ctx:
                bounded.push_reference_pcm(bytes(320))
            self.assertEqual(ctx.exception.code, "reference_backlog_limit")
            self.assertEqual(
                bounded.diagnostics()["reference_frames_queued"], 1
            )
            with self.assertRaises(VoiceSessionError) as ctx2:
                bounded.push_reference_pcm(bytes(640))
            self.assertEqual(ctx2.exception.code, "reference_backlog_limit")
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "reference_backlog_limit"
                    for e in bounded.events
                )
            )
        finally:
            bounded.close()

    def test_reference_queue_is_atomic_with_partial_bytes_and_clear_lifecycle(self) -> None:
        session, _, tts = make_session(
            session_kwargs={"echo_enabled": True, "max_reference_frames": 2}
        )
        try:
            self.assertEqual(session.push_reference_pcm(bytes(320)), 1)
            self.assertEqual(session.diagnostics()["reference_frames_queued"], 1)
            # Two new frames with only one available slot must reject atomically.
            with self.assertRaises(VoiceSessionError) as ctx:
                session.push_reference_pcm(bytes(640))
            self.assertEqual(ctx.exception.code, "reference_backlog_limit")
            diag = session.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 1)
            self.assertEqual(diag["reference_pending_bytes"], 0)
            self.assertEqual(session.push_reference_pcm(bytes(320)), 1)
            self.assertEqual(session.diagnostics()["reference_frames_queued"], 2)
        finally:
            session.close()

        odd, _, _ = make_session(
            session_kwargs={"echo_enabled": True, "max_reference_frames": 2}
        )
        try:
            self.assertEqual(odd.push_reference_pcm(bytes(320)), 1)
            self.assertEqual(odd.push_reference_pcm(b"\x7f"), 0)
            self.assertEqual(odd.diagnostics()["reference_pending_bytes"], 1)
            with self.assertRaises(VoiceSessionError) as ctx_odd:
                odd.push_reference_pcm(bytes(640))
            self.assertEqual(ctx_odd.exception.code, "reference_backlog_limit")
            diag = odd.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 1)
            self.assertEqual(diag["reference_pending_bytes"], 1)
            # Odd carry + 319 bytes completes exactly one frame, so no side
            # effect from the rejected push remains.
            self.assertEqual(odd.push_reference_pcm(bytes(319)), 1)
            diag = odd.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 2)
            self.assertEqual(diag["reference_pending_bytes"], 0)
            with self.assertRaises(VoiceSessionError) as ctx_large:
                odd.push_reference_pcm(bytes(641))
            self.assertEqual(ctx_large.exception.code, "reference_backlog_limit")
            self.assertEqual(odd.diagnostics()["reference_frames_queued"], 2)
            self.assertEqual(odd.diagnostics()["reference_pending_bytes"], 0)
        finally:
            odd.close()

        lifecycle, _, _ = make_session(
            scripts=[AsrScript(final="FINAL_1")],
            audio_ms=200,
            session_kwargs={"echo_enabled": True, "max_reference_frames": 8},
        )
        try:
            lifecycle.start_text_turn("ref-turn-1")
            lifecycle.push_reference_pcm(bytes(640) + b"\x55")
            self.assertEqual(lifecycle.diagnostics()["reference_frames_queued"], 2)
            self.assertEqual(lifecycle.diagnostics()["reference_pending_bytes"], 1)
            self.assertTrue(lifecycle.cancel_playback("reference_cancel"))
            diag = lifecycle.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 0)
            self.assertEqual(diag["reference_pending_bytes"], 0)
            self.assertGreaterEqual(diag["reference_partial_bytes_dropped"], 1)
            # New generation clears queued references and half-frames, and
            # subsequent input does not consume stale reference frames.
            lifecycle.push_reference_pcm(bytes(320) + b"\x66")
            lifecycle.start_text_turn("ref-turn-2")
            diag = lifecycle.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 0)
            self.assertEqual(diag["reference_pending_bytes"], 0)
            lifecycle.feed_input_pcm(utterance_pcm())
            self.assertNotIn("active", lifecycle.diagnostics()["echo_modes"])
            # Disabling echo also clears queued reference/half-frames.
            lifecycle.push_reference_pcm(bytes(320) + b"\x67")
            lifecycle.set_echo_enabled(False)
            diag = lifecycle.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 0)
            self.assertEqual(diag["reference_pending_bytes"], 0)
            self.assertFalse(diag["echo_enabled"])
        finally:
            lifecycle.close()

    def test_echo_switch_idempotence_preserves_alignment_and_finish_reference_rule(self) -> None:
        payload = utterance_pcm()
        self.assertEqual(len(payload) % 320, 0)

        def vad_signature(session: VoiceSession):
            return [
                (
                    e.state,
                    e.sample_start,
                    e.sample_end,
                    e.audio_start_ms,
                    e.audio_end_ms,
                )
                for e in session.events
                if e.type == "vad"
            ]

        baseline, _, _ = make_session(
            scripts=[AsrScript(final="FINAL")],
            session_kwargs={"echo_enabled": False},
        )
        try:
            baseline.feed_input_pcm(payload)
            base_vad = vad_signature(baseline)
            base_final = [
                e.text
                for e in baseline.events
                if e.type == "transcript" and e.is_final
            ]
            self.assertEqual(
                baseline.input_pipeline.input.total_samples, len(payload) // 2
            )
        finally:
            baseline.close()

        # Repeated set_echo_enabled(True) is idempotent and preserves both the
        # pending 1-byte mic fragment and queued reference frames.
        repeated, _, _ = make_session(
            scripts=[AsrScript(final="FINAL")],
            session_kwargs={"echo_enabled": True, "max_reference_frames": 8},
        )
        try:
            repeated.push_reference_pcm(bytes(320))
            repeated.feed_input_pcm(payload[:1])
            repeated.set_echo_enabled(True)
            repeated.set_echo_enabled(True)
            diag = repeated.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 1)
            self.assertEqual(diag["reference_frames_dropped"], 0)
            repeated.feed_input_pcm(payload[1:320])
            repeated.feed_input_pcm(payload[320:])
            self.assertEqual(
                repeated.input_pipeline.input.total_samples, len(payload) // 2
            )
            self.assertEqual(vad_signature(repeated), base_vad)
            self.assertEqual(
                [
                    e.text
                    for e in repeated.events
                    if e.type == "transcript" and e.is_final
                ],
                base_final,
            )
            self.assertEqual(repeated.diagnostics()["echo_frames_processed"], 32)
            self.assertFalse(
                any(e.type == "error" for e in repeated.events)
            )
        finally:
            repeated.close()

        # Actual switch ON -> OFF keeps the pending mic byte; reference state is
        # cleared; completed frames after the switch go raw without misalignment.
        switched_off, _, _ = make_session(
            scripts=[AsrScript(final="FINAL")],
            session_kwargs={"echo_enabled": True, "max_reference_frames": 8},
        )
        try:
            switched_off.push_reference_pcm(bytes(320))
            switched_off.feed_input_pcm(payload[:1])
            switched_off.set_echo_enabled(False)
            self.assertFalse(switched_off.diagnostics()["echo_enabled"])
            self.assertEqual(
                switched_off.diagnostics()["reference_frames_queued"], 0
            )
            switched_off.set_echo_enabled(False)
            switched_off.feed_input_pcm(payload[1:320])
            switched_off.feed_input_pcm(payload[320:])
            self.assertEqual(
                switched_off.input_pipeline.input.total_samples, len(payload) // 2
            )
            self.assertEqual(vad_signature(switched_off), base_vad)
            self.assertEqual(
                [
                    e.text
                    for e in switched_off.events
                    if e.type == "transcript" and e.is_final
                ],
                base_final,
            )
            self.assertEqual(
                switched_off.diagnostics()["echo_frames_processed"], 0
            )
        finally:
            switched_off.close()

        # Actual switch OFF -> ON preserves the pending mic byte and alignment.
        switched_on, _, _ = make_session(
            scripts=[AsrScript(final="FINAL")],
            session_kwargs={"echo_enabled": False},
        )
        try:
            switched_on.feed_input_pcm(payload[:1])
            switched_on.set_echo_enabled(True)
            self.assertTrue(switched_on.diagnostics()["echo_enabled"])
            switched_on.feed_input_pcm(payload[1:320])
            switched_on.feed_input_pcm(payload[320:])
            self.assertEqual(
                switched_on.input_pipeline.input.total_samples, len(payload) // 2
            )
            self.assertEqual(vad_signature(switched_on), base_vad)
            self.assertEqual(
                [
                    e.text
                    for e in switched_on.events
                    if e.type == "transcript" and e.is_final
                ],
                base_final,
            )
            self.assertEqual(
                switched_on.diagnostics()["echo_frames_processed"], 32
            )
            self.assertFalse(
                any(e.type == "error" for e in switched_on.events)
            )
        finally:
            switched_on.close()

        # finish_input closes input and rejects later reference pushes without
        # mutating reference state.
        finished, _, _ = make_session(
            scripts=[AsrScript(final="FINAL")],
            session_kwargs={"echo_enabled": True, "max_reference_frames": 8},
        )
        try:
            finished.feed_input_pcm(payload)
            finished.finish_input()
            self.assertTrue(finished.input_finished)
            with self.assertRaises(VoiceSessionError) as ctx:
                finished.push_reference_pcm(bytes(320))
            self.assertEqual(ctx.exception.code, "input_finished")
            diag = finished.diagnostics()
            self.assertEqual(diag["reference_frames_queued"], 0)
            self.assertEqual(diag["reference_pending_bytes"], 0)
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "input_finished"
                    for e in finished.events
                )
            )
            self.assertEqual(finished.finish_input(), [])
        finally:
            finished.close()

    def test_no_echo_residual_input_bytes_cleared_on_turn_cancel_voice_revoke_close(self) -> None:
        payload = utterance_pcm()
        prefix = payload[:319]
        tail = payload[319:320]

        def prepare_no_echo_session():
            session, _, _ = make_session(
                scripts=[AsrScript(final="SHOULD_NOT_FINALIZE")],
                session_kwargs={"echo_enabled": False},
            )
            session.feed_input_pcm(prefix)
            self.assertEqual(session.input_pipeline.input.total_samples, 0)
            self.assertEqual(session.events, [])
            return session

        # Input turn switch clears the no-echo framer residual half-frame.
        turn_session = prepare_no_echo_session()
        try:
            turn_session.begin_input_turn("new-input-turn")
            turn_session.feed_input_pcm(tail)
            turn_session.finish_input()
            self.assertEqual(
                turn_session.input_pipeline.input.total_samples, 0
            )
            self.assertEqual(turn_session.input_pipeline.input.total_frames, 0)
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript")
                    for e in turn_session.events
                )
            )
        finally:
            turn_session.close()

        # cancel_input clears the no-echo framer residual half-frame.
        cancel_session = prepare_no_echo_session()
        try:
            self.assertEqual(cancel_session.cancel_input("reset"), 0)
            cancel_session.feed_input_pcm(tail)
            cancel_session.finish_input()
            self.assertEqual(
                cancel_session.input_pipeline.input.total_samples, 0
            )
            self.assertEqual(cancel_session.input_pipeline.input.total_frames, 0)
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript")
                    for e in cancel_session.events
                )
            )
        finally:
            cancel_session.close()

        # Voice disable/re-enable clears the no-echo framer residual half-frame.
        voice_session = prepare_no_echo_session()
        try:
            voice_session.set_voice_enabled(False)
            voice_session.set_voice_enabled(True)
            voice_session.feed_input_pcm(tail)
            voice_session.finish_input()
            self.assertEqual(
                voice_session.input_pipeline.input.total_samples, 0
            )
            self.assertEqual(voice_session.input_pipeline.input.total_frames, 0)
            self.assertFalse(
                any(
                    e.type in ("vad", "transcript")
                    for e in voice_session.events
                )
            )
        finally:
            voice_session.close()

        # revoke and close clear/discard the residual framer bytes.
        revoke_session = prepare_no_echo_session()
        try:
            self.assertEqual(revoke_session._input_framer.pending_bytes, 319)
            revoke_session.revoke("cleanup_residual")
            self.assertEqual(revoke_session._input_framer.pending_bytes, 0)
            self.assertTrue(revoke_session._input_framer.closed)
            with self.assertRaises(VoiceSessionError) as ctx:
                revoke_session.feed_input_pcm(tail)
            self.assertEqual(ctx.exception.code, "revoked")
        finally:
            revoke_session.close()

        close_session = prepare_no_echo_session()
        try:
            self.assertEqual(close_session._input_framer.pending_bytes, 319)
        finally:
            close_session.close()
        self.assertEqual(close_session._input_framer.pending_bytes, 0)
        self.assertTrue(close_session._input_framer.closed)


class VoiceSessionErrorsAndLifecycleTests(unittest.TestCase):
    def test_transport_error_timeouts_and_asr_failure_events(self) -> None:
        session, asr, tts = make_session(audio_ms=120)
        try:
            # TTS transport error becomes failed receipt + error event + lip zero.
            h1 = session.start_text_turn("error-turn")
            session.append_text_segment("ERR", "err")
            tts.deliver_next()  # one audio chunk
            session.advance(10)
            self.assertTrue(tts.emit_error(h1.playback_id, "tts_failed", "synthetic"))
            self.assertEqual(session.turn_receipts[-1].state, "failed")
            self.assertEqual(session.turn_receipts[-1].error_code, "tts_failed")
            self.assertEqual(session.current_mouth, 0.0)
            self.assertTrue(
                any(e.type == "error" and e.error_code == "tts_failed" for e in session.events)
            )
            # Recovery after failure works.
            h2 = session.start_text_turn("recover-after-error")
            session.append_text_segment("OK", "ok")
            tts.deliver_all()
            session.end_text_input()
            session.advance(200)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            self.assertEqual(session.turn_receipts[-1].playback_id, h2.playback_id)
        finally:
            session.close()

        # First-audio timeout.
        timeout_session, _, timeout_tts = make_session(
            session_kwargs={"first_audio_timeout_ms": 50}
        )
        try:
            timeout_session.start_text_turn("timeout-turn")
            timeout_session.append_text_segment("WAIT", "w")
            timeout_session.advance(60)
            receipt = timeout_session.turn_receipts[-1]
            self.assertEqual(receipt.state, "failed")
            self.assertEqual(receipt.error_code, "first_audio_timeout")
            self.assertEqual(timeout_session.current_mouth, 0.0)
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "first_audio_timeout"
                    for e in timeout_session.events
                )
            )
            # Late audio after failure is dropped.
            timeout_tts.emit_chunk(1, 0, tone_pcm(24000, 20))
            count = len(timeout_session.turn_receipts)
            timeout_session.advance(10)
            self.assertEqual(len(timeout_session.turn_receipts), count)
        finally:
            timeout_session.close()

        # ASR final timeout and async failure event; late final is ignored.
        asr_timeout, asr_transport, _ = make_session(
            auto_emit=False,
            scripts=[AsrScript(partials=("P",), final="LATE_FINAL")],
            session_kwargs={
                "asr_config": AsrConfig(final_timeout_ms=50)
            },
        )
        try:
            asr_timeout.feed_input_pcm(utterance_pcm())
            asr_timeout.advance(60)
            failed = [
                e for e in asr_timeout.events
                if e.type == "transcript" and e.state == "failed"
            ]
            self.assertTrue(failed)
            self.assertEqual(failed[-1].error_code, "asr_timeout")
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "asr_timeout"
                    for e in asr_timeout.events
                )
            )
            count = len(asr_timeout.events)
            asr_transport.emit_final(1, "AFTER_TIMEOUT")
            asr_timeout.advance(10)
            self.assertEqual(len(asr_timeout.events), count)
        finally:
            asr_timeout.close()

        # Scripted ASR error becomes failed transcript + error event.
        asr_err_session, _, _ = make_session(
            scripts=[AsrScript(error_code="asr_script_error")]
        )
        try:
            asr_err_session.feed_input_pcm(utterance_pcm())
            failed = [
                e for e in asr_err_session.events
                if e.type == "transcript" and e.state == "failed"
            ]
            self.assertTrue(failed)
            self.assertEqual(failed[-1].error_code, "asr_script_error")
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "asr_script_error"
                    for e in asr_err_session.events
                )
            )
        finally:
            asr_err_session.close()

    def test_backlog_limits_event_cap_and_clock_bounds(self) -> None:
        # Playback buffer total limit.
        buffer_session, _, buffer_tts = make_session(
            session_kwargs={"max_buffered_bytes_total": 400}
        )
        try:
            buffer_session.start_text_turn("buffer-turn")
            buffer_session.append_text_segment("BIG", "big")
            buffer_tts.deliver_next()
            self.assertEqual(buffer_session.turn_receipts[-1].state, "failed")
            self.assertEqual(
                buffer_session.turn_receipts[-1].error_code,
                "buffer_limit_exceeded",
            )
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "buffer_limit_exceeded"
                    for e in buffer_session.events
                )
            )
            self.assertEqual(buffer_session.current_mouth, 0.0)
        finally:
            buffer_session.close()

        # Incremental text/segment limits keep the active generation intact.
        inc_session, _, inc_tts = make_session(
            session_kwargs={"max_incremental_segments": 1}
        )
        try:
            inc_session.start_text_turn("inc-turn")
            inc_session.append_text_segment("ONE", "s1")
            with self.assertRaises(IncrementalStreamError):
                inc_session.append_text_segment("TWO", "s2")
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "incremental_stream_error"
                    for e in inc_session.events
                )
            )
            inc_tts.deliver_all()
            inc_session.end_text_input()
            inc_session.advance(200)
            self.assertEqual(inc_session.turn_receipts[-1].state, "completed")
        finally:
            inc_session.close()

        text_session, _, text_tts = make_session(
            session_kwargs={"max_incremental_text_bytes": 3}
        )
        try:
            text_session.start_text_turn("text-limit")
            with self.assertRaises(IncrementalStreamError):
                text_session.append_text_segment("FOUR", "too-big")
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "incremental_stream_error"
                    for e in text_session.events
                )
            )
        finally:
            text_session.close()

        # ASR active/pending backlog limit emits failed transcript + error event.
        overload_session, _, _ = make_session(
            auto_emit=False,
            scripts=[AsrScript(), AsrScript()],
            session_kwargs={
                "asr_config": AsrConfig(
                    audio_chunk_ms=40,
                    max_active_recognitions=1,
                    max_pending_utterances=0,
                )
            },
        )
        try:
            overload_session.feed_input_pcm(utterance_pcm())
            overload_events = overload_session.feed_input_pcm(utterance_pcm())
            self.assertTrue(
                any(
                    e.type == "transcript"
                    and e.state == "failed"
                    and e.error_code == "overload"
                    for e in overload_events
                )
            )
            self.assertTrue(
                any(
                    e.type == "error" and e.error_code == "overload"
                    for e in overload_session.events
                )
            )
        finally:
            overload_session.close()

        # Bounded event history/truncation counter.
        events_session, _, event_tts = make_session(
            audio_ms=120, session_kwargs={"max_events": 8}
        )
        try:
            events_session.start_text_turn("event-cap")
            events_session.append_text_segment("CAP", "cap")
            event_tts.deliver_all()
            events_session.end_text_input()
            events_session.advance(200)
            self.assertLessEqual(len(events_session.events), 8)
            self.assertGreater(events_session.diagnostics()["events_truncated"], 0)
            self.assertEqual(events_session.turn_receipts[-1].state, "completed")
        finally:
            events_session.close()

        # Clock bounds: huge advance is rejected without changing the clock.
        clock_session, _, _ = make_session()
        try:
            with self.assertRaises(VoiceSessionError) as ctx:
                clock_session.advance(MAX_ADVANCE_MS + 1)
            self.assertEqual(ctx.exception.code, "clock_advance_limit")
            self.assertEqual(clock_session.now_ms, 0)
            with self.assertRaises(ValueError):
                clock_session.advance(-1)
            with self.assertRaises(ValueError):
                clock_session.advance(1.5)  # type: ignore[arg-type]
            events = clock_session.advance(20)
            self.assertEqual(clock_session.now_ms, 20)
            self.assertEqual(clock_session.diagnostics()["asr"]["now_ms"], 20)
            self.assertEqual(events, [])
        finally:
            clock_session.close()

    def test_cancel_interrupt_revoke_close_and_late_callbacks(self) -> None:
        session, asr, tts = make_session(
            scripts=[AsrScript(partials=("P",), final="FINAL")],
            audio_ms=240,
            session_kwargs={"barge_in_enabled": True},
        )
        try:
            # Cancel active playback.
            h1 = session.start_text_turn("cancel-turn", arm_barge_in=True)
            session.append_text_segment("CANCEL", "c")
            tts.deliver_all()
            session.end_text_input()
            session.advance(50)
            self.assertGreater(session.current_mouth, 0.0)
            self.assertTrue(session.cancel_playback("user_cancel"))
            self.assertEqual(session.turn_receipts[-1].state, "cancelled")
            self.assertEqual(session.turn_receipts[-1].reason, "user_cancel")
            self.assertEqual(session.current_mouth, 0.0)
            with self.assertRaises(VoiceSessionError) as ctx:
                session.append_text_segment("AFTER_CANCEL")
            self.assertEqual(ctx.exception.code, "no_open_text_turn")

            # Manual interrupt on a fresh generation.
            h2 = session.start_text_turn("interrupt-turn")
            session.append_text_segment("INTERRUPT", "i")
            tts.deliver_all()
            session.end_text_input()
            session.advance(30)
            self.assertTrue(session.interrupt_playback("manual_stop"))
            self.assertEqual(session.turn_receipts[-1].state, "interrupted")
            self.assertEqual(session.turn_receipts[-1].reason, "manual_stop")
            self.assertEqual(session.current_mouth, 0.0)

            # cancel_input emits cancelled transcript and late ASR final is dropped.
            cancel_asr = ScriptedAsrTransport(
                [AsrScript(partials=("P",), final="LATE_ASR_FINAL")],
                auto_emit=False,
            )
            cancel_tts = SimulatedTransport(chunk_ms=20, audio_factory=tts_factory(120))
            cancel_session = VoiceSession(
                asr_transport=cancel_asr,
                tts_transport=cancel_tts,
                vad_config=vad_config(),
                character_id="char-cancel",
                voice_enabled=True,
                lip_capable=True,
            )
            try:
                cancel_session.feed_input_pcm(utterance_pcm())
                self.assertEqual(cancel_session.cancel_input("user_cancel"), 1)
                cancelled = [
                    e for e in cancel_session.events
                    if e.type == "transcript" and e.state == "cancelled"
                ]
                self.assertTrue(cancelled)
                self.assertEqual(cancelled[-1].reason, "user_cancel")
                count = len(cancel_session.events)
                cancel_asr.emit_final(1, "LATE_AFTER_CANCEL")
                cancel_session.advance(10)
                self.assertEqual(len(cancel_session.events), count)
            finally:
                cancel_session.close()

            # Revoke active playback + ASR, then close and deliver late callbacks.
            h3 = session.start_text_turn("revoke-turn", arm_barge_in=True)
            session.append_text_segment("REVOKE", "r")
            tts.deliver_all()
            session.end_text_input()
            session.advance(30)
            # Feed the second scripted utterance without auto final? use new waiting
            # recognition via an additional auto_emit=False transport is cumbersome;
            # revoke still cancels active playback and disables all capability.
            session.revoke("policy_revoked")
            self.assertTrue(session.revoked)
            self.assertEqual(session.turn_receipts[-1].state, "cancelled")
            self.assertEqual(session.turn_receipts[-1].reason, "policy_revoked")
            self.assertEqual(session.current_mouth, 0.0)
            self.assertTrue(session.lip_processor.revoked)
            self.assertFalse(session.voice_enabled)
            self.assertFalse(session.barge_in_controller.enabled)
            with self.assertRaises(VoiceSessionError) as ctx:
                session.start_text_turn("after-revoke")
            self.assertEqual(ctx.exception.code, "revoked")
            session.revoke("again")  # idempotent
            events_before_close = len(session.events)
            session.close()
            self.assertTrue(session.closed)
            self.assertTrue(asr.closed)
            self.assertTrue(tts.closed)
            self.assertTrue(session.lip_processor.closed)
            self.assertTrue(session.input_pipeline.closed)
            self.assertTrue(session.playback_engine.closed)
            self.assertEqual(session.diagnostics()["closed"], True)
            # Late transport callback after close must not add events or receipts.
            receipts_after_close = len(session.turn_receipts)
            events_after_close = len(session.events)
            tts.emit_chunk(h3.playback_id, 0, b"\x00\x00\x01\x00")
            asr.emit_final(1, "LATE_AFTER_CLOSE")
            self.assertEqual(len(session.events), events_after_close)
            self.assertEqual(len(session.turn_receipts), receipts_after_close)
            self.assertGreaterEqual(events_after_close, events_before_close)
            session.close()  # idempotent
        finally:
            if not session.closed:
                session.close()

    def test_revoke_with_active_input_and_playback(self) -> None:
        asr = ScriptedAsrTransport(
            [AsrScript(final="SHOULD_NOT_FINALIZE")], auto_emit=False
        )
        tts = SimulatedTransport(chunk_ms=20, audio_factory=tts_factory(300))
        session = VoiceSession(
            asr_transport=asr,
            tts_transport=tts,
            vad_config=vad_config(),
            character_id="revoke-char",
            barge_in_enabled=True,
            voice_enabled=True,
            lip_capable=True,
        )
        try:
            handle = session.start_text_turn("revoke-active")
            session.append_text_segment("REVOKE", "r")
            tts.deliver_all()
            session.end_text_input()
            session.advance(50)
            self.assertGreater(session.current_mouth, 0.0)
            session.feed_input_pcm(utterance_pcm())
            self.assertIsNotNone(session.active_playback_handle)
            session.revoke("permission_revoked")
            self.assertTrue(session.revoked)
            self.assertTrue(
                any(
                    e.type == "transcript"
                    and e.state == "cancelled"
                    and e.reason == "permission_revoked"
                    for e in session.events
                )
            )
            self.assertEqual(session.turn_receipts[-1].state, "cancelled")
            self.assertEqual(session.turn_receipts[-1].reason, "permission_revoked")
            self.assertEqual(session.turn_receipts[-1].playback_id, handle.playback_id)
            self.assertEqual(session.current_mouth, 0.0)
            self.assertFalse(session.barge_in_controller.enabled)
            self.assertIsNone(session.barge_in_controller.binding)
            self.assertEqual(session.diagnostics()["reference_frames_queued"], 0)
            with self.assertRaises(VoiceSessionError) as ctx:
                session.feed_input_pcm(utterance_pcm())
            self.assertEqual(ctx.exception.code, "revoked")
            with self.assertRaises(VoiceSessionError) as ctx2:
                session.start_text_turn("after-revoke")
            self.assertEqual(ctx2.exception.code, "revoked")
            event_count = len(session.events)
            receipt_count = len(session.turn_receipts)
            late_clock = session.now_ms
            tts.emit_chunk(handle.playback_id, 0, b"\x00\x00\x01\x00")
            self.assertEqual(session.advance(10), [])
            self.assertEqual(session.now_ms, late_clock + 10)
            self.assertEqual(len(session.events), event_count)
            self.assertEqual(len(session.turn_receipts), receipt_count)
            session.revoke("again")
        finally:
            session.close()
        self.assertTrue(session.closed)
        self.assertTrue(asr.closed and tts.closed)
        self.assertEqual(session.diagnostics()["playback"]["active"], False)

    def test_bounded_histories_input_chunk_limit_and_close_errors(self) -> None:
        payload = utterance_pcm()
        session, asr, tts = make_session(
            scripts=[
                AsrScript(final="R1"),
                AsrScript(final="R2"),
                AsrScript(final="R3"),
            ],
            audio_ms=60,
            session_kwargs={
                "max_events": 64,
                "max_lipsync_history": 3,
                "max_segment_receipts": 4,
                "max_turn_receipts": 2,
                "max_asr_results": 2,
                "max_input_chunk_bytes": len(payload),
            },
        )
        try:
            # Oversized single input chunk is rejected before copying/framing.
            with self.assertRaises(VoiceSessionError) as ctx:
                session.feed_input_pcm(bytes(len(payload) + 1))
            self.assertEqual(ctx.exception.code, "input_chunk_too_large")
            self.assertEqual(session.events[-1].error_code, "input_chunk_too_large")
            self.assertEqual(session.now_ms, 0)
            self.assertEqual(session.diagnostics()["asr"]["now_ms"], 0)
            self.assertEqual(session.input_pipeline.input.total_samples, 0)
            self.assertEqual(session.input_pipeline.input.total_frames, 0)
            # Same-size chunk works and ASR partial/final continues normally.
            for index in range(3):
                session.feed_input_pcm(payload)
                handle = session.start_text_turn("reuse-business")
                session.append_text_segment(f"SEG_{index}", f"s{index}")
                tts.deliver_all()
                session.end_text_input()
                session.advance(120)
                self.assertIsNone(session.active_playback_handle)
                self.assertIsNotNone(handle)
            diag = session.diagnostics()
            histories = diag["histories"]
            self.assertEqual(len(session.turn_receipts), 2)
            self.assertGreaterEqual(histories["turn_receipts"]["truncated"], 1)
            self.assertEqual(histories["turn_receipts"]["limit"], 2)
            self.assertEqual(session.turn_receipts[-1].state, "completed")
            self.assertLessEqual(len(session.segment_receipts), 4)
            self.assertGreaterEqual(histories["segment_receipts"]["truncated"], 1)
            self.assertEqual(
                diag["playback"]["segment_receipts_truncated"],
                histories["segment_receipts"]["truncated"],
            )
            self.assertEqual(
                diag["playback"]["turn_receipts_truncated"],
                histories["turn_receipts"]["truncated"],
            )
            self.assertLessEqual(len(session.lipsync_timeline), 3)
            self.assertGreaterEqual(histories["lipsync_cues"]["truncated"], 1)
            self.assertEqual(
                diag["playback"]["lipsync_cues_truncated"],
                histories["lipsync_cues"]["truncated"],
            )
            self.assertEqual(len(session.asr_results), 2)
            self.assertGreaterEqual(histories["asr_results"]["truncated"], 1)
            self.assertEqual(diag["asr"]["results_emitted"], 3)
            self.assertEqual(diag["asr"]["terminal_results"], 3)
            self.assertEqual(histories["asr_results"]["emitted_total"], 3)
            self.assertEqual(histories["asr_results"]["terminal_total"], 3)
            self.assertEqual(histories["asr_results"]["limit"], 2)
            self.assertEqual(histories["events"]["limit"], 64)
            self.assertLessEqual(histories["events"]["retained"], 64)
            self.assertEqual(session.now_ms, 360)
            self.assertEqual(diag["asr"]["now_ms"], 360)
            # Terminal state/clocks still complete; late old event is dropped
            # and cannot create a new receipt or grow bounded history.
            dropped_before = session.playback_engine.diagnostics().dropped_events
            tts.emit_chunk(1, 0, b"\x00\x00\x01\x00")
            session.advance(10)
            self.assertGreater(
                session.playback_engine.diagnostics().dropped_events,
                dropped_before,
            )
            self.assertEqual(len(session.turn_receipts), 2)
            self.assertEqual(session.now_ms, 370)
        finally:
            session.close()

        # Close errors are surfaced in diagnostics while cleanup continues.
        close_session, asr2, tts2 = make_session()
        try:
            def raising_close() -> None:
                raise RuntimeError("synthetic close failure")

            close_session._lip_processor.close = raising_close  # type: ignore[method-assign]
            close_session.close()
            self.assertTrue(close_session.closed)
            close_diag = close_session.diagnostics()
            self.assertEqual(close_diag["close_errors"], 1)
            self.assertTrue(close_diag["closed"])
            self.assertTrue(asr2.closed)
            self.assertTrue(tts2.closed)
            self.assertTrue(close_session.playback_engine.closed)
            self.assertTrue(close_session.input_pipeline.closed)
        finally:
            if not close_session.closed:
                close_session.close()

    def test_close_with_active_playback_and_input_terminal_zero_and_cleanup(self) -> None:
        asr = ScriptedAsrTransport(
            [AsrScript(partials=("P",), final="NEVER")], auto_emit=False
        )
        tts = SimulatedTransport(chunk_ms=20, audio_factory=tts_factory(300))
        session = VoiceSession(
            asr_transport=asr,
            tts_transport=tts,
            vad_config=vad_config(),
            character_id="close-char",
            voice_enabled=True,
            lip_capable=True,
        )
        handle = session.start_text_turn("close-active")
        session.append_text_segment("CLOSE", "c")
        tts.deliver_all()
        session.end_text_input()
        session.advance(50)
        self.assertGreater(session.current_mouth, 0.0)
        session.feed_input_pcm(utterance_pcm())
        self.assertIsNotNone(session.active_playback_handle)
        session.close()
        self.assertTrue(session.closed)
        self.assertIsNone(session.active_playback_handle)
        self.assertEqual(session.current_mouth, 0.0)
        self.assertEqual(session.turn_receipts[-1].state, "cancelled")
        self.assertEqual(session.turn_receipts[-1].reason, "engine_closed")
        self.assertEqual(session.turn_receipts[-1].playback_id, handle.playback_id)
        self.assertTrue(
            any(
                e.type == "transcript"
                and e.state == "cancelled"
                and e.reason == "session_closed"
                for e in session.events
            )
        )
        lip_events = [e for e in session.events if e.type == "lip"]
        self.assertEqual(lip_events[-1].state, "reset")
        self.assertEqual(lip_events[-1].lip_value, 0.0)
        self.assertTrue(asr.closed and tts.closed)
        self.assertTrue(session.lip_processor.closed)
        self.assertTrue(session.input_pipeline.closed)
        self.assertTrue(session.playback_engine.closed)
        event_count = len(session.events)
        tts.emit_chunk(handle.playback_id, 0, b"\x00\x00\x01\x00")
        asr.emit_partial(1, "LATE")
        self.assertEqual(len(session.events), event_count)
        session.close()

    def test_finish_input_and_clock_unified_without_playback(self) -> None:
        session, asr, tts = make_session(auto_emit=True)
        try:
            # No trailing silence: finish_input finalizes the utterance.
            session.feed_input_pcm(tone_pcm(16000, 220, amplitude=0.42))
            session.finish_input()
            finals = [
                e for e in session.events
                if e.type == "transcript" and e.is_final
            ]
            self.assertTrue(finals)
            self.assertEqual(finals[-1].text, "SYNTHETIC_FINAL_1")
            self.assertTrue(session.input_finished)
            self.assertTrue(
                any(
                    e.type == "vad"
                    and e.state == "speech_end"
                    and e.reason == "input_end"
                    for e in session.events
                )
            )
            self.assertEqual(session.finish_input(), [])
            count = len(session.events)
            with self.assertRaises(VoiceSessionError) as ctx:
                session.feed_input_pcm(bytes(320))
            self.assertEqual(ctx.exception.code, "input_finished")
            self.assertTrue(len(session.events) > count)
            self.assertEqual(session.advance(20), [])
            self.assertEqual(session.now_ms, 20)
            self.assertEqual(session.diagnostics()["asr"]["now_ms"], 20)
        finally:
            session.close()

    def test_cross_session_isolation_and_same_business_id_reuse(self) -> None:
        session_a, _, tts_a = make_session(
            scripts=[AsrScript(final="A_FINAL")],
            session_kwargs={"session_id": "session-a", "scope_id": "scope-a"},
        )
        session_b, asr_b, tts_b = make_session(
            scripts=[AsrScript(final="B_FINAL"), AsrScript(final="B_FINAL_2")],
            session_kwargs={"session_id": "session-b", "scope_id": "scope-b"},
        )
        try:
            session_a.feed_input_pcm(utterance_pcm())
            session_b.feed_input_pcm(utterance_pcm())
            self.assertTrue(
                all(e.session_id == "session-a" for e in session_a.events)
            )
            self.assertTrue(
                all(e.session_id == "session-b" for e in session_b.events)
            )
            self.assertTrue(
                any(
                    e.type == "transcript" and e.text == "A_FINAL"
                    for e in session_a.events
                )
            )
            self.assertTrue(
                any(
                    e.type == "transcript" and e.text == "B_FINAL"
                    for e in session_b.events
                )
            )
            # Same business turn_id in both sessions; both playback_id start at 1.
            ha = session_a.start_text_turn("shared-business-id")
            hb = session_b.start_text_turn("shared-business-id")
            self.assertEqual((ha.playback_id, hb.playback_id), (1, 1))
            session_a.append_text_segment("A_TEXT", "a-seg")
            tts_a.deliver_all()
            session_a.end_text_input()
            session_a.advance(200)
            self.assertEqual(session_a.turn_receipts[-1].state, "completed")
            self.assertEqual(session_b.turn_receipts, [])
            self.assertIsNotNone(session_b.active_playback_handle)
            session_b.append_text_segment("B_TEXT", "b-seg")
            tts_b.deliver_all()
            session_b.end_text_input()
            session_b.advance(200)
            self.assertEqual(session_b.turn_receipts[-1].state, "completed")
            receipts_b = [e for e in session_b.events if e.type == "turn_receipt"]
            self.assertEqual(len(receipts_b), 1)
            self.assertEqual(receipts_b[0].session_id, "session-b")
            self.assertEqual(receipts_b[0].scope_id, "scope-b")
            # Closing A does not affect B; late A transport stales only in A.
            session_a.close()
            self.assertTrue(session_a.closed)
            self.assertFalse(session_b.closed)
            count_a = len(session_a.events)
            tts_a.emit_chunk(ha.playback_id, 0, b"\x00\x00\x01\x00")
            self.assertEqual(len(session_a.events), count_a)
            hb2 = session_b.start_text_turn("shared-business-id")
            self.assertEqual(hb2.playback_id, 2)
            session_b.append_text_segment("B_TEXT_2", "b-seg-2")
            tts_b.deliver_all()
            session_b.end_text_input()
            session_b.advance(200)
            self.assertEqual(session_b.turn_receipts[-1].state, "completed")
            # Input business turn_id reuse within one session gets new generations.
            session_b.begin_input_turn("shared-input")
            session_b.feed_input_pcm(utterance_pcm())
            finals_b = [
                e for e in session_b.events
                if e.type == "transcript" and e.is_final
            ]
            self.assertEqual([e.text for e in finals_b], ["B_FINAL", "B_FINAL_2"])
            self.assertEqual(
                [e.recognition_generation for e in finals_b], [1, 2]
            )
            self.assertEqual(finals_b[-1].turn_id, "shared-input")
            # Late ASR callback from the first recognition cannot pollute state.
            event_count = len(session_b.events)
            asr_b.emit_final(1, "LATE_OLD_ASR")
            session_b.advance(10)
            self.assertEqual(len(session_b.events), event_count)
        finally:
            if not session_a.closed:
                session_a.close()
            if not session_b.closed:
                session_b.close()


class VoiceSessionNativeAndDemoTests(unittest.TestCase):
    def test_demo_cli_mutual_exclusion_missing_helper_and_optimized_mode(self) -> None:
        demo = str(Path(__file__).with_name("demo_v09_voice_session.py"))
        missing_helper = str(
            Path(__file__).with_name(".build_v06").joinpath(
                "v09-nonexistent-helper-for-cli-test"
            )
        )
        # --offline-only and --require-native are mutually exclusive.
        conflict = subprocess.run(
            [
                sys.executable,
                demo,
                "--offline-only",
                "--require-native",
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(conflict.returncode, 2)
        self.assertEqual(conflict.stdout.strip(), "")
        self.assertFalse(
            "v09.voice-session-demo-report.v1" in conflict.stdout
        )

        pure = subprocess.run(
            [sys.executable, demo, "--offline-only", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(pure.returncode, 0, pure.stderr)
        report = json.loads(pure.stdout)
        self.assertEqual(report["schema"], "v09.voice-session-demo-report.v1")
        self.assertEqual(
            report["pure_python"]["schema"], "v09.voice-session-demo.v1"
        )
        self.assertTrue(report["pure_python"]["ok"])
        self.assertIsNone(report["native"])

        missing = subprocess.run(
            [
                sys.executable,
                demo,
                "--require-native",
                "--helper-path",
                missing_helper,
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(missing.returncode, 3, missing.stderr)
        missing_report = json.loads(missing.stdout)
        self.assertEqual(
            missing_report["schema"], "v09.voice-session-demo-report.v1"
        )
        self.assertTrue(missing_report["pure_python"]["ok"])
        self.assertFalse(missing_report["native"]["ok"])
        self.assertEqual(missing_report["native"]["status"], "unavailable")

        # -O disables assert statements; demo verification must remain active
        # and must not report success when native is explicitly required but
        # unavailable.
        optimized_pure = subprocess.run(
            [sys.executable, "-O", demo, "--offline-only", "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(optimized_pure.returncode, 0, optimized_pure.stderr)
        optimized_report = json.loads(optimized_pure.stdout)
        self.assertTrue(optimized_report["pure_python"]["ok"])
        self.assertEqual(
            optimized_report["schema"], "v09.voice-session-demo-report.v1"
        )

        optimized_missing = subprocess.run(
            [
                sys.executable,
                "-O",
                demo,
                "--require-native",
                "--helper-path",
                missing_helper,
                "--json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(optimized_missing.returncode, 3, optimized_missing.stderr)
        optimized_missing_report = json.loads(optimized_missing.stdout)
        self.assertTrue(optimized_missing_report["pure_python"]["ok"])
        self.assertEqual(
            optimized_missing_report["native"]["status"], "unavailable"
        )

    def test_pure_python_demo_scenario_summary(self) -> None:
        summary = run_voice_session_demo(path_name="pure_python")
        self.assertTrue(summary["ok"])
        self.assertTrue(summary["clock"]["unified"])
        self.assertTrue(summary["playback"]["same_business_turn_reused"])
        self.assertGreaterEqual(summary["playback"]["dropped_late_events"], 1)
        self.assertEqual(summary["lip"]["final_value"], 0.0)
        self.assertGreater(summary["lip"]["max_value"], 0.0)
        self.assertTrue(summary["cleanup"]["session_closed"])
        self.assertTrue(summary["cleanup"]["asr_transport_closed"])
        self.assertTrue(summary["cleanup"]["tts_transport_closed"])
        self.assertTrue(summary["cleanup"]["lip_closed"])
        self.assertEqual(summary["echo"]["frames_processed"], 64)
        self.assertIn("active", summary["echo"]["modes"])
        self.assertNotIn("pcm", json.dumps(summary, ensure_ascii=False))

    def test_native_v06_silent_path_consumption_lip_and_cleanup(self) -> None:
        helper = Path(DEFAULT_HELPER_PATH)
        if not helper.exists():
            self.skipTest("V06 native helper not built")
        try:
            sink = MacOSNativeAudioOutput(
                PcmFormat(sample_rate=24000), helper_path=helper
            )
        except NativeAudioUnavailableError as exc:
            self.skipTest(f"V06 native unavailable: {exc.code}")
        summary = run_voice_session_demo(
            sink=sink, path_name="v06_native_silent"
        )
        native = summary["native"]
        cleanup = summary["cleanup"]["helper"]
        self.assertTrue(summary["ok"])
        self.assertFalse(native["hardware_clock_connected"])
        self.assertTrue(native["native_sample_time_continuous"])
        self.assertEqual(native["native_sample_time_mismatch_count"], 0)
        self.assertEqual(native["native_max_abs_waveform_error_lsb"], 0)
        self.assertGreater(native["source_frames_consumed_total"], 0)
        self.assertEqual(
            native["source_frames_consumed_total"],
            sum(r["consumed_frames"] for r in summary["playback"]["turn_receipts"]),
        )
        self.assertFalse(native["failed"])
        self.assertEqual(summary["lip"]["final_value"], 0.0)
        self.assertGreater(summary["lip"]["max_value"], 0.0)
        self.assertTrue(cleanup["helper_started"])
        self.assertTrue(cleanup["helper_exited"])
        self.assertEqual(cleanup["helper_exit_code"], 0)
        self.assertTrue(cleanup["shutdown_acknowledged"])
        self.assertTrue(cleanup["pipes_closed"])
        self.assertEqual(cleanup["cleanup_errors"], 0)
        self.assertTrue(cleanup["closed"])
        self.assertTrue(cleanup["queue_empty"])


if __name__ == "__main__":
    unittest.main()
