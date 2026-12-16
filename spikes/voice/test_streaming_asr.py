import struct
import unittest

from audio_input import (
    AudioFormatError,
    AudioInputClosedError,
    SpeechAudioChunk,
    StreamingVoiceInput,
    VadConfig,
    VadEvent,
    VadUtterance,
)
from streaming_asr import (
    AsrConfig,
    AsrRequest,
    AsrResult,
    AsrScript,
    AsrSession,
    AsrSessionClosedError,
    AsrTransportEvent,
    ScriptedAsrTransport,
    StreamingAsrTransport,
    VoiceInputPipeline,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import PcmFormat

FMT16 = PcmFormat(sample_rate=16000)
FMT24 = PcmFormat(sample_rate=24000)


class _CapturingTransport(StreamingAsrTransport):
    """Minimal custom transport used to inject arbitrary ASR events."""

    def __init__(self):
        self.requests = {}
        self.emitters = {}
        self.sent = {}
        self.ended = []
        self.cancelled = []
        self.closed_flag = False

    def open(self, request, emit):
        self.requests[request.recognition_generation] = request
        self.emitters[request.recognition_generation] = emit
        self.sent[request.recognition_generation] = []

    def send_audio(self, recognition_generation, pcm):
        self.sent[recognition_generation].append(bytes(pcm))

    def end_audio(self, recognition_generation):
        self.ended.append(recognition_generation)

    def poll(self):
        return None

    def cancel(self, recognition_generation, reason):
        self.cancelled.append((recognition_generation, reason))

    def close(self):
        self.closed_flag = True


def _silence(ms, rate=16000):
    return silence_pcm(ms, sample_rate=rate)


def _tone(ms, amp=0.35, rate=16000):
    return tone_pcm(ms, amplitude=amp, sample_rate=rate)


def _utt(
    utterance_id=1,
    *,
    duration_ms=40,
    start_ms=0,
    value=100,
    rate=16000,
):
    fmt = PcmFormat(sample_rate=rate)
    samples = rate * duration_ms // 1000
    if value is None:
        pcm = _tone(duration_ms, rate=rate)
    else:
        pcm = struct.pack("<h", value) * samples
    start_sample = rate * start_ms // 1000
    end_sample = start_sample + samples
    return VadUtterance(
        utterance_id=utterance_id,
        format=fmt,
        pcm=pcm,
        start_sample=start_sample,
        end_sample=end_sample,
        start_ms=start_sample * 1000.0 / rate,
        end_ms=end_sample * 1000.0 / rate,
        reason="silence",
        pre_roll_ms=0.0,
        input_generation=1,
    )


def _request(generation=1, *, rate=16000, start_sample=0, samples=160):
    fmt = PcmFormat(sample_rate=rate)
    return AsrRequest(
        recognition_generation=generation,
        turn_id="t",
        utterance_id=1,
        start_sample=start_sample,
        end_sample=start_sample + samples,
        start_ms=start_sample * 1000.0 / rate,
        end_ms=(start_sample + samples) * 1000.0 / rate,
        pcm_format=fmt,
    )


class ScriptedTransportAndConfigTests(unittest.TestCase):
    def test_config_session_and_scripted_transport_validation(self):
        bad_configs = [
            {"audio_chunk_ms": 0},
            {"audio_chunk_ms": True},
            {"audio_chunk_ms": 1.5},
            {"final_timeout_ms": 0},
            {"final_timeout_ms": -5},
            {"final_timeout_ms": True},
            {"max_active_recognitions": 0},
            {"max_pending_utterances": -1},
        ]
        for kwargs in bad_configs:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(ValueError):
                    AsrConfig(**kwargs)

        sim = ScriptedAsrTransport()
        with self.assertRaises(TypeError):
            AsrSession(object(), FMT16)
        with self.assertRaises(AudioFormatError):
            AsrSession(sim, PcmFormat(sample_rate=44100))
        with self.assertRaises(TypeError):
            AsrSession(sim, FMT16, config="bad")
        with self.assertRaises(TypeError):
            AsrSession(sim, FMT16, on_result="bad")
        with self.assertRaises(TypeError):
            ScriptedAsrTransport(auto_emit="yes")

        sim = ScriptedAsrTransport([AsrScript(partials=("a",), final="ab")])
        emitted = []
        sim.open(_request(), emitted.append)
        with self.assertRaises(ValueError):
            sim.open(_request(), emitted.append)
        with self.assertRaises(TypeError):
            sim.send_audio(1, "not-bytes")
        sim.send_audio(1, b"")
        sim.send_audio(1, b"\x01\x00")
        sim.send_audio(1, b"\x02\x00")
        sim.end_audio(1)
        with self.assertRaises(RuntimeError):
            sim.end_audio(1)
        with self.assertRaises(RuntimeError):
            sim.send_audio(1, b"\x03\x00")
        self.assertEqual(sim.audio_chunks(1), (b"\x01\x00", b"\x02\x00"))
        self.assertEqual(sim.audio_bytes(1), b"\x01\x00\x02\x00")
        self.assertEqual(sim.send_log, ((1, 2), (1, 2)))
        self.assertEqual(sim.scheduled_count, 2)
        self.assertEqual(sim.deliver_all(), 2)
        self.assertEqual([e.type for e in emitted], ["partial", "final"])
        self.assertEqual(sim.active_generations, ())
        self.assertEqual(sim.deliver_next(), None)
        # Late events can still be injected after normal final while open.
        self.assertTrue(sim.emit_final(1, "late"))
        self.assertEqual(sim.delivered_events[-1].text, "late")
        with self.assertRaises(TypeError):
            sim.emit_event("bad")
        sim.close()
        self.assertTrue(sim.closed)
        self.assertFalse(sim.emit_final(1, "after-close"))
        sim.close()
        with self.assertRaises(RuntimeError):
            sim.open(_request(2), emitted.append)

        # Cancelling a started generation clears its scheduled events but keeps
        # its emitter for explicit late-callback tests.
        sim2 = ScriptedAsrTransport([AsrScript(partials=("p",), final="f")])
        sim2.open(_request(1), emitted.append)
        sim2.send_audio(1, b"\x00\x00")
        sim2.end_audio(1)
        self.assertEqual(sim2.scheduled_count, 2)
        sim2.cancel(1, "stop")
        self.assertEqual(sim2.scheduled_count, 0)
        self.assertEqual(sim2.active_generations, ())
        self.assertEqual(sim2.cancelled_calls, ((1, "stop"),))
        self.assertTrue(sim2.emit_final(1, "late"))
        self.assertFalse(sim2.emit_final(99, "unknown"))

    def test_auto_emit_scripts_deliver_partials_error_final_in_order(self):
        sim = ScriptedAsrTransport(
            [AsrScript(partials=("a", "ab"), final="abc")],
            auto_emit=True,
        )
        emitted = []
        sim.open(_request(), emitted.append)
        sim.send_audio(1, b"\x00\x00")
        sim.end_audio(1)
        self.assertEqual([e.type for e in emitted], ["partial", "partial", "final"])
        self.assertEqual([e.text for e in emitted[:2]], ["a", "ab"])
        self.assertEqual(emitted[-1].text, "abc")
        self.assertEqual([e.sequence for e in emitted], [1, 2, 3])
        sim2 = ScriptedAsrTransport(
            [AsrScript(partials=("p",), error_code="bad", final="never")],
            auto_emit=True,
        )
        emitted2 = []
        sim2.open(_request(), emitted2.append)
        sim2.send_audio(1, b"\x00\x00")
        sim2.end_audio(1)
        self.assertEqual([e.type for e in emitted2], ["partial", "error", "final"])
        self.assertEqual(emitted2[1].code, "bad")


class AsrSessionResultTests(unittest.TestCase):
    def test_partial_and_final_receipts_fields_unique_terminal_and_late_ignored(self):
        sim = ScriptedAsrTransport(
            [AsrScript(partials=("he", "hello"), final="hello world")]
        )
        callback_results = []
        session = AsrSession(
            sim,
            FMT16,
            config=AsrConfig(audio_chunk_ms=40, final_timeout_ms=None),
            on_result=callback_results.append,
        )
        utterance = _utt(1, duration_ms=100, start_ms=200, value=100)
        generation = session.submit_utterance(utterance, turn_id="turn-A")
        self.assertEqual(generation, 1)
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(sim.active_generations, (1,))
        request = sim.request(1)
        self.assertEqual(request.turn_id, "turn-A")
        self.assertEqual(request.utterance_id, 1)
        self.assertEqual(request.start_sample, 3200)
        self.assertEqual(request.end_sample, 4800)
        self.assertEqual((request.start_ms, request.end_ms), (200.0, 300.0))
        self.assertEqual(sim.audio_bytes(1), utterance.pcm)
        self.assertEqual(sim.audio_chunks(1), tuple(
            utterance.pcm[i : i + 1280] for i in range(0, len(utterance.pcm), 1280)
        ))

        self.assertEqual(sim.deliver_next().text, "he")
        results = session.poll_results()
        self.assertEqual(len(results), 1)
        first = results[0]
        self.assertEqual(
            (first.recognition_generation, first.turn_id, first.utterance_id),
            (1, "turn-A", 1),
        )
        self.assertEqual((first.state, first.terminal, first.is_final), ("partial", False, False))
        self.assertEqual(first.text, "he")
        self.assertEqual(first.revision, 1)
        self.assertEqual((first.start_sample, first.end_sample), (3200, 4800))
        self.assertEqual((first.start_ms, first.end_ms), (200.0, 300.0))
        self.assertIsNone(first.reason)
        self.assertIsNone(first.error_code)

        sim.deliver_next()
        second = session.poll_results()[0]
        self.assertEqual((second.state, second.terminal, second.is_final), ("partial", False, False))
        self.assertEqual((second.text, second.revision), ("hello", 2))

        sim.deliver_next()
        final = session.poll_results()[0]
        self.assertEqual((final.state, final.terminal, final.is_final), ("completed", True, True))
        self.assertEqual((final.text, final.revision), ("hello world", 3))
        self.assertIsNone(final.reason)
        self.assertIsNone(final.error_code)
        self.assertEqual(session.results, callback_results)
        self.assertEqual(len(session.results), 3)
        self.assertEqual(sum(1 for r in session.results if r.terminal), 1)
        self.assertEqual(session.diagnostics().active_generations, ())
        self.assertEqual(session.diagnostics().terminal_results, 1)
        self.assertEqual(sim.active_generations, ())

        # Late duplicate final/partial/error for the same generation are ignored.
        self.assertTrue(sim.emit_final(1, "late duplicate"))
        self.assertTrue(sim.emit_partial(1, "late partial"))
        self.assertTrue(sim.emit_error(1, "late_error"))
        self.assertEqual(session.poll_results(), [])
        self.assertEqual(len(session.results), 3)
        self.assertEqual(session.results[-1].text, "hello world")
        self.assertGreaterEqual(session.diagnostics().dropped_events, 3)
        self.assertFalse(session.cancel(1))
        session.close()
        with self.assertRaises(AsrSessionClosedError):
            session.submit_utterance(utterance, turn_id="turn-A")

    def test_partial_only_is_not_final_and_sequence_dedup_ordering(self):
        sim = ScriptedAsrTransport()
        session = AsrSession(sim, FMT16, config=AsrConfig(final_timeout_ms=None))
        utterance = _utt(1, duration_ms=40)
        generation = session.submit_utterance(utterance, turn_id="t")
        self.assertEqual(session.poll_results(), [])
        self.assertTrue(sim.emit_partial(generation, "a", sequence=1))
        self.assertEqual(session.poll_results()[0].text, "a")
        # Duplicate/out-of-order sequence numbers are dropped.
        sim.emit_partial(generation, "duplicate", sequence=1)
        sim.emit_partial(generation, "older", sequence=0)
        self.assertEqual(session.poll_results(), [])
        sim.emit_partial(generation, "ab", sequence=2)
        self.assertEqual(session.poll_results()[0].text, "ab")
        sim.emit_partial(generation, "ab", sequence=3)  # same text duplicate
        self.assertEqual(session.poll_results(), [])
        # Lower-sequence final is stale; recognition remains non-terminal.
        sim.emit_final(generation, "stale-final", sequence=2)
        self.assertEqual(session.poll_results(), [])
        self.assertEqual(session.diagnostics().active_generations, (1,))
        self.assertFalse(any(r.terminal for r in session.results))
        sim.emit_final(generation, "abc", sequence=4)
        final = session.poll_results()[0]
        self.assertEqual((final.state, final.terminal, final.is_final, final.text), ("completed", True, True, "abc"))
        sim.emit_final(generation, "late-after-final", sequence=5)
        sim.emit_partial(generation, "late-partial", sequence=6)
        self.assertEqual(session.poll_results(), [])
        self.assertEqual(sum(1 for r in session.results if r.terminal), 1)

        # Without sequence numbers, duplicate partial text and post-final events
        # are still harmless/ignored.
        g2 = session.submit_utterance(_utt(2, duration_ms=40, start_ms=100), turn_id="t")
        self.assertTrue(sim.emit_partial(g2, "x"))
        self.assertTrue(sim.emit_partial(g2, "x"))  # duplicate text dropped
        self.assertEqual(len(session.poll_results()), 1)
        sim.emit_partial(g2, "xy")
        sim.emit_final(g2, "xyz")
        results = session.poll_results()
        self.assertEqual([r.text for r in results], ["xy", "xyz"])
        sim.emit_final(g2, "second-final")
        sim.emit_partial(g2, "late")
        sim.emit_error(g2, "late_error")
        self.assertEqual(session.poll_results(), [])
        self.assertEqual(len([r for r in session.results if r.terminal]), 2)

    def test_audio_sent_in_order_and_concurrent_utterances_out_of_order_finals(self):
        sim = ScriptedAsrTransport()
        session = AsrSession(
            sim,
            FMT16,
            config=AsrConfig(
                audio_chunk_ms=20,
                final_timeout_ms=None,
                max_active_recognitions=2,
                max_pending_utterances=2,
            ),
        )
        u1 = _utt(1, duration_ms=100, start_ms=200, value=100)
        u2 = _utt(2, duration_ms=60, start_ms=500, value=200)
        g1 = session.submit_utterance(u1, turn_id="turn-1")
        g2 = session.submit_utterance(u2, turn_id="turn-2")
        self.assertEqual((g1, g2), (1, 2))
        self.assertEqual(sim.opened_generations, (1, 2))
        self.assertEqual(sim.active_generations, (1, 2))
        self.assertEqual(sim.audio_bytes(1), u1.pcm)
        self.assertEqual(sim.audio_bytes(2), u2.pcm)
        expected_chunks_1 = tuple(u1.pcm[i : i + 640] for i in range(0, len(u1.pcm), 640))
        expected_chunks_2 = tuple(u2.pcm[i : i + 640] for i in range(0, len(u2.pcm), 640))
        self.assertEqual(sim.audio_chunks(1), expected_chunks_1)
        self.assertEqual(sim.audio_chunks(2), expected_chunks_2)
        self.assertEqual(
            sim.send_log,
            tuple((1, len(c)) for c in expected_chunks_1)
            + tuple((2, len(c)) for c in expected_chunks_2),
        )
        self.assertEqual(sim.request(2).start_sample, 8000)
        self.assertEqual(sim.request(2).end_sample, 8960)
        # The second utterance is sent while the first still awaits final.
        sim.emit_final(2, "second")
        sim.emit_final(1, "first")
        results = session.poll_results()
        self.assertEqual([r.recognition_generation for r in results], [2, 1])
        self.assertEqual([r.text for r in results], ["second", "first"])
        self.assertTrue(all(r.terminal and r.is_final for r in results))
        self.assertEqual(sim.active_generations, ())
        self.assertEqual(sum(1 for r in session.results if r.terminal), 2)

    def test_timeout_partial_not_commit_cleanup_late_ignored_and_recovery(self):
        sim = ScriptedAsrTransport()
        session = AsrSession(
            sim,
            FMT16,
            config=AsrConfig(final_timeout_ms=100, max_active_recognitions=1),
        )
        utterance = _utt(1, duration_ms=40)
        g1 = session.submit_utterance(utterance, turn_id="turn-A")
        sim.emit_partial(g1, "temporary")
        partial = session.poll_results()[0]
        self.assertEqual((partial.state, partial.terminal, partial.is_final), ("partial", False, False))
        self.assertEqual(session.advance(60), [])
        self.assertEqual(session.diagnostics().active_generations, (1,))
        self.assertEqual(session.advance(30), [])
        self.assertEqual(session.diagnostics().active_generations, (1,))
        # A partial does not reset/extend the total final-wait timeout.
        sim.emit_partial(g1, "temporary2")
        partial2 = session.poll_results()[0]
        self.assertEqual(partial2.revision, 2)
        timeout_results = session.advance(10)  # total 100 ms
        self.assertEqual(len(timeout_results), 1)
        timed_out = timeout_results[0]
        self.assertEqual((timed_out.state, timed_out.terminal, timed_out.is_final), ("failed", True, False))
        self.assertEqual((timed_out.error_code, timed_out.reason), ("asr_timeout", "asr_timeout"))
        self.assertIsNone(timed_out.text)  # partial is never promoted to final
        self.assertEqual(timeout_results, session.results[-1:])
        self.assertEqual(sim.cancelled_calls, ((1, "asr_timeout"),))
        self.assertEqual(sim.active_generations, ())
        self.assertTrue(sim.emit_final(g1, "late"))
        self.assertEqual(session.poll_results(), [])
        self.assertEqual(len([r for r in session.results if r.terminal]), 1)

        # Recovery: same business turn_id works, late old final cannot interfere.
        g2 = session.submit_utterance(_utt(2, duration_ms=40, start_ms=100), turn_id="turn-A")
        self.assertEqual(g2, 2)
        sim.emit_final(g2, "recovered")
        completed = session.poll_results()[0]
        self.assertEqual((completed.recognition_generation, completed.state, completed.text), (2, "completed", "recovered"))
        self.assertEqual([r.recognition_generation for r in session.results if r.terminal], [1, 2])

        # timeout=None disables deterministic timeout.
        sim_no_timeout = ScriptedAsrTransport()
        session_no_timeout = AsrSession(sim_no_timeout, FMT16, config=AsrConfig(final_timeout_ms=None))
        g3 = session_no_timeout.submit_utterance(_utt(3, duration_ms=40), turn_id="t")
        self.assertEqual(session_no_timeout.advance(999999), [])
        self.assertEqual(session_no_timeout.diagnostics().active_generations, (g3,))
        sim_no_timeout.emit_final(g3, "eventually")
        self.assertEqual(session_no_timeout.poll_results()[0].state, "completed")

    def test_service_protocol_errors_and_transport_failures_cleanup_recovery(self):
        sim = ScriptedAsrTransport(
            [AsrScript(error_code="service_unavailable", final="must_not_final")],
            auto_emit=True,
        )
        session = AsrSession(sim, FMT16, config=AsrConfig(final_timeout_ms=None))
        g1 = session.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        results = session.poll_results()
        self.assertEqual(len(results), 1)
        failed = results[0]
        self.assertEqual((failed.state, failed.terminal, failed.is_final), ("failed", True, False))
        self.assertEqual((failed.error_code, failed.reason), ("service_unavailable", "service_unavailable"))
        self.assertIsNone(failed.text)
        self.assertEqual(sim.cancelled_calls, ((1, "service_unavailable"),))
        self.assertEqual(sim.active_generations, ())
        # Auto-emitted late final after the error is ignored.
        self.assertTrue(sim.emit_final(g1, "late"))
        self.assertEqual(session.poll_results(), [])
        self.assertEqual(sum(1 for r in session.results if r.terminal), 1)
        g2 = session.submit_utterance(_utt(2, duration_ms=40), turn_id="t")
        sim.emit_final(g2, "recovered")
        self.assertEqual(session.poll_results()[0].state, "completed")

        # Unsafe error tokens are sanitized rather than reflected as text.
        sim2 = ScriptedAsrTransport([AsrScript(error_code="bad code!\nsecret")], auto_emit=True)
        session2 = AsrSession(sim2, FMT16)
        session2.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        failed2 = session2.poll_results()[0]
        self.assertEqual((failed2.state, failed2.error_code, failed2.reason), ("failed", "service_error", "service_error"))
        self.assertIsNone(failed2.text)

        # Unknown/protocol event and invalid sequence fail only that recognition.
        sim3 = ScriptedAsrTransport()
        session3 = AsrSession(sim3, FMT16)
        g3 = session3.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        self.assertTrue(sim3.emit_event(AsrTransportEvent(type="bogus", recognition_generation=g3, text="x")))
        failed3 = session3.poll_results()[0]
        self.assertEqual((failed3.state, failed3.error_code), ("failed", "protocol_error"))
        self.assertEqual(sim3.cancelled_calls, ((g3, "protocol_error"),))
        self.assertEqual(sim3.active_generations, ())

        sim4 = ScriptedAsrTransport()
        session4 = AsrSession(sim4, FMT16)
        g4 = session4.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        sim4.emit_event(AsrTransportEvent(type="partial", recognition_generation=g4, text="x", sequence=True))
        failed4 = session4.poll_results()[0]
        self.assertEqual((failed4.state, failed4.error_code), ("failed", "protocol_error"))
        # Non-string final text is rejected as protocol_error too.
        sim5 = ScriptedAsrTransport()
        session5 = AsrSession(sim5, FMT16)
        g5 = session5.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        sim5.emit_event(AsrTransportEvent(type="final", recognition_generation=g5, text=None))
        failed5 = session5.poll_results()[0]
        self.assertEqual((failed5.state, failed5.error_code), ("failed", "protocol_error"))

        # send_audio failure becomes terminal transport_error and new turns work.
        class FailingSendTransport(ScriptedAsrTransport):
            def __init__(self):
                super().__init__()
                self.failed = False

            def send_audio(self, recognition_generation, pcm):
                if not self.failed:
                    self.failed = True
                    raise RuntimeError("synthetic send failure")
                return super().send_audio(recognition_generation, pcm)

        sim6 = FailingSendTransport()
        session6 = AsrSession(sim6, FMT16, config=AsrConfig(final_timeout_ms=None))
        g6 = session6.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        failed6 = session6.poll_results()[0]
        self.assertEqual((failed6.state, failed6.error_code, failed6.reason), ("failed", "transport_error", "transport_error"))
        self.assertEqual(sim6.cancelled_calls, ((g6, "transport_error"),))
        self.assertEqual(sim6.active_generations, ())
        g7 = session6.submit_utterance(_utt(2, duration_ms=40), turn_id="t")
        self.assertEqual(g7, 2)
        sim6.emit_final(g7, "ok")
        self.assertEqual(session6.poll_results()[0].state, "completed")

        # transport.poll failure fails active recognition cleanly; queue/next works.
        class PollFailingTransport(ScriptedAsrTransport):
            def __init__(self):
                super().__init__()
                self.fail_poll = True

            def poll(self):
                if self.fail_poll:
                    self.fail_poll = False
                    raise RuntimeError("synthetic poll failure")
                return super().poll()

        sim7 = PollFailingTransport()
        session7 = AsrSession(sim7, FMT16, config=AsrConfig(final_timeout_ms=None))
        g8 = session7.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        failed7 = session7.poll_results()[0]
        self.assertEqual((failed7.state, failed7.error_code), ("failed", "transport_error"))
        self.assertEqual(sim7.active_generations, ())
        g9 = session7.submit_utterance(_utt(2, duration_ms=40), turn_id="t")
        self.assertEqual(g9, 2)
        sim7.emit_final(g9, "recovered")
        self.assertEqual(session7.poll_results()[0].state, "completed")

    def test_cancel_queued_active_supersede_replace_validation_and_close(self):
        sim = ScriptedAsrTransport()
        session = AsrSession(
            sim,
            FMT16,
            config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=2,
            ),
        )
        u1 = _utt(1, duration_ms=40, value=100)
        u2 = _utt(2, duration_ms=40, start_ms=100, value=200)
        u3 = _utt(3, duration_ms=40, start_ms=200, value=300)
        g1 = session.submit_utterance(u1, turn_id="t")
        g2 = session.submit_utterance(u2, turn_id="t")
        g3 = session.submit_utterance(u3, turn_id="t")
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(session.diagnostics().pending_utterances, 2)
        self.assertTrue(session.cancel(g2))  # queued cancellation
        cancelled2 = session.poll_results()[0]
        self.assertEqual((cancelled2.recognition_generation, cancelled2.state, cancelled2.reason), (2, "cancelled", "cancelled"))
        self.assertIsNone(cancelled2.text)
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(sim.cancelled_generations, ())
        self.assertFalse(session.cancel(g2))
        self.assertFalse(session.cancel(99))
        self.assertTrue(session.cancel(g1, "user_cancel"))
        cancelled1 = session.poll_results()[0]
        self.assertEqual((cancelled1.recognition_generation, cancelled1.state, cancelled1.reason), (1, "cancelled", "user_cancel"))
        self.assertEqual(sim.cancelled_calls, ((1, "user_cancel"),))
        self.assertEqual(sim.opened_generations, (1, 3))
        self.assertEqual(sim.audio_bytes(3), u3.pcm)
        self.assertTrue(sim.emit_final(1, "late-old"))
        sim.emit_final(g3, "three")
        results = session.poll_results()
        self.assertEqual(results[0].recognition_generation, 3)
        self.assertEqual((results[0].state, results[0].text), ("completed", "three"))
        self.assertEqual(
            sorted((r.recognition_generation, r.state) for r in session.results if r.terminal),
            [(1, "cancelled"), (2, "cancelled"), (3, "completed")],
        )

        # supersede_all terminates active and queued once; late events are dropped.
        sim2 = ScriptedAsrTransport()
        session2 = AsrSession(
            sim2,
            FMT16,
            config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=2,
                max_pending_utterances=2,
            ),
        )
        s1 = session2.submit_utterance(u1, turn_id="t")
        s2 = session2.submit_utterance(u2, turn_id="t")
        s3 = session2.submit_utterance(u3, turn_id="t")
        self.assertEqual(session2.diagnostics().active_generations, (s1, s2))
        self.assertEqual(session2.diagnostics().pending_utterances, 1)
        self.assertEqual(session2.supersede_all("new_turn"), 3)
        superseded = session2.poll_results()
        self.assertEqual(len(superseded), 3)
        self.assertEqual({r.state for r in superseded}, {"superseded"})
        self.assertTrue(all(r.terminal and not r.is_final and r.text is None for r in superseded))
        self.assertTrue(all(r.reason == "new_turn" for r in superseded))
        self.assertEqual(sim2.cancelled_calls, ((s1, "new_turn"), (s2, "new_turn")))
        self.assertEqual(session2.diagnostics().active_generations, ())
        self.assertEqual(session2.diagnostics().pending_utterances, 0)
        self.assertTrue(sim2.emit_final(s1, "late"))
        self.assertEqual(session2.poll_results(), [])
        s4 = session2.submit_utterance(_utt(4, duration_ms=40, value=400), turn_id="t")
        sim2.emit_final(s4, "four")
        self.assertEqual(session2.poll_results()[0].text, "four")

        # replace_with validates first, then supersedes old and starts new cleanly.
        sim3 = ScriptedAsrTransport()
        session3 = AsrSession(sim3, FMT16, config=AsrConfig(final_timeout_ms=None))
        old = session3.submit_utterance(u1, turn_id="same-turn")
        bad = VadUtterance(
            utterance_id=1,
            format=FMT16,
            pcm=b"\x00\x00",
            start_sample=0,
            end_sample=100,
            start_ms=0.0,
            end_ms=6.25,
            reason="silence",
            pre_roll_ms=0.0,
        )
        with self.assertRaises(ValueError):
            session3.replace_with(bad, turn_id="same-turn")
        self.assertEqual(session3.diagnostics().active_generations, (old,))
        new = session3.replace_with(u2, turn_id="same-turn", reason="replaced")
        self.assertEqual(new, 2)
        replaced_results = session3.poll_results()
        old_result = [r for r in replaced_results if r.recognition_generation == old][0]
        self.assertEqual((old_result.state, old_result.reason, old_result.text), ("superseded", "replaced", None))
        self.assertEqual(sim3.opened_generations, (1, 2))
        self.assertEqual(sim3.audio_bytes(2), u2.pcm)
        self.assertEqual(sim3.cancelled_calls, ((old, "replaced"),))
        self.assertTrue(sim3.emit_final(old, "old-late"))
        sim3.emit_final(new, "new-final")
        result_new = session3.poll_results()[0]
        self.assertEqual((result_new.recognition_generation, result_new.state, result_new.text), (2, "completed", "new-final"))
        self.assertEqual(len([r for r in session3.results if r.terminal]), 2)

        # close cancels active/queued uniquely, closes transport, then refuses work.
        sim4 = ScriptedAsrTransport()
        callback_results = []
        session4 = AsrSession(
            sim4,
            FMT16,
            config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=2,
            ),
            on_result=callback_results.append,
        )
        c1 = session4.submit_utterance(u1, turn_id="t")
        c2 = session4.submit_utterance(u2, turn_id="t")
        session4.close()
        self.assertTrue(session4.closed)
        self.assertTrue(sim4.closed)
        closed_results = session4.poll_results()
        self.assertEqual(len(closed_results), 2)
        self.assertEqual(callback_results, closed_results)
        self.assertEqual({r.recognition_generation for r in closed_results}, {c1, c2})
        self.assertTrue(all(r.state == "cancelled" and r.terminal and r.text is None and r.reason == "session_closed" for r in closed_results))
        self.assertEqual(sim4.cancelled_calls, ((c1, "session_closed"),))
        self.assertEqual(session4.diagnostics().active_generations, ())
        self.assertEqual(session4.diagnostics().pending_utterances, 0)
        self.assertFalse(session4.cancel(c1))
        self.assertEqual(session4.cancel_all(), 0)
        self.assertEqual(session4.supersede_all(), 0)
        with self.assertRaises(AsrSessionClosedError):
            session4.replace_with(u2, turn_id="t")
        with self.assertRaises(AsrSessionClosedError):
            session4.submit_utterance(u2, turn_id="t")
        self.assertEqual(session4.poll_results(), [])
        self.assertEqual(session4.advance(100), [])
        session4.close()
        self.assertFalse(sim4.emit_final(c1, "late"))

    def test_same_business_ids_reuse_and_late_old_events_isolated(self):
        sim = ScriptedAsrTransport()
        session = AsrSession(sim, FMT16, config=AsrConfig(final_timeout_ms=None))
        old = _utt(1, duration_ms=40, start_ms=100, value=100)
        g1 = session.submit_utterance(old, turn_id="reuse")
        sim.emit_final(g1, "old")
        self.assertEqual(session.poll_results()[0].text, "old")
        # New stream reuses the same business turn_id and utterance_id=1.
        new = _utt(1, duration_ms=60, start_ms=500, value=200)
        g2 = session.submit_utterance(new, turn_id="reuse")
        self.assertEqual((g1, g2), (1, 2))
        self.assertTrue(sim.emit_partial(g1, "old-late"))
        self.assertTrue(sim.emit_final(g1, "old-overwrite"))
        self.assertTrue(sim.emit_error(g1, "old_error"))
        self.assertEqual(session.poll_results(), [])
        self.assertEqual(session.diagnostics().active_generations, (g2,))
        sim.emit_final(g2, "new")
        result = session.poll_results()[0]
        self.assertEqual((result.recognition_generation, result.turn_id, result.utterance_id), (2, "reuse", 1))
        self.assertEqual((result.state, result.text), ("completed", "new"))
        self.assertEqual(
            [(r.recognition_generation, r.turn_id, r.utterance_id, r.state, r.text) for r in session.results if r.terminal],
            [(1, "reuse", 1, "completed", "old"), (2, "reuse", 1, "completed", "new")],
        )

    def test_previous_waiting_final_does_not_drop_next_audio_and_bounded_overload(self):
        sim = ScriptedAsrTransport()
        session = AsrSession(
            sim,
            FMT16,
            config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=1,
            ),
        )
        u1 = _utt(1, duration_ms=100, value=100)
        u2 = _utt(2, duration_ms=60, start_ms=200, value=200)
        u3 = _utt(3, duration_ms=40, start_ms=300, value=300)
        g1 = session.submit_utterance(u1, turn_id="t")
        g2 = session.submit_utterance(u2, turn_id="t")
        g3 = session.submit_utterance(u3, turn_id="t")  # bounded queue overflow
        overload = session.poll_results()[0]
        self.assertEqual((overload.recognition_generation, overload.state, overload.error_code), (g3, "failed", "overload"))
        self.assertTrue(overload.terminal)
        self.assertFalse(overload.is_final)
        self.assertIsNone(overload.text)
        self.assertEqual(sim.opened_generations, (g1,))
        self.assertEqual(sim.audio_bytes(g2), b"")
        self.assertEqual(sim.audio_bytes(g3), b"")
        self.assertEqual(session.diagnostics().active_generations, (g1,))
        self.assertEqual(session.diagnostics().pending_utterances, 1)
        # First utterance still pending final; second audio is queued, not lost.
        sim.emit_final(g1, "one")
        started_after_final = session.poll_results()
        self.assertEqual(started_after_final[0].state, "completed")
        self.assertEqual(started_after_final[0].text, "one")
        self.assertEqual(sim.opened_generations, (1, 2))
        self.assertEqual(sim.audio_bytes(g2), u2.pcm)
        self.assertEqual(sim.active_generations, (2,))
        sim.emit_final(g2, "two")
        completed2 = session.poll_results()[0]
        self.assertEqual((completed2.recognition_generation, completed2.state, completed2.text), (g2, "completed", "two"))
        self.assertEqual(
            sorted((r.recognition_generation, r.state) for r in session.results if r.terminal),
            [(1, "completed"), (2, "completed"), (3, "failed")],
        )
        # After overflow, new work still recovers.
        g4 = session.submit_utterance(_utt(4, duration_ms=40, value=400), turn_id="t")
        sim.emit_final(g4, "four")
        self.assertEqual(session.poll_results()[0].text, "four")

    def test_validation_errors_do_not_mutate_or_consume_generations(self):
        sim = ScriptedAsrTransport()
        session = AsrSession(sim, FMT16)
        valid = _utt(1, duration_ms=40)
        with self.assertRaises(ValueError):
            session.submit_utterance(valid, turn_id="")
        with self.assertRaises(TypeError):
            session.submit_utterance(object(), turn_id="t")
        with self.assertRaises(AudioFormatError):
            session.submit_utterance(_utt(1, duration_ms=40, rate=24000), turn_id="t")
        with self.assertRaises(ValueError):
            session.submit_utterance(
                VadUtterance(
                    utterance_id=1,
                    format=FMT16,
                    pcm=b"",
                    start_sample=0,
                    end_sample=1,
                    start_ms=0.0,
                    end_ms=0.0625,
                    reason="silence",
                    pre_roll_ms=0.0,
                ),
                turn_id="t",
            )
        with self.assertRaises(ValueError):
            bad_pcm = VadUtterance(
                utterance_id=1,
                format=FMT16,
                pcm=b"\x00\x00",
                start_sample=0,
                end_sample=2,
                start_ms=0.0,
                end_ms=0.125,
                reason="silence",
                pre_roll_ms=0.0,
            )
            session.submit_utterance(bad_pcm, turn_id="t")
        with self.assertRaises(ValueError):
            session.submit_utterance(
                VadUtterance(
                    utterance_id=1,
                    format=FMT16,
                    pcm=b"\x00\x00",
                    start_sample=0,
                    end_sample=2,
                    start_ms=0.0,
                    end_ms=0.125,
                    reason="silence",
                    pre_roll_ms=0.0,
                ),
                turn_id="t",
            )
        self.assertEqual(sim.opened_generations, ())
        self.assertEqual(session.diagnostics().next_generation, 1)
        generation = session.submit_utterance(valid, turn_id="t")
        self.assertEqual(generation, 1)

    def test_callback_exceptions_are_counted_and_do_not_break_session(self):
        sim = ScriptedAsrTransport([AsrScript(final="ok")], auto_emit=True)
        session = AsrSession(sim, FMT16, on_result=lambda result: (_ for _ in ()).throw(RuntimeError("callback")))
        session.submit_utterance(_utt(1, duration_ms=40), turn_id="t")
        results = session.poll_results()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].state, "completed")
        self.assertEqual(session.diagnostics().callback_errors, 1)
        self.assertEqual(session.diagnostics().terminal_results, 1)


