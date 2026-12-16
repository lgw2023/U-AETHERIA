import math
import unittest

from audio_input import (
    AudioFormatError,
    AudioInputClosedError,
    AudioInputError,
    AudioFrame,
    EnergyVad,
    FramerFinishReport,
    Pcm16Framer,
    SpeechAudioChunk,
    StreamingVoiceInput,
    SUPPORTED_INPUT_SAMPLE_RATES,
    VadConfig,
    VadEvent,
    VadUtterance,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import PcmFormat

FMT16 = PcmFormat(sample_rate=16000)


def _silence(ms, rate=16000):
    return silence_pcm(ms, sample_rate=rate)


def _tone(ms, amp=0.35, rate=16000):
    return tone_pcm(ms, amplitude=amp, sample_rate=rate)


def _chunks(data, pattern):
    out = []
    pos = 0
    index = 0
    while pos < len(data):
        size = pattern[index % len(pattern)]
        out.append(data[pos : pos + size])
        pos += size
        index += 1
    return out


class FramerTests(unittest.TestCase):
    def test_supported_formats_and_explicit_format_rejection(self):
        for rate in sorted(SUPPORTED_INPUT_SAMPLE_RATES):
            self.assertIn(rate, {8000, 16000, 24000, 48000})
            fmt = PcmFormat(sample_rate=rate)
            framer = Pcm16Framer(fmt, frame_ms=20)
            self.assertEqual(framer.frame_samples, rate // 50)
            frames = framer.feed(_tone(40, rate=rate))
            self.assertEqual(len(frames), 2)
            self.assertEqual(frames[0].sample_rate, rate)
            self.assertEqual(framer.finish().total_samples, rate * 40 // 1000)
        with self.assertRaises(AudioFormatError):
            Pcm16Framer(PcmFormat(sample_rate=44100), frame_ms=20)
        with self.assertRaises(AudioFormatError):
            StreamingVoiceInput(PcmFormat(sample_rate=11025))
        with self.assertRaises(ValueError):
            PcmFormat(sample_rate=16000, channels=2)
        with self.assertRaises(ValueError):
            PcmFormat(sample_rate=16000, sample_width=1)
        for bad_frame_ms in (0, -20, True, 1.5, "20"):
            with self.assertRaises(AudioFormatError):
                Pcm16Framer(FMT16, frame_ms=bad_frame_ms)
        with self.assertRaises(AudioFormatError):
            Pcm16Framer(object(), frame_ms=20)

    def test_frame_timing_samples_and_sample_rate_accuracy(self):
        pcm = _tone(100)  # 1600 samples -> five 20ms frames at 16 kHz
        framer = Pcm16Framer(FMT16, frame_ms=20)
        frames = framer.feed(pcm)
        self.assertEqual(len(frames), 5)
        for index, frame in enumerate(frames):
            self.assertEqual(frame.index, index)
            self.assertEqual(frame.start_sample, index * 320)
            self.assertEqual(frame.end_sample, (index + 1) * 320)
            self.assertEqual(frame.start_ms, index * 20.0)
            self.assertEqual(frame.end_ms, (index + 1) * 20.0)
            self.assertEqual(frame.sample_count, 320)
            self.assertFalse(frame.partial)
            self.assertEqual(frame.pcm, pcm[index * 640 : (index + 1) * 640])
            self.assertGreater(frame.rms, 0.0)
        report = framer.finish()
        self.assertFalse(report.partial_frame_emitted)
        self.assertEqual(report.dropped_incomplete_bytes, 0)
        self.assertEqual(report.total_samples, 1600)
        self.assertEqual(report.total_frames, 5)

    def test_chunk_splitting_odd_bytes_and_frames_are_invariant(self):
        pcm = _tone(140) + _silence(20)  # 2560 samples = 8 frames at 16 kHz
        reference_framer = Pcm16Framer(FMT16, frame_ms=20)
        reference_frames = reference_framer.feed(pcm)
        reference_report = reference_framer.finish()
        self.assertEqual(len(reference_frames), 8)
        patterns = ([1], [3, 5, 97], [7, 1, 13, 641], [2, 320, 1, 17])
        for pattern in patterns:
            with self.subTest(pattern=pattern[:3]):
                framer = Pcm16Framer(FMT16, frame_ms=20)
                frames = []
                for chunk in _chunks(pcm, pattern):
                    frames.extend(framer.feed(chunk))
                report = framer.finish()
                self.assertEqual(frames, reference_frames)
                self.assertEqual(report.frames, reference_report.frames)
                self.assertEqual(report.total_samples, reference_report.total_samples)
                self.assertEqual(report.total_frames, reference_report.total_frames)
                self.assertEqual(report.dropped_incomplete_bytes, 0)
        # Odd byte tail stitched across chunks still yields the same full frame.
        framer = Pcm16Framer(FMT16, frame_ms=20)
        sample_pcm = pcm[:640]
        frames = []
        frames.extend(framer.feed(sample_pcm[:1]))
        for byte in sample_pcm[1:]:
            frames.extend(framer.feed(bytes([byte])))
        self.assertEqual(frames, reference_frames[:1])
        self.assertEqual(framer.finish().dropped_incomplete_bytes, 0)

    def test_finish_residual_partial_frame_and_incomplete_sample_rules(self):
        # 320 samples full frame (640 bytes) + 2 complete samples + 1 leftover byte.
        data = _tone(20) + b"\x01\x02\x03\x04\x05"
        framer = Pcm16Framer(FMT16, frame_ms=20)
        frames = framer.feed(data)
        self.assertEqual(len(frames), 1)
        report = framer.finish()
        self.assertEqual(len(report.frames), 1)
        partial = report.frames[0]
        self.assertTrue(partial.partial)
        self.assertTrue(report.partial_frame_emitted)
        self.assertEqual(partial.start_sample, 320)
        self.assertEqual(partial.end_sample, 322)
        self.assertEqual(partial.sample_count, 2)
        self.assertEqual(partial.start_ms, 20.0)
        self.assertEqual(partial.end_ms, 20.125)
        self.assertEqual(partial.pcm, b"\x01\x02\x03\x04")  # no zero padding
        self.assertEqual(report.dropped_incomplete_bytes, 1)
        self.assertEqual(report.total_samples, 322)
        self.assertEqual(report.total_frames, 2)
        self.assertTrue(framer.closed)
        with self.assertRaises(AudioInputClosedError):
            framer.feed(b"\x00\x00")
        repeated = framer.finish()
        self.assertEqual(repeated.frames, ())
        self.assertEqual(repeated.dropped_incomplete_bytes, 0)
        self.assertEqual(repeated.total_samples, 322)
        self.assertEqual(repeated.total_frames, 2)

        # Only one incomplete sample byte: dropped with no frame.
        only_byte = Pcm16Framer(FMT16, frame_ms=20)
        self.assertEqual(only_byte.feed(b"\x7f"), [])
        report = only_byte.finish()
        self.assertEqual(report.frames, ())
        self.assertFalse(report.partial_frame_emitted)
        self.assertEqual(report.dropped_incomplete_bytes, 1)
        self.assertEqual(report.total_samples, 0)
        self.assertEqual(report.total_frames, 0)

        # Three bytes: one complete sample emitted as a short partial frame, one dropped.
        three = Pcm16Framer(FMT16, frame_ms=20)
        self.assertEqual(three.feed(b"\x01\x00\xff"), [])
        report = three.finish()
        self.assertEqual(len(report.frames), 1)
        self.assertEqual(report.frames[0].pcm, b"\x01\x00")
        self.assertTrue(report.frames[0].partial)
        self.assertEqual(report.dropped_incomplete_bytes, 1)
        self.assertEqual(report.total_samples, 1)

        # Empty stream and exact frame multiple.
        empty = Pcm16Framer(FMT16, frame_ms=20)
        empty_report = empty.finish()
        self.assertEqual(empty_report.frames, ())
        self.assertEqual(empty_report.dropped_incomplete_bytes, 0)
        exact = Pcm16Framer(FMT16, frame_ms=20)
        self.assertEqual(len(exact.feed(_tone(40))), 2)
        report = exact.finish()
        self.assertFalse(report.partial_frame_emitted)
        self.assertEqual(report.dropped_incomplete_bytes, 0)
        self.assertEqual(report.total_samples, 640)

    def test_framer_rejects_non_bytes_and_ignores_empty_chunks(self):
        framer = Pcm16Framer(FMT16, frame_ms=20)
        self.assertEqual(framer.feed(b""), [])
        self.assertEqual(framer.feed(bytearray()), [])
        for bad in ("text", 123, None, [1, 2]):
            with self.assertRaises(TypeError):
                framer.feed(bad)
        self.assertEqual(framer.feed(memoryview(_tone(20)))[0].sample_count, 320)
        framer.finish()


class EnergyVadTests(unittest.TestCase):
    def _stream_and_events(self, pcm, config, chunks=None, input_generation=1):
        if chunks is None:
            chunks = (len(pcm),)
        voice = StreamingVoiceInput(
            FMT16,
            frame_ms=20,
            vad_config=config,
            input_generation=input_generation,
        )
        events = []
        for chunk in _chunks(pcm, list(chunks)):
            events.extend(voice.feed(chunk))
        events.extend(voice.finish())
        return voice, events

    @staticmethod
    def _speech_ends(events):
        return [e for e in events if e.type == "speech_end"]

    def test_noise_rejected_and_onset_confirmation_with_preroll(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=60,
            pre_roll_ms=60,
            max_utterance_ms=2000,
        )
        stream = (
            _silence(40)
            + _tone(20, amp=0.8)  # single loud frame -> transient noise
            + _silence(100)
            + _tone(40)
            + _silence(60)
        )
        voice, events = self._stream_and_events(stream, cfg)
        types = [e.type for e in events]
        self.assertEqual(types, ["noise_rejected", "speech_start", "speech_end"])
        noise, start, end = events
        self.assertIsNone(noise.utterance_id)
        self.assertEqual(noise.reason, "onset_not_confirmed")
        self.assertEqual((noise.start_sample, noise.end_sample), (640, 960))  # 40..60 ms
        self.assertIsNone(noise.utterance)
        self.assertEqual(voice.total_samples, 4160)
        self.assertEqual(start.utterance_id, 1)
        self.assertEqual(start.input_generation, 1)
        self.assertEqual(start.sample_rate, 16000)
        self.assertEqual(start.start_ms, start.start_sample * 1000.0 / 16000)
        self.assertEqual(start.end_ms, start.end_sample * 1000.0 / 16000)
        self.assertIsNone(start.reason)
        self.assertIsNone(start.utterance)
        self.assertEqual(end.utterance_id, 1)
        self.assertEqual(end.reason, "silence")
        utterance = end.utterance
        self.assertIsInstance(utterance, VadUtterance)
        self.assertEqual(utterance.utterance_id, 1)
        self.assertEqual(utterance.format, FMT16)
        self.assertEqual(utterance.reason, "silence")
        self.assertEqual(utterance.pre_roll_ms, 60.0)
        self.assertEqual(end.pre_roll_ms, 60.0)
        # Speech frames were 160..200 ms; onset confirmed on the second frame,
        # and the utterance start includes the 60 ms pre-roll (100..200 ms).
        self.assertEqual(start.end_sample, 16000 * 200 // 1000)
        self.assertEqual(utterance.start_sample, 16000 * 100 // 1000)
        self.assertEqual(utterance.start_sample, start.start_sample)
        self.assertEqual(utterance.end_sample, 16000 * 200 // 1000)
        self.assertEqual(utterance.sample_count, utterance.end_sample - utterance.start_sample)
        self.assertEqual(utterance.pcm, stream[utterance.start_sample * 2 : utterance.end_sample * 2])
        self.assertEqual(utterance.pcm, utterance.pcm[: (utterance.end_sample - utterance.start_sample) * 2])
        self.assertNotIn(_tone(20, amp=0.8), utterance.pcm)
        self.assertTrue(stream[utterance.start_sample * 2 :].startswith(utterance.pcm))
        self.assertEqual(stream[noise.start_sample * 2 : noise.end_sample * 2], _tone(20, amp=0.8))

    def test_onset_frames_one_confirms_single_speech_frame_and_transient_noise_rule(self):
        cfg = VadConfig(
            onset_frames=1,
            min_silence_ms=40,
            pre_roll_ms=0,
            max_utterance_ms=1000,
        )
        stream = _silence(20) + _tone(20) + _silence(40)
        _, events = self._stream_and_events(stream, cfg)
        self.assertEqual([e.type for e in events], ["speech_start", "speech_end"])
        utterance = events[1].utterance
        self.assertEqual(utterance.pre_roll_ms, 0.0)
        self.assertEqual((utterance.start_sample, utterance.end_sample), (320, 640))
        self.assertEqual(utterance.pcm, _tone(20))

        cfg_noise = VadConfig(
            onset_frames=3,
            min_silence_ms=40,
            pre_roll_ms=0,
            max_utterance_ms=1000,
        )
        stream2 = _tone(40) + _silence(40)
        _, events2 = self._stream_and_events(stream2, cfg_noise)
        self.assertEqual([e.type for e in events2], ["noise_rejected"])
        self.assertEqual(events2[0].reason, "onset_not_confirmed")
        self.assertEqual((events2[0].start_sample, events2[0].end_sample), (0, 640))

    def test_short_pause_does_not_split_and_tail_silence_ends(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=100,  # 5 frames at 20 ms
            pre_roll_ms=40,
            max_utterance_ms=2000,
        )
        stream = (
            _silence(40)
            + _tone(40)  # speech 1
            + _silence(40)  # short pause < min_silence
            + _tone(40)  # speech 2, same utterance
            + _silence(120)  # trailing silence triggers endpointing
        )
        voice, events = self._stream_and_events(stream, cfg)
        self.assertEqual([e.type for e in events], ["speech_start", "speech_end"])
        utterance = events[1].utterance
        self.assertEqual(utterance.reason, "silence")
        # Start includes 40ms pre-roll; end is the end of the last speech frame,
        # excluding trailing silence.
        last_speech_end = (40 + 40 + 40 + 40) * 16
        self.assertEqual(utterance.end_sample, last_speech_end)
        self.assertEqual(utterance.start_sample, 0)
        self.assertEqual(
            utterance.pcm,
            stream[utterance.start_sample * 2 : utterance.end_sample * 2],
        )
        # Internal pause audio is retained inside the single utterance.
        self.assertEqual(utterance.sample_count, last_speech_end - utterance.start_sample)
        self.assertIn(_silence(40), utterance.pcm)
        self.assertEqual(voice.total_samples, len(stream) // 2)

        # Pause equal to min_silence does split into two utterances.
        cfg_split = VadConfig(
            onset_frames=2,
            min_silence_ms=40,
            pre_roll_ms=0,
            max_utterance_ms=2000,
        )
        stream_split = _tone(40) + _silence(40) + _tone(40) + _silence(60)
        _, events_split = self._stream_and_events(stream_split, cfg_split)
        self.assertEqual(
            [e.type for e in events_split],
            ["speech_start", "speech_end", "speech_start", "speech_end"],
        )
        self.assertEqual(len(self._speech_ends(events_split)), 2)

    def test_preroll_clamped_at_stream_start_and_zero_preroll(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=40,
            pre_roll_ms=80,
            max_utterance_ms=1000,
        )
        stream = _tone(40) + _silence(40)
        _, events = self._stream_and_events(stream, cfg)
        utterance = self._speech_ends(events)[0].utterance
        self.assertEqual(utterance.start_sample, 0)
        self.assertEqual(utterance.pre_roll_ms, 0.0)
        self.assertEqual(utterance.pcm, _tone(40))

        cfg_zero = VadConfig(
            onset_frames=2,
            min_silence_ms=40,
            pre_roll_ms=0,
            max_utterance_ms=1000,
        )
        stream2 = _silence(100) + _tone(40) + _silence(40)
        _, events2 = self._stream_and_events(stream2, cfg_zero)
        utterance2 = self._speech_ends(events2)[0].utterance
        self.assertEqual(utterance2.start_sample, 100 * 16)
        self.assertEqual(utterance2.pre_roll_ms, 0.0)

    def test_continuous_multiple_utterances_non_overlapping_and_sample_aligned(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=60,
            pre_roll_ms=40,
            max_utterance_ms=2000,
        )
        stream = (
            _silence(40)
            + _tone(60)
            + _silence(80)
            + _tone(60)
            + _silence(80)
            + _tone(40)
            + _silence(100)
        )
        voice, events = self._stream_and_events(stream, cfg)
        ends = self._speech_ends(events)
        self.assertEqual([e.utterance_id for e in ends], [1, 2, 3])
        self.assertEqual([e.type for e in events].count("speech_start"), 3)
        utterances = [e.utterance for e in ends]
        for index, utterance in enumerate(utterances):
            self.assertIsNotNone(utterance)
            self.assertEqual(utterance.utterance_id, index + 1)
            self.assertEqual(utterance.start_sample, events[2 * index].start_sample)
            self.assertEqual(utterance.end_sample, ends[index].end_sample)
            self.assertEqual(
                utterance.pcm,
                stream[utterance.start_sample * 2 : utterance.end_sample * 2],
            )
            self.assertEqual(len(utterance.pcm), utterance.sample_count * 2)
        for prev, nxt in zip(utterances, utterances[1:]):
            self.assertLessEqual(prev.end_sample, nxt.start_sample)
            self.assertLess(prev.start_ms, nxt.start_ms)

    def test_max_utterance_duration_splits_speech_without_loss_or_overlap(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=200,
            pre_roll_ms=20,
            max_utterance_ms=100,  # 5 frames at 20 ms
        )
        speech = _tone(300)  # 15 frames continuous speech
        voice, events = self._stream_and_events(speech, cfg)
        starts = [e for e in events if e.type == "speech_start"]
        ends = self._speech_ends(events)
        self.assertEqual(len(starts), 3)
        self.assertEqual(len(ends), 3)
        utterances = [e.utterance for e in ends]
        self.assertEqual([u.reason for u in utterances], ["max_duration", "max_duration", "input_end"])
        self.assertEqual([u.start_sample for u in utterances], [0, 1600, 3200])
        self.assertEqual([u.end_sample for u in utterances], [1600, 3200, 4800])
        self.assertEqual(
            b"".join(u.pcm for u in utterances),
            speech,
        )
        for utterance in utterances:
            self.assertEqual(len(utterance.pcm), utterance.sample_count * 2)
            self.assertLessEqual(
                utterance.end_sample - utterance.start_sample,
                1600,
            )
        for i, end_event in enumerate(ends):
            self.assertEqual(end_event.start_sample, starts[i].start_sample)
            self.assertEqual(end_event.end_sample, ends[i].end_sample)
        # The forced continuation starts immediately with the next speech frame.
        self.assertEqual(starts[1].start_sample, ends[0].end_sample)
        self.assertEqual(starts[2].start_sample, ends[1].end_sample)

    def test_vad_buffer_and_utterance_duration_are_bounded(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=100,
            pre_roll_ms=40,
            max_utterance_ms=100,
        )
        voice = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg)
        events = []
        # 2 seconds of continuous speech: must be split, never unbounded buffered.
        long_speech = _tone(2000)
        max_buffered = 0
        for chunk in _chunks(long_speech, [137, 41, 3]):
            events.extend(voice.feed(chunk))
            max_buffered = max(max_buffered, voice.buffered_frames)
        events.extend(voice.finish())
        ends = self._speech_ends(events)
        self.assertGreaterEqual(len(ends), 15)
        self.assertLessEqual(max_buffered, 10)
        self.assertLessEqual(voice.buffered_frames, 10)
        for end in ends:
            self.assertLessEqual(end.end_sample - end.start_sample, 1600)
            self.assertEqual(len(end.utterance.pcm), end.utterance.sample_count * 2)

    def test_input_finish_active_candidate_partial_frame_and_dropped_byte(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=100,
            pre_roll_ms=20,
            max_utterance_ms=2000,
        )
        # Active utterance finalized by input_end (no trailing silence needed).
        voice = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg)
        events = voice.feed(_silence(20) + _tone(40))
        events.extend(voice.finish())
        self.assertEqual([e.type for e in events], ["speech_start", "speech_end"])
        self.assertEqual(events[1].reason, "input_end")
        utterance = events[1].utterance
        self.assertEqual(utterance.end_sample, 60 * 16)
        self.assertEqual(utterance.pcm, _silence(20) + _tone(40))

        # Unconfirmed final speech candidate is rejected as noise on finish.
        cfg1 = VadConfig(
            onset_frames=2,
            min_silence_ms=40,
            pre_roll_ms=0,
            max_utterance_ms=1000,
        )
        voice2 = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg1)
        events2 = voice2.feed(_silence(20) + _tone(20))
        events2.extend(voice2.finish())
        self.assertEqual([e.type for e in events2], ["noise_rejected"])
        self.assertEqual(events2[0].reason, "input_end")
        self.assertEqual(voice2.dropped_incomplete_bytes, 0)
        self.assertEqual(voice2.finish(), [])

        # Final partial frame keeps complete trailing samples (no padding) and drops
        # only the incomplete trailing sample byte.
        cfg_onset1 = VadConfig(
            onset_frames=1,
            min_silence_ms=100,
            pre_roll_ms=0,
            max_utterance_ms=2000,
        )
        voice3 = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg_onset1)
        data = _tone(40) + b"\x11\x22\x33"  # full speech + one full sample + one byte
        events3 = voice3.feed(data)
        events3.extend(voice3.finish())
        self.assertEqual([e.type for e in events3], ["speech_start", "speech_end"])
        utterance3 = events3[1].utterance
        self.assertEqual(voice3.dropped_incomplete_bytes, 1)
        self.assertIsNotNone(voice3.finish_report)
        self.assertTrue(voice3.finish_report.partial_frame_emitted)
        self.assertEqual(utterance3.pcm, data[:-1])
        self.assertEqual(utterance3.sample_count, len(data[:-1]) // 2)
        self.assertEqual(utterance3.end_sample, utterance3.sample_count)
        self.assertEqual(utterance3.pcm[-2:], b"\x11\x22")

    def test_vad_config_validation_and_direct_vad_errors(self):
        bad_configs = [
            {"energy_threshold": -0.1},
            {"energy_threshold": 1.1},
            {"energy_threshold": float("nan")},
            {"energy_threshold": True},
            {"onset_frames": 0},
            {"onset_frames": True},
            {"min_silence_ms": 0},
            {"pre_roll_ms": -1},
            {"max_utterance_ms": 0},
        ]
        for kwargs in bad_configs:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(AudioInputError):
                    VadConfig(**kwargs)
        cfg = VadConfig()
        for invalid_generation in (True, "1", 1.5):
            with self.assertRaises(AudioInputError):
                EnergyVad(FMT16, config=cfg, input_generation=invalid_generation)
        with self.assertRaises(TypeError):
            EnergyVad(FMT16, config="not-config")
        vad = EnergyVad(FMT16, config=cfg, input_generation=7)
        frame = Pcm16Framer(FMT16).feed(_tone(20))[0]
        with self.assertRaises(AudioFormatError):
            vad.process_frame(
                AudioFrame(
                    index=0,
                    pcm=frame.pcm,
                    start_sample=0,
                    end_sample=320,
                    start_ms=0.0,
                    end_ms=20.0,
                    partial=False,
                    rms=frame.rms,
                    sample_rate=8000,
                )
            )
        with self.assertRaises(TypeError):
            vad.process_frame("frame")
        with self.assertRaises(AudioFormatError):
            vad.process_frame(
                AudioFrame(
                    index=0,
                    pcm=frame.pcm[:-1],
                    start_sample=0,
                    end_sample=320,
                    start_ms=0.0,
                    end_ms=20.0,
                    partial=False,
                    rms=frame.rms,
                    sample_rate=16000,
                )
            )
        events = vad.process_frame(frame) + vad.finish()
        self.assertEqual([e.type for e in events], ["noise_rejected"])  # single frame, onset 2
        self.assertEqual(events[0].input_generation, 7)
        with self.assertRaises(AudioInputClosedError):
            vad.process_frame(frame)
        self.assertEqual(vad.finish(), [])

        # energy_threshold is configurable: quiet tone rejected at high threshold,
        # accepted when threshold is lowered.
        quiet = _tone(40, amp=0.05)
        high = VadConfig(energy_threshold=0.9, onset_frames=1, min_silence_ms=40, pre_roll_ms=0)
        low = VadConfig(energy_threshold=0.001, onset_frames=1, min_silence_ms=40, pre_roll_ms=0)
        _, no_speech = self._stream_and_events(quiet + _silence(40), high)
        self.assertEqual(no_speech, [])
        _, speech = self._stream_and_events(_silence(20) + quiet + _silence(40), low)
        self.assertEqual([e.type for e in speech], ["speech_start", "speech_end"])
        self.assertEqual(speech[1].utterance.start_ms, 20.0)
        self.assertEqual(speech[1].utterance.pcm, quiet)

    def test_streaming_input_events_are_chunk_invariant(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=60,
            pre_roll_ms=40,
            max_utterance_ms=2000,
        )
        stream = (
            _silence(20)
            + _tone(20, amp=0.8)
            + _silence(60)
            + _tone(60)
            + _silence(40)
            + _tone(40)
            + _silence(80)
            + _tone(40)
            + _silence(80)
        )
        patterns = [[len(stream)], [1], [3, 5, 97], [7, 1, 13, 641]]
        reference_events = None
        for pattern in patterns:
            voice, events = self._stream_and_events(stream, cfg, chunks=pattern)
            self.assertEqual(events, events)  # dataclass equality on all fields
            if reference_events is None:
                reference_events = events
            else:
                self.assertEqual(events, reference_events)
            self.assertEqual(voice.total_samples, len(stream) // 2)
            self.assertEqual(voice.dropped_incomplete_bytes, 0)
            self.assertEqual(len(self._speech_ends(events)), 2)
            for end in self._speech_ends(events):
                self.assertIsInstance(end.utterance, VadUtterance)
                self.assertEqual(
                    end.utterance.pcm,
                    stream[end.utterance.start_sample * 2 : end.utterance.end_sample * 2],
                )

    def test_streaming_updates_chunks_and_turn_boundary_reset(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=80,
            pre_roll_ms=40,
            max_utterance_ms=2000,
        )
        pre = _silence(40)
        speech1 = _tone(40)
        pause = _silence(40)
        speech2 = _tone(20)
        tail = _silence(80)
        stream = pre + speech1 + pause + speech2 + tail
        whole_voice = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg)
        whole_events = whole_voice.feed(stream) + whole_voice.finish()

        voice = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg)
        updates = voice.feed_updates(stream) + voice.finish_updates()
        events = [u for u in updates if isinstance(u, VadEvent)]
        chunks = [u for u in updates if isinstance(u, SpeechAudioChunk)]
        self.assertEqual(events, whole_events)
        self.assertEqual([e.type for e in events], ["speech_start", "speech_end"])
        end = events[1]
        utterance = end.utterance
        self.assertEqual(utterance.pcm, pre + speech1 + pause + speech2)
        self.assertEqual(b"".join(c.pcm for c in chunks), utterance.pcm)
        self.assertTrue(chunks[0].initial)
        self.assertTrue(all(not c.initial for c in chunks[1:]))
        cursor = utterance.start_sample
        for chunk in chunks:
            self.assertEqual(chunk.start_sample, cursor)
            self.assertGreater(chunk.end_sample, chunk.start_sample)
            self.assertEqual(len(chunk.pcm), (chunk.end_sample - chunk.start_sample) * 2)
            cursor = chunk.end_sample
        self.assertEqual(cursor, utterance.end_sample)
        self.assertEqual(chunks[0].utterance_id, utterance.utterance_id)
        # Initial commit is pre-roll + both confirmation speech frames; the
        # short pause is held and then emitted exactly once with the resuming
        # speech frame; trailing silence never becomes a chunk.
        self.assertEqual(chunks[0].pcm, pre + speech1)
        self.assertEqual(chunks[1].pcm, pause + speech2)
        self.assertEqual(len(chunks), 2)
        # Ordered update stream interleaves speech_start before the first chunk
        # and speech_end after the last committed chunk.
        self.assertIs(updates[0], events[0])
        self.assertIsInstance(updates[1], SpeechAudioChunk)
        self.assertIs(updates[-1], events[1])

        # Unconfirmed candidate + pre-roll from old turn are dropped at turn
        # boundary; the next turn utterance starts with no old bytes/pre-roll.
        old_prefix = _silence(60) + _tone(20)  # pre-roll + one speech frame
        v2 = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg)
        self.assertEqual(v2.feed(old_prefix), [])
        switched = v2.begin_new_turn()
        self.assertEqual([e.type for e in switched], ["noise_rejected"])
        self.assertEqual(switched[0].reason, "turn_change")
        new_updates = v2.feed_updates(_tone(40) + _silence(80)) + v2.finish_updates()
        new_events = [u for u in new_updates if isinstance(u, VadEvent)]
        new_chunks = [u for u in new_updates if isinstance(u, SpeechAudioChunk)]
        self.assertEqual([e.type for e in new_events], ["speech_start", "speech_end"])
        new_utterance = new_events[1].utterance
        self.assertEqual(new_events[0].pre_roll_ms, 0.0)
        self.assertEqual(new_utterance.start_sample, len(old_prefix) // 2)
        self.assertEqual(new_utterance.pcm, _tone(40))
        self.assertEqual(b"".join(c.pcm for c in new_chunks), _tone(40))

        # Active utterance finalized at turn boundary with reason turn_change;
        # committed chunks still exactly cover the emitted utterance.
        v3 = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg)
        active_updates = v3.feed_updates(_silence(20) + _tone(40))
        switch_events = v3.begin_new_turn()
        events3 = [u for u in active_updates if isinstance(u, VadEvent)]
        chunks3 = [u for u in active_updates if isinstance(u, SpeechAudioChunk)]
        self.assertEqual([e.type for e in events3], ["speech_start"])
        self.assertEqual([e.type for e in switch_events], ["speech_end"])
        self.assertEqual(switch_events[0].reason, "turn_change")
        utterance3 = switch_events[0].utterance
        self.assertEqual(b"".join(c.pcm for c in chunks3), utterance3.pcm)
        self.assertEqual(b"".join(c.pcm for c in chunks3), _silence(20) + _tone(40))
        self.assertEqual(v3.begin_new_turn(), [])

        # Not-yet-framed old bytes are discarded at a turn boundary.
        framer = Pcm16Framer(FMT16, frame_ms=20)
        self.assertEqual(framer.feed(b"\x01"), [])
        self.assertEqual(framer.discard_pending(), 1)
        self.assertEqual(framer.discard_pending(), 0)
        self.assertEqual(len(framer.feed(_tone(20))), 1)
        framer.finish()

    def test_streaming_finish_updates_commits_partial_frame_before_end(self):
        cfg = VadConfig(
            onset_frames=2,
            min_silence_ms=60,
            pre_roll_ms=0,
            max_utterance_ms=2000,
        )
        voice = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=cfg)
        speech = _tone(40)
        partial = b"\x10\x20"
        updates = voice.feed_updates(speech + partial)
        updates.extend(voice.finish_updates())
        events = [u for u in updates if isinstance(u, VadEvent)]
        chunks = [u for u in updates if isinstance(u, SpeechAudioChunk)]
        self.assertEqual([e.type for e in events], ["speech_start", "speech_end"])
        utterance = events[1].utterance
        self.assertEqual(events[1].reason, "input_end")
        self.assertEqual(utterance.end_sample, 641)
        self.assertEqual(utterance.pcm, speech + partial)
        self.assertEqual(b"".join(c.pcm for c in chunks), utterance.pcm)
        self.assertEqual(chunks[-1].pcm, partial)
        self.assertEqual(chunks[-1].end_sample, 641)

    def test_streaming_input_finish_close_and_empty_rules(self):
        voice = StreamingVoiceInput(FMT16, frame_ms=20, input_generation=9)
        self.assertEqual(voice.feed(b""), [])
        self.assertEqual(voice.finish(), [])
        self.assertEqual(voice.dropped_incomplete_bytes, 0)
        self.assertTrue(voice.closed)
        self.assertEqual(voice.finish(), [])
        self.assertEqual(voice.finish_report.total_samples, 0)
        with self.assertRaises(AudioInputClosedError):
            voice.feed(b"\x00\x00")

        closed_voice = StreamingVoiceInput(FMT16, frame_ms=20)
        closed_voice.feed(_tone(60))
        closed_voice.close()
        self.assertTrue(closed_voice.closed)
        with self.assertRaises(AudioInputClosedError):
            closed_voice.feed(b"\x00\x00")
        self.assertEqual(closed_voice.finish(), [])
        closed_voice.close()

        # Only a trailing incomplete byte through the combined stream.
        one_byte = StreamingVoiceInput(FMT16, frame_ms=20)
        self.assertEqual(one_byte.feed(b"\x01"), [])
        events = one_byte.finish()
        self.assertEqual(events, [])
        self.assertEqual(one_byte.dropped_incomplete_bytes, 1)
        self.assertEqual(one_byte.total_samples, 0)


if __name__ == "__main__":
    unittest.main()