class VoiceInputPipelineTests(unittest.TestCase):
    def test_pipeline_vad_asr_end_to_end_chunked_reuse_and_late_isolation(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=60,
            pre_roll_ms=40,
            max_utterance_ms=2000,
        )
        stream = (
            _silence(20)
            + _tone(20, amp=0.8)  # rejected noise
            + _silence(40)
            + _tone(40)  # utterance 1
            + _silence(80)
            + _tone(40)  # utterance 2
            + _silence(80)
            + _tone(40)  # utterance 3 (same turn_id reuse)
            + _silence(100)
        )
        sim = ScriptedAsrTransport(
            [
                AsrScript(partials=("p1",), final="final-1"),
                AsrScript(partials=("p2",), final="final-2"),
                AsrScript(final="final-3"),
            ],
            auto_emit=True,
        )
        vad_events = []
        asr_results = []
        pipeline = VoiceInputPipeline(
            FMT16,
            vad_config=cfg,
            asr_transport=sim,
            asr_config=AsrConfig(final_timeout_ms=None),
            turn_id="reuse-turn",
            input_generation=11,
            on_vad_event=vad_events.append,
            on_asr_result=asr_results.append,
        )
        self.assertEqual(pipeline.turn_id, "reuse-turn")
        self.assertEqual(pipeline.input_generation, 11)
        fed_events = []
        for i in range(0, len(stream), 37):
            fed_events.extend(pipeline.feed(stream[i : i + 37]))
        finish_events = pipeline.finish_input()
        self.assertEqual(finish_events, [])
        self.assertEqual(pipeline.finish_input(), [])
        self.assertEqual(fed_events, vad_events)
        self.assertEqual([e.type for e in vad_events].count("noise_rejected"), 1)
        speech_ends = [e for e in vad_events if e.type == "speech_end"]
        self.assertEqual(len(speech_ends), 3)
        self.assertEqual([e.utterance.utterance_id for e in speech_ends], [1, 2, 3])
        self.assertTrue(all(e.input_generation == 11 for e in vad_events))
        unread = pipeline.poll_asr()
        self.assertEqual(unread, asr_results)
        self.assertEqual(pipeline.poll_asr(), [])
        self.assertEqual(pipeline.results, asr_results)
        self.assertEqual(
            [(r.recognition_generation, r.utterance_id, r.state, r.is_final, r.text) for r in asr_results],
            [
                (1, 1, "partial", False, "p1"),
                (1, 1, "completed", True, "final-1"),
                (2, 2, "partial", False, "p2"),
                (2, 2, "completed", True, "final-2"),
                (3, 3, "completed", True, "final-3"),
            ],
        )
        self.assertTrue(all(r.turn_id == "reuse-turn" for r in asr_results))
        for index in range(3):
            self.assertEqual(sim.audio_bytes(index + 1), speech_ends[index].utterance.pcm)
            request = sim.request(index + 1)
            self.assertEqual(request.start_sample, speech_ends[index].utterance.start_sample)
            # Streaming recognition opens at speech_start before the endpoint is known.
            self.assertIsNone(request.end_sample)
            self.assertIsNone(request.end_ms)
            completed = [
                r for r in asr_results
                if r.recognition_generation == index + 1 and r.terminal
            ]
            self.assertEqual(len(completed), 1)
            self.assertEqual(completed[0].end_sample, speech_ends[index].utterance.end_sample)
        self.assertEqual(
            [(r.recognition_generation, r.state) for r in pipeline.results if r.terminal],
            [(1, "completed"), (2, "completed"), (3, "completed")],
        )
        with self.assertRaises(AudioInputClosedError):
            pipeline.feed(b"\x00\x00")

    def test_pipeline_reused_turn_id_third_utterance_and_late_old_event(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=60,
            pre_roll_ms=0,
            max_utterance_ms=2000,
        )
        sim = ScriptedAsrTransport(
            [AsrScript(final="one"), AsrScript(final="two")],
            auto_emit=True,
        )
        pipeline = VoiceInputPipeline(
            FMT16,
            vad_config=cfg,
            asr_transport=sim,
            turn_id="same",
            input_generation=1,
        )
        first_stream = _tone(40) + _silence(80)
        first_events = []
        for i in range(0, len(first_stream), 11):
            first_events.extend(pipeline.feed(first_stream[i : i + 11]))
        self.assertEqual([e.type for e in first_events], ["speech_start", "speech_end"])
        self.assertEqual(pipeline.poll_asr()[-1].text, "one")
        # Reuse the exact same business turn_id for a new utterance/input stream.
        pipeline.begin_turn("same")
        second_stream = _tone(60) + _silence(100)
        second_events = []
        for i in range(0, len(second_stream), 53):
            second_events.extend(pipeline.feed(second_stream[i : i + 53]))
        self.assertEqual([e.type for e in second_events], ["speech_start", "speech_end"])
        results = pipeline.poll_asr()
        self.assertEqual([(r.recognition_generation, r.turn_id, r.state, r.text) for r in results], [(2, "same", "completed", "two")])
        self.assertEqual(len([r for r in pipeline.results if r.terminal]), 2)
        # Late callback for old generation cannot affect the reused turn_id.
        sim.emit_final(1, "late-old")
        sim.emit_final(2, "late-new")
        self.assertEqual(pipeline.poll_asr(), [])
        self.assertEqual([r.recognition_generation for r in pipeline.results], [1, 2])

    def test_pipeline_timeout_recovery_and_close_cleanup(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=40,
            pre_roll_ms=0,
            max_utterance_ms=2000,
        )
        sim = ScriptedAsrTransport(auto_emit=False)
        pipeline = VoiceInputPipeline(
            FMT16,
            vad_config=cfg,
            asr_transport=sim,
            asr_config=AsrConfig(final_timeout_ms=50),
            input_generation=2,
        )
        utterance_audio = _tone(40) + _silence(40)
        events = pipeline.feed(utterance_audio)
        self.assertEqual([e.type for e in events], ["speech_start", "speech_end"])
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(sim.audio_bytes(1), events[1].utterance.pcm)
        timed_out = pipeline.advance(50)
        self.assertEqual(len(timed_out), 1)
        self.assertEqual((timed_out[0].state, timed_out[0].error_code), ("failed", "asr_timeout"))
        self.assertIsNone(timed_out[0].text)
        self.assertEqual(sim.cancelled_calls, ((1, "asr_timeout"),))
        # Late result for timed-out recognition is dropped.
        sim.emit_final(1, "late")
        self.assertEqual(pipeline.poll_asr(), [])
        # A new utterance on the same pipeline recovers.
        events2 = pipeline.feed(_tone(40) + _silence(40))
        self.assertEqual([e.type for e in events2], ["speech_start", "speech_end"])
        self.assertEqual(sim.opened_generations, (1, 2))
        sim.emit_final(2, "recovered")
        recovered = pipeline.poll_asr()
        self.assertEqual([(r.recognition_generation, r.state, r.text) for r in recovered], [(2, "completed", "recovered")])
        self.assertEqual(len([r for r in pipeline.results if r.terminal]), 2)
        # Third utterance stays active; closing cancels it uniquely and closes input.
        events3 = pipeline.feed(_tone(40) + _silence(40))
        self.assertEqual([e.type for e in events3], ["speech_start", "speech_end"])
        self.assertEqual(sim.opened_generations, (1, 2, 3))
        pipeline.close()
        self.assertTrue(pipeline.closed)
        self.assertTrue(sim.closed)
        closed_results = pipeline.poll_asr()
        self.assertEqual(len(closed_results), 1)
        closed = closed_results[0]
        self.assertEqual((closed.recognition_generation, closed.state, closed.terminal, closed.text), (3, "cancelled", True, None))
        self.assertEqual(closed.reason, "session_closed")
        self.assertEqual(pipeline.results[-1], closed)
        self.assertEqual(pipeline.poll_asr(), [])
        with self.assertRaises(AudioInputClosedError):
            pipeline.feed(b"\x00\x00")
        with self.assertRaises(AudioInputClosedError):
            pipeline.finish_input()
        pipeline.close()

    def test_pipeline_callbacks_errors_and_validation(self):
        cfg = VadConfig(onset_frames=1, min_silence_ms=40, pre_roll_ms=0)
        sim = ScriptedAsrTransport([AsrScript(final="ok")], auto_emit=True)
        pipeline = VoiceInputPipeline(
            FMT16,
            vad_config=cfg,
            asr_transport=sim,
            on_vad_event=lambda event: (_ for _ in ()).throw(RuntimeError("vad callback")),
            on_asr_result=lambda result: (_ for _ in ()).throw(RuntimeError("asr callback")),
        )
        events = pipeline.feed(_tone(20) + _silence(60))
        self.assertEqual([e.type for e in events], ["speech_start", "speech_end"])
        results = pipeline.poll_asr()
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].state, "completed")
        self.assertEqual(pipeline.vad_callback_errors, 2)  # speech_start + speech_end
        self.assertEqual(pipeline.asr_callback_errors, 1)
        with self.assertRaises(AudioFormatError):
            VoiceInputPipeline(PcmFormat(sample_rate=44100), asr_transport=sim)
        with self.assertRaises(ValueError):
            VoiceInputPipeline(FMT16, asr_transport=sim, turn_id="")
        with self.assertRaises(TypeError):
            VoiceInputPipeline(FMT16, asr_transport=sim, on_vad_event="bad")
        with self.assertRaises(TypeError):
            VoiceInputPipeline(FMT16, asr_transport=sim, on_asr_result="bad")
        # Invalid begin_turn does not change the bound turn_id.
        with self.assertRaises(ValueError):
            pipeline.begin_turn("")
        self.assertEqual(pipeline.turn_id, "turn-1")


class StreamingPipelineTests(unittest.TestCase):
    @staticmethod
    def _cfg(**overrides):
        values = dict(
            onset_frames=2,
            min_silence_ms=60,
            pre_roll_ms=20,
            max_utterance_ms=2000,
        )
        values.update(overrides)
        return VadConfig(**values)

    def _pipeline(
        self,
        sim,
        *,
        cfg=None,
        asr_config=None,
        turn_id="stream-turn",
        input_generation=1,
        on_vad_event=None,
        on_asr_result=None,
    ):
        return VoiceInputPipeline(
            FMT16,
            frame_ms=20,
            vad_config=cfg or self._cfg(),
            asr_transport=sim,
            asr_config=asr_config or AsrConfig(final_timeout_ms=None),
            turn_id=turn_id,
            input_generation=input_generation,
            on_vad_event=on_vad_event,
            on_asr_result=on_asr_result,
        )

    def test_streaming_opens_on_onset_sends_pcm_and_partials_before_speech_end(self):
        sim = ScriptedAsrTransport(
            [
                AsrScript(
                    partials=("early-1", "early-2"),
                    final="FINAL",
                    partial_at_bytes=(640, 1280),
                )
            ],
            auto_emit=True,
        )
        results_callback = []
        pipeline = self._pipeline(
            sim,
            on_asr_result=results_callback.append,
        )
        pre = _silence(20)  # one pre-roll frame
        speech = _tone(120)  # six 20 ms speech frames
        tail = _silence(20)

        # Pre-roll alone and the first speech frame are not yet confirmed.
        self.assertEqual(pipeline.feed(pre), [])
        self.assertEqual(pipeline.feed(speech[:640]), [])
        self.assertEqual(sim.opened_generations, ())
        self.assertEqual(pipeline.poll_asr(), [])
        self.assertEqual(results_callback, [])

        # Second speech frame confirms onset. Open happens now, and the initial
        # pre-roll + confirmation audio (60 ms = 1920 bytes) is sent immediately.
        events = pipeline.feed(speech[640:1280])
        self.assertEqual([e.type for e in events], ["speech_start"])
        start_event = events[0]
        self.assertEqual(start_event.start_sample, 0)
        self.assertEqual(start_event.end_sample, 960)
        self.assertEqual(start_event.pre_roll_ms, 20.0)
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(sim.active_generations, (1,))
        self.assertEqual(sim.ended_generations, ())
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        expected_initial = pre + speech[:1280]
        self.assertEqual(sim.audio_bytes(1), expected_initial)
        self.assertEqual(len(sim.audio_bytes(1)), 1920)
        request = sim.request(1)
        self.assertEqual(request.turn_id, "stream-turn")
        self.assertEqual(request.utterance_id, 1)
        self.assertEqual(request.start_sample, 0)
        self.assertIsNone(request.end_sample)
        self.assertIsNone(request.end_ms)

        # Scripted partials arrive before speech_end and never look final.
        partials = pipeline.poll_asr()
        self.assertEqual(partials, results_callback)
        self.assertEqual(
            [(r.state, r.terminal, r.is_final, r.text, r.revision) for r in partials],
            [
                ("partial", False, False, "early-1", 1),
                ("partial", False, False, "early-2", 2),
            ],
        )
        for partial in partials:
            self.assertIsNone(partial.end_sample)
            self.assertIsNone(partial.end_ms)
            self.assertEqual(partial.recognition_generation, 1)
            self.assertEqual(partial.turn_id, "stream-turn")
            self.assertEqual(partial.start_sample, 0)
            self.assertEqual(partial.start_ms, 0.0)
        self.assertFalse(any(r.terminal or r.is_final for r in pipeline.results))

        # Subsequent frames stream as they are fed, without ending audio.
        self.assertEqual(pipeline.feed(speech[1280:1920]), [])
        self.assertEqual(sim.audio_bytes(1), pre + speech[:1920])
        self.assertEqual(pipeline.poll_asr(), [])
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        for chunk in (speech[1920:1925], speech[1925:2560], speech[2560:]):
            self.assertEqual(pipeline.feed(chunk), [])
        self.assertEqual(sim.audio_bytes(1), pre + speech)
        self.assertTrue(pipeline.results[-1].state == "partial")
        self.assertFalse(any(r.terminal for r in pipeline.results))
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        self.assertEqual(sim.ended_generations, ())

        # Trailing silence below min_silence is held pending: bytes sent do not
        # change and nothing is duplicated or lost.
        audio_before_tail = sim.audio_bytes(1)
        self.assertEqual(pipeline.feed(tail), [])
        self.assertEqual(sim.audio_bytes(1), audio_before_tail)
        self.assertEqual(pipeline.feed(tail), [])
        self.assertEqual(sim.audio_bytes(1), audio_before_tail)
        self.assertEqual(sim.ended_generations, ())

        # Third silence frame reaches min_silence_ms=60: one speech_end, one
        # end_audio, then scripted final with the now-known endpoint.
        end_events = pipeline.feed(tail)
        self.assertEqual([e.type for e in end_events], ["speech_end"])
        utterance = end_events[0].utterance
        self.assertEqual(utterance.reason, "silence")
        self.assertEqual((utterance.start_sample, utterance.end_sample), (0, 2240))
        self.assertEqual(utterance.pcm, pre + speech)
        self.assertEqual(sim.audio_bytes(1), utterance.pcm)
        self.assertEqual(dict(sim.end_audio_counts), {1: 1})
        self.assertEqual(sim.ended_generations, (1,))
        self.assertEqual(sim.opened_generations, (1,))
        final_results = pipeline.poll_asr()
        self.assertEqual(len(final_results), 1)
        final = final_results[0]
        self.assertEqual(
            (final.state, final.terminal, final.is_final, final.text, final.revision),
            ("completed", True, True, "FINAL", 3),
        )
        self.assertEqual((final.end_sample, final.end_ms), (2240, 140.0))
        self.assertEqual(pipeline.results, results_callback)
        self.assertEqual(sum(1 for r in pipeline.results if r.terminal), 1)

        # More trailing silence after the endpoint cannot resend or resubmit.
        self.assertEqual(pipeline.feed(tail), [])
        self.assertEqual(pipeline.feed(tail), [])
        self.assertEqual(sim.audio_bytes(1), utterance.pcm)
        self.assertEqual(dict(sim.end_audio_counts), {1: 1})
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(pipeline.poll_asr(), [])

    def test_streaming_chunk_invariance_partials_before_end_and_exact_bytes(self):
        cfg = self._cfg(pre_roll_ms=20, min_silence_ms=60)
        stream = _silence(20) + _tone(100) + _silence(80)
        script = lambda: AsrScript(
            partials=("p1", "p2"),
            final="FINAL",
            partial_at_bytes=(1000, 2500),
        )

        def run(pattern):
            sim = ScriptedAsrTransport([script()], auto_emit=True)
            pipeline = self._pipeline(sim, cfg=cfg, turn_id="turn-X", input_generation=7)
            events = []
            if pattern == "whole":
                events.extend(pipeline.feed(stream))
            else:
                pos = 0
                index = 0
                while pos < len(stream):
                    size = pattern[index % len(pattern)]
                    events.extend(pipeline.feed(stream[pos : pos + size]))
                    pos += size
                    index += 1
            events.extend(pipeline.finish_input())
            results = pipeline.poll_asr()
            return pipeline, sim, events, results

        p_all, sim_all, events_all, results_all = run("whole")
        p_chunked, sim_chunked, events_chunked, results_chunked = run([1, 7, 13, 3])
        self.assertEqual(events_all, events_chunked)
        self.assertEqual(results_all, results_chunked)
        self.assertEqual(sim_all.audio_chunks(1), sim_chunked.audio_chunks(1))
        self.assertEqual(sim_all.send_log, sim_chunked.send_log)
        self.assertEqual(sim_all.request(1), sim_chunked.request(1))
        self.assertEqual(sim_all.end_audio_counts, sim_chunked.end_audio_counts)
        self.assertEqual(
            [(r.state, r.is_final, r.text, r.end_sample, r.end_ms) for r in results_all],
            [
                ("partial", False, "p1", None, None),
                ("partial", False, "p2", None, None),
                ("completed", True, "FINAL", 1920, 120.0),
            ],
        )
        speech_ends = [e for e in events_all if e.type == "speech_end"]
        self.assertEqual(len(speech_ends), 1)
        utterance = speech_ends[0].utterance
        self.assertEqual(sim_all.audio_bytes(1), utterance.pcm)
        self.assertEqual(b"".join(sim_all.audio_chunks(1)), utterance.pcm)
        self.assertEqual(dict(sim_all.end_audio_counts), {1: 1})
        # Both scripted partials became visible before end_audio was sent: the
        # second threshold (2500) is crossed while the sentence is still active.
        self.assertEqual(events_all[0].type, "speech_start")
        self.assertTrue(all(not r.terminal for r in results_all[:-1]))
        self.assertEqual(results_all[0].recognition_generation, 1)
        p_all.close()
        p_chunked.close()

    def test_pending_tail_silence_resume_finish_and_partial_frame_streaming(self):
        cfg = self._cfg(min_silence_ms=80, pre_roll_ms=20)
        # Resume within min_silence: held silence is emitted once before new speech.
        sim = ScriptedAsrTransport([AsrScript(final="OK")], auto_emit=True)
        pipeline = self._pipeline(sim, cfg=cfg)
        pre = _silence(20)
        speech1 = _tone(40)
        pause = _silence(40)  # two 20 ms frames < 80 ms
        speech2 = _tone(20)
        tail = _silence(80)  # four frames reach endpoint
        events = pipeline.feed(pre)
        events.extend(pipeline.feed(speech1[:640]))
        events.extend(pipeline.feed(speech1[640:]))
        self.assertEqual([e.type for e in events], ["speech_start"])
        initial_bytes = sim.audio_bytes(1)
        self.assertEqual(initial_bytes, pre + speech1)
        self.assertEqual(pipeline.feed(pause), [])
        self.assertEqual(sim.audio_bytes(1), initial_bytes)
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        self.assertEqual(pipeline.feed(speech2), [])
        self.assertEqual(sim.audio_bytes(1), pre + speech1 + pause + speech2)
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        end_events = pipeline.feed(tail)
        self.assertEqual([e.type for e in end_events], ["speech_end"])
        utterance = end_events[0].utterance
        self.assertEqual(utterance.reason, "silence")
        self.assertEqual(utterance.end_sample, 1920)  # 20 + 40 + 40 + 20 = 120 ms
        self.assertEqual(utterance.pcm, pre + speech1 + pause + speech2)
        self.assertEqual(sim.audio_bytes(1), utterance.pcm)
        self.assertEqual(dict(sim.end_audio_counts), {1: 1})
        final = pipeline.poll_asr()[-1]
        self.assertEqual(
            (final.state, final.is_final, final.end_sample, final.end_ms),
            ("completed", True, 1920, 120.0),
        )

        # finish_input with pending tail silence: tail is dropped, committed
        # speech is complete, end_audio once with input_end range.
        sim2 = ScriptedAsrTransport([AsrScript(final="ENDED")], auto_emit=True)
        pipeline2 = self._pipeline(sim2, cfg=cfg)
        pipeline2.feed(pre)
        pipeline2.feed(speech1)
        pipeline2.feed(_silence(20))  # single pending tail frame < 80 ms
        self.assertEqual(sim2.audio_bytes(1), pre + speech1)
        finish_events = pipeline2.finish_input()
        self.assertEqual([e.type for e in finish_events], ["speech_end"])
        utterance2 = finish_events[0].utterance
        self.assertEqual(utterance2.reason, "input_end")
        self.assertEqual(utterance2.end_sample, 960)  # 60 ms
        self.assertEqual(sim2.audio_bytes(1), utterance2.pcm)
        self.assertEqual(sim2.audio_bytes(1), pre + speech1)
        self.assertEqual(dict(sim2.end_audio_counts), {1: 1})
        self.assertEqual(pipeline2.finish_input(), [])
        final2 = pipeline2.poll_asr()[-1]
        self.assertEqual((final2.state, final2.end_sample), ("completed", 960))

        # A final partial PCM frame containing a complete sample is committed
        # before speech_end and matches the utterance bytes.
        sim3 = ScriptedAsrTransport([AsrScript(final="PARTIAL")], auto_emit=True)
        pipeline3 = self._pipeline(
            sim3,
            cfg=self._cfg(onset_frames=2, min_silence_ms=60, pre_roll_ms=0),
        )
        speech = _tone(40)
        partial_sample = struct.pack("<h", 20000)
        start_events = pipeline3.feed(speech + partial_sample)
        self.assertEqual([e.type for e in start_events], ["speech_start"])
        self.assertEqual(sim3.audio_bytes(1), speech)
        finish_events3 = pipeline3.finish_input()
        self.assertEqual([e.type for e in finish_events3], ["speech_end"])
        utterance3 = finish_events3[0].utterance
        self.assertEqual(utterance3.reason, "input_end")
        self.assertEqual(utterance3.pcm, speech + partial_sample)
        self.assertEqual(utterance3.end_sample, 641)
        self.assertEqual(sim3.audio_bytes(1), utterance3.pcm)
        self.assertEqual(dict(sim3.end_audio_counts), {1: 1})
        final3 = pipeline3.poll_asr()[-1]
        self.assertEqual(
            (final3.state, final3.end_sample, final3.end_ms),
            ("completed", 641, 641 * 1000.0 / 16000),
        )

    def test_timeout_starts_at_end_audio_not_while_speaking_and_recovers(self):
        cfg = self._cfg(min_silence_ms=60, pre_roll_ms=20)
        sim = ScriptedAsrTransport(auto_emit=False)
        pipeline = self._pipeline(
            sim,
            cfg=cfg,
            asr_config=AsrConfig(final_timeout_ms=100),
        )
        pre = _silence(20)
        speech = _tone(160)  # eight 20 ms frames
        tail = _silence(60)
        events = pipeline.feed(pre + speech[:1280])
        self.assertEqual([e.type for e in events], ["speech_start"])
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        # Long sentence with deterministic clock advancing far past the timeout:
        # no timeout because end_audio has not been sent.
        self.assertEqual(pipeline.advance(500), [])
        self.assertEqual(sim.active_generations, (1,))
        self.assertEqual(sim.cancelled_calls, ())
        for offset in (1280, 1920, 2560, 3200, 3840, 4480):
            self.assertEqual(pipeline.feed(speech[offset : offset + 640]), [])
            self.assertEqual(pipeline.advance(400), [])
            self.assertEqual(sim.active_generations, (1,))
            self.assertEqual(sim.cancelled_calls, ())
        self.assertEqual(sim.audio_bytes(1), pre + speech)
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        self.assertEqual(pipeline.advance(1000), [])
        self.assertEqual(sim.active_generations, (1,))
        end_events = pipeline.feed(tail)
        self.assertEqual([e.type for e in end_events], ["speech_end"])
        utterance = end_events[0].utterance
        self.assertEqual(utterance.end_sample, 2880)  # 20 + 160 ms
        self.assertEqual(sim.audio_bytes(1), utterance.pcm)
        self.assertEqual(dict(sim.end_audio_counts), {1: 1})
        # Timeout now counts from end_audio: 99 ms still active, +1 ms fails.
        self.assertEqual(pipeline.advance(99), [])
        self.assertEqual(sim.active_generations, (1,))
        timed_out = pipeline.advance(1)
        self.assertEqual(len(timed_out), 1)
        failure = timed_out[0]
        self.assertEqual(
            (failure.state, failure.terminal, failure.is_final, failure.text),
            ("failed", True, False, None),
        )
        self.assertEqual((failure.error_code, failure.reason), ("asr_timeout", "asr_timeout"))
        self.assertEqual(
            (failure.start_sample, failure.end_sample, failure.end_sample and failure.end_ms),
            (0, 2880, 180.0),
        )
        self.assertEqual(sim.cancelled_calls, ((1, "asr_timeout"),))
        self.assertEqual(sim.active_generations, ())
        self.assertTrue(sim.emit_final(1, "late"))
        self.assertEqual(pipeline.poll_asr(), [])
        self.assertEqual(sum(1 for r in pipeline.results if r.terminal), 1)

        # Recovery: a new streaming utterance can still finish normally.
        events2 = pipeline.feed(_tone(40) + _silence(60))
        self.assertEqual([e.type for e in events2], ["speech_start", "speech_end"])
        self.assertEqual(sim.opened_generations, (1, 2))
        self.assertEqual(pipeline.advance(50), [])
        sim.emit_final(2, "recovered")
        completed = pipeline.poll_asr()[0]
        self.assertEqual((completed.recognition_generation, completed.state, completed.text), (2, "completed", "recovered"))
        self.assertIsNotNone(completed.end_sample)
        self.assertEqual(
            sorted((r.recognition_generation, r.state) for r in pipeline.results if r.terminal),
            [(1, "failed"), (2, "completed")],
        )

    def test_streaming_concurrent_overlap_and_bounded_queue_no_audio_loss(self):
        cfg = self._cfg(onset_frames=2, min_silence_ms=60, pre_roll_ms=0)
        speech1 = _tone(40)
        speech2 = _tone(60)
        silence = _silence(60)
        u1 = speech1 + silence
        u2 = speech2 + silence

        # Default concurrent slots: second utterance streams while first waits final.
        sim = ScriptedAsrTransport(auto_emit=False)
        pipeline = self._pipeline(
            sim,
            cfg=cfg,
            asr_config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=2,
                max_pending_utterances=1,
            ),
        )
        events1 = pipeline.feed(u1)
        self.assertEqual([e.type for e in events1], ["speech_start", "speech_end"])
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(sim.audio_bytes(1), speech1)
        self.assertEqual(dict(sim.end_audio_counts), {1: 1})
        events2 = pipeline.feed(speech2[:1280])
        self.assertEqual([e.type for e in events2], ["speech_start"])
        # gen2 opens and sends initial PCM even though gen1 has no final yet.
        self.assertEqual(sim.opened_generations, (1, 2))
        self.assertEqual(sim.audio_bytes(2), speech2[:1280])
        self.assertEqual(dict(sim.end_audio_counts)[2], 0)
        self.assertEqual(sim.active_generations, (1, 2))
        pipeline.feed(speech2[1280:])
        pipeline.feed(silence)
        self.assertEqual(sim.audio_bytes(2), speech2)
        self.assertEqual(dict(sim.end_audio_counts), {1: 1, 2: 1})
        # Finals may arrive out of utterance order; generations/ranges isolate.
        sim.emit_final(2, "two")
        sim.emit_final(1, "one")
        results = pipeline.poll_asr()
        self.assertEqual([(r.recognition_generation, r.text) for r in results], [(2, "two"), (1, "one")])
        self.assertEqual(
            sum(1 for r in pipeline.results if r.terminal), 2
        )

        # max_active=1 + queue: while gen1 awaits final, gen2 accumulates audio
        # in the queue (not sent yet), then replays it in order once a slot frees.
        sim_q = ScriptedAsrTransport(auto_emit=False)
        pipeline_q = self._pipeline(
            sim_q,
            cfg=cfg,
            asr_config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=1,
            ),
        )
        pipeline_q.feed(u1)
        self.assertEqual(sim_q.opened_generations, (1,))
        self.assertEqual(sim_q.audio_bytes(1), speech1)
        pipeline_q.feed(u2)  # starts and ends while queued behind gen1
        self.assertEqual(sim_q.opened_generations, (1,))
        self.assertEqual(sim_q.audio_bytes(2), b"")
        self.assertEqual(dict(sim_q.end_audio_counts), {1: 1})
        self.assertEqual(pipeline_q.asr.diagnostics().pending_utterances, 1)
        sim_q.emit_final(1, "one")
        # Immediate pump on final delivery starts gen2 with known endpoint.
        self.assertEqual(sim_q.opened_generations, (1, 2))
        self.assertEqual(
            sim_q.request(2).end_sample, len(u1) // 2 + len(speech2) // 2
        )
        self.assertEqual(sim_q.audio_bytes(2), speech2)
        self.assertEqual(dict(sim_q.end_audio_counts), {1: 1, 2: 1})
        sim_q.emit_final(2, "two")
        results_q = pipeline_q.poll_asr()
        self.assertEqual(
            sorted((r.recognition_generation, r.state, r.end_sample) for r in results_q),
            [(1, "completed", len(speech1) // 2), (2, "completed", len(u1) // 2 + len(speech2) // 2)],
        )
        self.assertEqual(pipeline_q.asr.diagnostics().pending_utterances, 0)

        # Queued utterance still speaking when the slot frees: open with unknown
        # endpoint, replay buffered PCM, then continue live streaming and end once.
        sim_s = ScriptedAsrTransport(auto_emit=False)
        pipeline_s = self._pipeline(
            sim_s,
            cfg=cfg,
            asr_config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=1,
            ),
        )
        pipeline_s.feed(u1)
        pipeline_s.feed(speech2[:1280])
        self.assertEqual(sim_s.opened_generations, (1,))
        self.assertEqual(sim_s.audio_bytes(2), b"")
        sim_s.emit_final(1, "one")
        self.assertEqual([r.state for r in pipeline_s.poll_asr()], ["completed"])
        self.assertEqual(sim_s.opened_generations, (1, 2))
        self.assertIsNone(sim_s.request(2).end_sample)
        self.assertEqual(sim_s.audio_bytes(2), speech2[:1280])
        self.assertEqual(dict(sim_s.end_audio_counts), {1: 1, 2: 0})
        self.assertEqual(sim_s.active_generations, (2,))
        pipeline_s.feed(speech2[1280:])
        self.assertEqual(sim_s.audio_bytes(2), speech2)
        self.assertEqual(dict(sim_s.end_audio_counts), {1: 1, 2: 0})
        pipeline_s.feed(silence)
        self.assertEqual(dict(sim_s.end_audio_counts), {1: 1, 2: 1})
        sim_s.emit_final(2, "two")
        completed_s = pipeline_s.poll_asr()
        self.assertEqual([r.state for r in completed_s], ["completed"])
        self.assertEqual(sim_s.audio_bytes(2), speech2)

    def test_streaming_overload_is_unique_terminal_and_recovers_without_resubmit(self):
        cfg = self._cfg(onset_frames=2, min_silence_ms=60, pre_roll_ms=0)
        sim = ScriptedAsrTransport(auto_emit=False)
        pipeline = self._pipeline(
            sim,
            cfg=cfg,
            asr_config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=1,
                max_pending_utterances=0,
            ),
        )
        u1 = _tone(40) + _silence(60)
        u2 = _tone(60) + _silence(60)
        u3 = _tone(40) + _silence(60)
        pipeline.feed(u1)
        self.assertEqual(sim.opened_generations, (1,))
        events2 = pipeline.feed(u2)
        self.assertEqual([e.type for e in events2], ["speech_start", "speech_end"])
        overload = pipeline.poll_asr()
        self.assertEqual(len(overload), 1)
        failed = overload[0]
        self.assertEqual(
            (failed.recognition_generation, failed.state, failed.terminal, failed.is_final),
            (2, "failed", True, False),
        )
        self.assertEqual((failed.error_code, failed.reason, failed.text), ("overload", "overload", None))
        self.assertEqual((failed.start_sample, failed.end_sample, failed.end_ms), (1600, None, None))
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(sim.audio_bytes(2), b"")
        self.assertEqual(dict(sim.end_audio_counts), {1: 1})
        # Ending the overloaded utterance never opens, sends, ends or resubmits it.
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(pipeline.poll_asr(), [])
        sim.emit_final(1, "one")
        self.assertEqual(pipeline.poll_asr()[0].state, "completed")
        pipeline.feed(u3)
        self.assertEqual(sim.opened_generations, (1, 3))
        self.assertEqual(sim.audio_bytes(3), _tone(40))
        self.assertEqual(dict(sim.end_audio_counts), {1: 1, 3: 1})
        sim.emit_final(3, "three")
        self.assertEqual(pipeline.poll_asr()[0].state, "completed")
        self.assertEqual(
            sorted((r.recognition_generation, r.state) for r in pipeline.results if r.terminal),
            [(1, "completed"), (2, "failed"), (3, "completed")],
        )

    def test_midstream_cancel_and_cancel_all_drop_audio_and_never_resubmit(self):
        cfg = self._cfg(onset_frames=2, min_silence_ms=60, pre_roll_ms=0)
        speech = _tone(100)
        tail = _silence(60)
        sim = ScriptedAsrTransport(auto_emit=False)
        pipeline = self._pipeline(
            sim,
            cfg=cfg,
            asr_config=AsrConfig(final_timeout_ms=None),
        )
        events = pipeline.feed(speech[:1280])
        self.assertEqual([e.type for e in events], ["speech_start"])
        self.assertEqual(sim.opened_generations, (1,))
        sent_before_cancel = sim.audio_bytes(1)
        self.assertEqual(sent_before_cancel, speech[:1280])
        self.assertTrue(pipeline.cancel(1, "user_cancel"))
        cancelled = pipeline.poll_asr()
        self.assertEqual(len(cancelled), 1)
        first = cancelled[0]
        self.assertEqual(
            (first.recognition_generation, first.state, first.terminal, first.is_final, first.text),
            (1, "cancelled", True, False, None),
        )
        self.assertEqual(first.reason, "user_cancel")
        self.assertIsNone(first.end_sample)
        self.assertIsNone(first.end_ms)
        self.assertEqual(sim.cancelled_calls, ((1, "user_cancel"),))
        # Remaining speech and endpoint of the old utterance are ignored/no-op.
        end_events = pipeline.feed(speech[1280:] + tail)
        self.assertEqual([e.type for e in end_events], ["speech_end"])
        self.assertEqual(sim.audio_bytes(1), sent_before_cancel)
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(pipeline.poll_asr(), [])
        self.assertFalse(any(r.recognition_generation != 1 for r in pipeline.results))
        # Next utterance works with a fresh generation and no old audio.
        events2 = pipeline.feed(_tone(40) + _silence(60))
        self.assertEqual([e.type for e in events2], ["speech_start", "speech_end"])
        self.assertEqual(sim.opened_generations, (1, 2))
        self.assertEqual(sim.audio_bytes(2), _tone(40))
        self.assertEqual(dict(sim.end_audio_counts), {1: 0, 2: 1})
        sim.emit_final(2, "recovered")
        recovered = pipeline.poll_asr()[0]
        self.assertEqual((recovered.recognition_generation, recovered.state), (2, "completed"))
        self.assertEqual(
            sorted((r.recognition_generation, r.state) for r in pipeline.results if r.terminal),
            [(1, "cancelled"), (2, "completed")],
        )

        # cancel_all mid-stream across an ended-waiting recognition and a live
        # streaming one: both terminate once, late audio is dropped, no resubmit.
        sim_all = ScriptedAsrTransport(auto_emit=False)
        p_all = self._pipeline(
            sim_all,
            cfg=cfg,
            asr_config=AsrConfig(
                final_timeout_ms=None,
                max_active_recognitions=2,
                max_pending_utterances=1,
            ),
        )
        p_all.feed(_tone(40) + _silence(60))  # gen1 ended, waiting final
        second_speech = _tone(80)
        events_b = p_all.feed(second_speech[:1280])  # gen2 streaming live
        self.assertEqual([e.type for e in events_b], ["speech_start"])
        self.assertEqual(sim_all.opened_generations, (1, 2))
        self.assertEqual(p_all.cancel_all("user_cancel_all"), 2)
        cancelled_all = sorted(p_all.poll_asr(), key=lambda r: r.recognition_generation)
        self.assertEqual(
            [
                (r.recognition_generation, r.state, r.terminal, r.end_sample, r.reason)
                for r in cancelled_all
            ],
            [
                (1, "cancelled", True, 640, "user_cancel_all"),
                (2, "cancelled", True, None, "user_cancel_all"),
            ],
        )
        self.assertEqual(
            sim_all.cancelled_calls,
            ((1, "user_cancel_all"), (2, "user_cancel_all")),
        )
        audio2_before = sim_all.audio_bytes(2)
        old_end_events = p_all.feed(second_speech[1280:] + _silence(60))
        self.assertEqual([e.type for e in old_end_events], ["speech_end"])
        self.assertEqual(sim_all.audio_bytes(2), audio2_before)
        self.assertEqual(dict(sim_all.end_audio_counts), {1: 1, 2: 0})
        self.assertEqual(p_all.poll_asr(), [])
        # New turn recovers cleanly.
        p_all.begin_turn("fresh-turn")
        third_events = p_all.feed(_tone(40) + _silence(60))
        self.assertEqual([e.type for e in third_events], ["speech_start", "speech_end"])
        self.assertEqual(sim_all.opened_generations, (1, 2, 3))
        self.assertEqual(sim_all.request(3).turn_id, "fresh-turn")
        self.assertEqual(sim_all.audio_bytes(3), _tone(40))
        self.assertEqual(dict(sim_all.end_audio_counts), {1: 1, 2: 0, 3: 1})
        sim_all.emit_final(3, "three")
        self.assertEqual(p_all.poll_asr()[0].state, "completed")

    def test_midstream_replace_with_supersedes_stream_without_cross_contamination(self):
        cfg = self._cfg(onset_frames=2, min_silence_ms=60, pre_roll_ms=0)
        sim = ScriptedAsrTransport(auto_emit=False)
        pipeline = self._pipeline(
            sim,
            cfg=cfg,
            asr_config=AsrConfig(final_timeout_ms=None),
            turn_id="old-turn",
        )
        old_audio = _tone(60)
        events = pipeline.feed(old_audio[:1280])  # speech_start + first audio
        self.assertEqual([e.type for e in events], ["speech_start"])
        self.assertEqual(sim.opened_generations, (1,))
        old_sent = sim.audio_bytes(1)
        self.assertEqual(old_sent, old_audio[:1280])

        replacement = _utt(99, duration_ms=40, start_ms=500, value=500)
        new_generation = pipeline.replace_with(
            replacement, turn_id="new-turn", reason="replaced"
        )
        self.assertEqual(new_generation, 2)
        replaced = pipeline.poll_asr()
        self.assertEqual(len(replaced), 1)
        self.assertEqual(
            (
                replaced[0].recognition_generation,
                replaced[0].turn_id,
                replaced[0].state,
                replaced[0].reason,
                replaced[0].terminal,
                replaced[0].text,
                replaced[0].end_sample,
            ),
            (1, "old-turn", "superseded", "replaced", True, None, None),
        )
        self.assertEqual(sim.cancelled_calls, ((1, "replaced"),))
        self.assertEqual(sim.opened_generations, (1, 2))
        self.assertEqual(sim.request(2).turn_id, "new-turn")
        self.assertEqual(sim.request(2).end_sample, replacement.end_sample)
        self.assertEqual(sim.audio_bytes(2), replacement.pcm)
        self.assertEqual(dict(sim.end_audio_counts), {1: 0, 2: 1})
        self.assertEqual(sim.active_generations, (2,))
        self.assertFalse(any(r.recognition_generation == 1 for r in pipeline.results if r.state == "completed"))

        # Remaining old VAD sentence audio/end must not touch either recognition.
        old_tail_events = pipeline.feed(old_audio[1280:] + _silence(60))
        self.assertEqual([e.type for e in old_tail_events], ["speech_end"])
        self.assertEqual(sim.audio_bytes(1), old_sent)
        self.assertEqual(sim.audio_bytes(2), replacement.pcm)
        self.assertEqual(dict(sim.end_audio_counts), {1: 0, 2: 1})
        self.assertEqual(sim.opened_generations, (1, 2))
        self.assertEqual(pipeline.poll_asr(), [])
        sim.emit_final(2, "replacement-final")
        final = pipeline.poll_asr()[0]
        self.assertEqual(
            (final.recognition_generation, final.turn_id, final.state, final.text, final.end_sample),
            (2, "new-turn", "completed", "replacement-final", replacement.end_sample),
        )
        self.assertEqual(
            sorted((r.recognition_generation, r.state) for r in pipeline.results if r.terminal),
            [(1, "superseded"), (2, "completed")],
        )
        # Next streaming utterance still recovers normally afterwards.
        pipeline.begin_turn("next-turn")
        next_events = pipeline.feed(_tone(40) + _silence(60))
        self.assertEqual([e.type for e in next_events], ["speech_start", "speech_end"])
        self.assertEqual(sim.opened_generations, (1, 2, 3))
        self.assertEqual(sim.request(3).turn_id, "next-turn")
        self.assertEqual(sim.audio_bytes(3), _tone(40))
        self.assertEqual(dict(sim.end_audio_counts), {1: 0, 2: 1, 3: 1})
        sim.emit_final(3, "next-final")
        self.assertEqual(pipeline.poll_asr()[0].text, "next-final")

    def test_midstream_service_error_transport_failure_and_close_cleanup(self):
        cfg = self._cfg(onset_frames=2, min_silence_ms=60, pre_roll_ms=0)
        speech = _tone(80)
        tail = _silence(60)

        # Service error mid-sentence.
        sim = ScriptedAsrTransport(auto_emit=False)
        pipeline = self._pipeline(sim, cfg=cfg, asr_config=AsrConfig(final_timeout_ms=None))
        pipeline.feed(speech[:1280])
        self.assertEqual(sim.opened_generations, (1,))
        self.assertTrue(sim.emit_error(1, "mid_service_error"))
        failed = pipeline.poll_asr()[0]
        self.assertEqual(
            (failed.state, failed.terminal, failed.is_final, failed.text),
            ("failed", True, False, None),
        )
        self.assertEqual((failed.error_code, failed.reason), ("mid_service_error", "mid_service_error"))
        self.assertIsNone(failed.end_sample)
        self.assertEqual(sim.cancelled_calls, ((1, "mid_service_error"),))
        audio_before = sim.audio_bytes(1)
        end_events = pipeline.feed(speech[1280:] + tail)
        self.assertEqual([e.type for e in end_events], ["speech_end"])
        self.assertEqual(sim.audio_bytes(1), audio_before)
        self.assertEqual(dict(sim.end_audio_counts), {1: 0})
        self.assertEqual(sim.opened_generations, (1,))
        self.assertEqual(pipeline.poll_asr(), [])
        # Next utterance works normally.
        pipeline.feed(_tone(40) + _silence(60))
        self.assertEqual(sim.opened_generations, (1, 2))
        sim.emit_final(2, "recovered")
        recovered = pipeline.poll_asr()[0]
        self.assertEqual((recovered.recognition_generation, recovered.state), (2, "completed"))
        self.assertEqual(sim.audio_bytes(2), _tone(40))
        self.assertEqual(
            sorted((r.recognition_generation, r.state) for r in pipeline.results if r.terminal),
            [(1, "failed"), (2, "completed")],
        )

        # Transport send_audio failure mid-stream.
        class FailSecondStreamingSend(ScriptedAsrTransport):
            def __init__(self):
                super().__init__()
                self.counts = {}

            def send_audio(self, recognition_generation, pcm):
                count = self.counts.get(recognition_generation, 0) + 1
                self.counts[recognition_generation] = count
                if recognition_generation == 1 and count == 2:
                    raise RuntimeError("synthetic mid-stream send failure")
                return super().send_audio(recognition_generation, pcm)

        fail_sim = FailSecondStreamingSend()
        fail_pipeline = self._pipeline(
            fail_sim,
            cfg=cfg,
            asr_config=AsrConfig(final_timeout_ms=None),
        )
        fail_pipeline.feed(speech[:1280])
        self.assertEqual(fail_sim.audio_bytes(1), speech[:1280])
        self.assertEqual(fail_pipeline.feed(speech[1280:1920]), [])
        failed_send = fail_pipeline.poll_asr()[0]
        self.assertEqual(
            (failed_send.recognition_generation, failed_send.state, failed_send.error_code),
            (1, "failed", "transport_error"),
        )
        self.assertIsNone(failed_send.text)
        self.assertIsNone(failed_send.end_sample)
        self.assertEqual(fail_sim.cancelled_calls, ((1, "transport_error"),))
        self.assertEqual(fail_sim.audio_bytes(1), speech[:1280])
        # End later does not resubmit or call end_audio for the failed stream.
        fail_pipeline.feed(speech[1920:] + tail)
        self.assertEqual(dict(fail_sim.end_audio_counts), {1: 0})
        self.assertEqual(fail_pipeline.poll_asr(), [])
        fail_pipeline.feed(_tone(40) + _silence(60))
        self.assertEqual(fail_sim.opened_generations, (1, 2))
        fail_sim.emit_final(2, "ok")
        self.assertEqual(fail_pipeline.poll_asr()[0].state, "completed")

        # Close mid-sentence cancels active streaming, closes input/transport,
        # and never resubmits or accepts later audio.
        close_sim = ScriptedAsrTransport(auto_emit=False)
        close_pipeline = self._pipeline(
            close_sim,
            cfg=cfg,
            asr_config=AsrConfig(final_timeout_ms=None),
        )
        close_pipeline.feed(speech[:1280])
        close_pipeline.close()
        self.assertTrue(close_pipeline.closed)
        self.assertTrue(close_sim.closed)
        closed_results = close_pipeline.poll_asr()
        self.assertEqual(len(closed_results), 1)
        closed = closed_results[0]
        self.assertEqual(
            (closed.state, closed.terminal, closed.is_final, closed.text, closed.reason),
            ("cancelled", True, False, None, "session_closed"),
        )
        self.assertIsNone(closed.end_sample)
        self.assertEqual(close_sim.cancelled_calls, ((1, "session_closed"),))
        self.assertEqual(close_sim.opened_generations, (1,))
        with self.assertRaises(AudioInputClosedError):
            close_pipeline.feed(b"\x00\x00")
        with self.assertRaises(AudioInputClosedError):
            close_pipeline.finish_input()
        close_pipeline.close()

    def test_streaming_max_duration_split_opens_next_and_ends_each_once(self):
        cfg = self._cfg(
            onset_frames=2,
            min_silence_ms=200,
            pre_roll_ms=0,
            max_utterance_ms=100,  # five 20 ms frames
        )
        sim = ScriptedAsrTransport(
            [
                AsrScript(partials=("one",), final="FINAL-1", partial_at_bytes=(640,)),
                AsrScript(final="FINAL-2"),
                AsrScript(final="FINAL-3"),
            ],
            auto_emit=True,
        )
        pipeline = self._pipeline(sim, cfg=cfg)
        speech = _tone(300)  # fifteen frames -> three utterances
        events = pipeline.feed(speech)
        self.assertEqual(
            [e.type for e in events],
            ["speech_start", "speech_end", "speech_start", "speech_end", "speech_start"],
        )
        first_ends = [e for e in events if e.type == "speech_end"]
        self.assertEqual([e.utterance.reason for e in first_ends], ["max_duration", "max_duration"])
        self.assertEqual([(e.utterance.start_sample, e.utterance.end_sample) for e in first_ends], [(0, 1600), (1600, 3200)])
        # The first silence frame after the third 100 ms active span triggers
        # the max-duration split before the active utterance would end by silence.
        end_events = pipeline.feed(_silence(20))
        self.assertEqual([e.type for e in end_events], ["speech_end"])
        self.assertEqual(end_events[0].utterance.reason, "max_duration")
        utterances = [e.utterance for e in first_ends] + [end_events[0].utterance]
        self.assertEqual(
            [(u.start_sample, u.end_sample) for u in utterances],
            [(0, 1600), (1600, 3200), (3200, 4800)],
        )
        results = pipeline.poll_asr()
        self.assertEqual(
            [(r.recognition_generation, r.state, r.text, r.end_sample) for r in results if r.terminal],
            [
                (1, "completed", "FINAL-1", 1600),
                (2, "completed", "FINAL-2", 3200),
                (3, "completed", "FINAL-3", 4800),
            ],
        )
        self.assertEqual(sim.opened_generations, (1, 2, 3))
        self.assertEqual(dict(sim.end_audio_counts), {1: 1, 2: 1, 3: 1})
        self.assertEqual([len(sim.audio_bytes(g)) for g in (1, 2, 3)], [3200, 3200, 3200])
        for index, utterance in enumerate(utterances):
            self.assertEqual(sim.audio_bytes(index + 1), utterance.pcm)
        self.assertEqual(b"".join(u.pcm for u in utterances), speech)
        self.assertEqual(pipeline.finish_input(), [])
        self.assertEqual(sum(1 for r in pipeline.results if r.terminal), 3)

    def test_begin_turn_resets_candidates_preroll_and_binds_active_old_turn(self):
        # Candidate/pre-roll from old turn must not leak into the new turn.
        cfg = self._cfg(onset_frames=2, min_silence_ms=80, pre_roll_ms=60)
        sim = ScriptedAsrTransport([AsrScript(final="NEW_FINAL")], auto_emit=True)
        pipeline = self._pipeline(sim, cfg=cfg, turn_id="turn-A")
        old_frames = _silence(60) + _tone(20)  # pre-roll + one unconfirmed speech frame
        self.assertEqual(pipeline.feed(old_frames), [])
        self.assertEqual(sim.opened_generations, ())
        switch_events = pipeline.begin_turn("turn-B")
        self.assertEqual([e.type for e in switch_events], ["noise_rejected"])
        self.assertEqual(switch_events[0].reason, "turn_change")
        self.assertEqual(sim.opened_generations, ())
        new_speech = _tone(40)
        new_events = pipeline.feed(new_speech + _silence(80))
        self.assertEqual([e.type for e in new_events], ["speech_start", "speech_end"])
        start_event, end_event = new_events
        self.assertEqual(start_event.pre_roll_ms, 0.0)
        self.assertEqual(start_event.start_sample, len(old_frames) // 2)
        utterance = end_event.utterance
        self.assertEqual(utterance.pcm, new_speech)
        self.assertEqual(utterance.start_sample, len(old_frames) // 2)
        self.assertEqual(sim.request(1).turn_id, "turn-B")
        self.assertEqual(sim.audio_bytes(1), new_speech)
        self.assertEqual(dict(sim.end_audio_counts), {1: 1})
        result = pipeline.poll_asr()[-1]
        self.assertEqual(
            (result.state, result.text, result.end_sample),
            ("completed", "NEW_FINAL", len(old_frames) // 2 + len(new_speech) // 2),
        )
        self.assertNotIn(old_frames[:640], sim.audio_bytes(1))

        # Active old utterance at begin_turn: finalized as old turn, ended once,
        # never resubmitted under the new turn; new turn starts fresh with no
        # old pre-roll/tail leakage.
        cfg2 = self._cfg(onset_frames=2, min_silence_ms=60, pre_roll_ms=20)
        sim2 = ScriptedAsrTransport(
            [
                AsrScript(
                    partials=("old-partial",),
                    final="OLD_FINAL",
                    partial_at_bytes=(640,),
                ),
                AsrScript(final="NEW_FINAL"),
            ],
            auto_emit=True,
        )
        pipeline2 = self._pipeline(sim2, cfg=cfg2, turn_id="turn-A")
        pre = _silence(20)
        old_speech = _tone(60)
        old_events = pipeline2.feed(pre + old_speech[:1280])
        self.assertEqual([e.type for e in old_events], ["speech_start"])
        old_partial = pipeline2.poll_asr()[0]
        self.assertEqual(
            (old_partial.state, old_partial.turn_id, old_partial.end_sample),
            ("partial", "turn-A", None),
        )
        pipeline2.feed(old_speech[1280:])
        old_audio = sim2.audio_bytes(1)
        self.assertEqual(old_audio, pre + old_speech)
        switch_events2 = pipeline2.begin_turn("turn-B")
        self.assertEqual([e.type for e in switch_events2], ["speech_end"])
        old_utterance = switch_events2[0].utterance
        self.assertEqual(old_utterance.reason, "turn_change")
        self.assertEqual(old_utterance.pcm, old_audio)
        # Old result keeps turn-A and is completed exactly once; no new open.
        old_results = pipeline2.poll_asr()
        self.assertEqual(len(old_results), 1)
        self.assertEqual(
            (
                old_results[0].recognition_generation,
                old_results[0].turn_id,
                old_results[0].state,
                old_results[0].text,
                old_results[0].end_sample,
            ),
            (1, "turn-A", "completed", "OLD_FINAL", 1280),
        )
        self.assertEqual(sim2.opened_generations, (1,))
        self.assertEqual(dict(sim2.end_audio_counts), {1: 1})
        self.assertEqual(pipeline2.poll_asr(), [])

        new_turn_events = pipeline2.feed(_tone(40) + _silence(100))
        self.assertEqual([e.type for e in new_turn_events], ["speech_start", "speech_end"])
        new_start, new_end = new_turn_events
        # Offset after old pre(20ms)+speech(60ms) = 80ms; no old pre-roll added.
        self.assertEqual(new_start.start_sample, 1280)
        self.assertEqual(new_start.pre_roll_ms, 0.0)
        new_utterance = new_end.utterance
        self.assertEqual(new_utterance.start_sample, 1280)
        self.assertEqual(new_utterance.pcm, _tone(40))
        self.assertEqual(sim2.opened_generations, (1, 2))
        self.assertEqual(sim2.request(2).turn_id, "turn-B")
        self.assertEqual(sim2.audio_bytes(2), _tone(40))
        self.assertEqual(dict(sim2.end_audio_counts), {1: 1, 2: 1})
        new_result = pipeline2.poll_asr()[-1]
        self.assertEqual(
            (new_result.recognition_generation, new_result.turn_id, new_result.state, new_result.text),
            (2, "turn-B", "completed", "NEW_FINAL"),
        )
        self.assertEqual(
            sorted((r.recognition_generation, r.turn_id, r.state) for r in pipeline2.results if r.terminal),
            [(1, "turn-A", "completed"), (2, "turn-B", "completed")],
        )

    def test_early_final_and_invalid_event_generations_do_not_commit_or_crash(self):
        capture = _CapturingTransport()
        session = AsrSession(capture, FMT16, config=AsrConfig(final_timeout_ms=None))
        generation = session.open_utterance(
            turn_id="turn-T", utterance_id=1, start_sample=0
        )
        self.assertEqual(generation, 1)
        emitter = capture.emitters[1]
        # A final before end_audio is rejected as protocol_error, never completed.
        emitter(AsrTransportEvent(type="final", recognition_generation=1, text="EARLY"))
        early = session.poll_results()
        self.assertEqual(len(early), 1)
        self.assertEqual(
            (early[0].state, early[0].terminal, early[0].is_final, early[0].text),
            ("failed", True, False, None),
        )
        self.assertEqual((early[0].error_code, early[0].reason), ("protocol_error", "protocol_error"))
        self.assertIsNone(early[0].end_sample)
        self.assertIn((1, "protocol_error"), capture.cancelled)
        self.assertEqual(session.diagnostics().active_generations, ())

        # Valid int generation, but invalid bool/float/unhashable event ids must
        # not match generation 1 or raise (including from a custom transport).
        capture2 = _CapturingTransport()
        session2 = AsrSession(capture2, FMT16, config=AsrConfig(final_timeout_ms=None))
        g2 = session2.submit_utterance(_utt(1, duration_ms=40), turn_id="turn-T")
        self.assertEqual(g2, 1)
        emit2 = capture2.emitters[1]
        bad_generations = (True, False, 1.0, [1], {"g": 1}, "1", None)
        for bad in bad_generations:
            dropped_before = session2.diagnostics().dropped_events
            emit2(
                AsrTransportEvent(
                    type="partial",
                    recognition_generation=bad,
                    text="MUST_NOT_APPEAR",
                )
            )
            emit2(
                AsrTransportEvent(
                    type="final",
                    recognition_generation=bad,
                    text="MUST_NOT_FINISH",
                )
            )
            self.assertEqual(session2.poll_results(), [])
            self.assertEqual(
                session2.diagnostics().dropped_events, dropped_before + 2
            )
            self.assertEqual(session2.diagnostics().active_generations, (1,))
            self.assertEqual(session2.results, [])
            self.assertFalse(session2.cancel(bad))
            self.assertFalse(session2.send_audio_chunk(bad, b"\x00\x00"))
            self.assertFalse(session2.end_utterance_audio(bad, end_sample=100))
        # Simulator dispatch also safely ignores invalid generations.
        simulator = ScriptedAsrTransport(auto_emit=False)
        emitted = []
        simulator.open(_request(1), emitted.append)
        for bad in bad_generations:
            self.assertFalse(
                simulator.emit_event(
                    AsrTransportEvent(
                        type="partial",
                        recognition_generation=bad,
                        text="bad",
                    )
                )
            )
            self.assertFalse(simulator.emit_final(bad, "bad"))
        self.assertEqual(emitted, [])
        self.assertEqual(simulator.active_generations, (1,))
        # The real generation still accepts valid events afterward.
        emit2(AsrTransportEvent(type="partial", recognition_generation=1, text="good", sequence=1))
        partial = session2.poll_results()[0]
        self.assertEqual((partial.state, partial.is_final, partial.text), ("partial", False, "good"))
        emit2(AsrTransportEvent(type="final", recognition_generation=1, text="done", sequence=2))
        final = session2.poll_results()[0]
        self.assertEqual(
            (final.state, final.terminal, final.is_final, final.text),
            ("completed", True, True, "done"),
        )
        self.assertEqual(len([r for r in session2.results if r.terminal]), 1)


if __name__ == "__main__":
    unittest.main()
