"""Offline V03 demo: PCM framing/VAD, scripted streaming ASR, explicit barge-in.

Everything is synthetic and local: no network, no microphone, no audio device,
no speech model, no dialogue routing, and no credentials.
"""

from audio_input import (
    Pcm16Framer,
    StreamingVoiceInput,
    VadConfig,
)
from barge_in import BargeInController
from simulated_transport import SimulatedTransport
from streaming_asr import (
    AsrConfig,
    AsrScript,
    ScriptedAsrTransport,
    VoiceInputPipeline,
)
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
)

FMT16 = PcmFormat(sample_rate=16000)
FMT24 = PcmFormat(sample_rate=24000)
VAD_CFG = VadConfig(
    onset_frames=2,
    min_silence_ms=60,
    pre_roll_ms=40,
    max_utterance_ms=2000,
)


def silence(ms):
    return silence_pcm(ms, sample_rate=16000)


def tone(ms, amp=0.35):
    return tone_pcm(ms, amplitude=amp, sample_rate=16000)


def speech_start_event(input_generation):
    from audio_input import VadEvent

    return VadEvent(
        type="speech_start",
        utterance_id=1,
        input_generation=input_generation,
        sample_rate=16000,
        start_sample=0,
        end_sample=320,
        start_ms=0.0,
        end_ms=20.0,
    )


def feed_chunked(pipeline, pcm, pattern):
    events = []
    pos = 0
    index = 0
    while pos < len(pcm):
        size = pattern[index % len(pattern)]
        events.extend(pipeline.feed(pcm[pos : pos + size]))
        pos += size
        index += 1
    return events


def main():
    # Section 1: framing/sample-boundary rules and chunk invariance.
    framer = Pcm16Framer(FMT16)
    frames = framer.feed(tone(20) + b"\x01\x02\x03")
    report = framer.finish()
    assert len(frames) == 1 and len(report.frames) == 1
    assert report.frames[0].partial and report.frames[0].sample_count == 1
    assert report.frames[0].pcm == b"\x01\x02"
    assert report.dropped_incomplete_bytes == 1
    print(
        "FRAMING partial_frame_samples=1 no_padding=True "
        "dropped_incomplete_bytes=1"
    )

    stream = (
        silence(20)
        + tone(20, amp=0.8)  # one-frame transient noise
        + silence(60)
        + tone(60)
        + silence(40)  # short pause < min_silence_ms=60, same utterance
        + tone(40)
        + silence(100)
        + tone(40)
        + silence(100)
    )
    frame_bytes = 640  # 20 ms at 16 kHz mono PCM16LE
    whole_input = StreamingVoiceInput(FMT16, frame_ms=20, vad_config=VAD_CFG)
    whole_events = whole_input.feed(stream)
    whole_events.extend(whole_input.finish())

    scripts = [
        AsrScript(
            partials=("syn", "syn-utt-1"),
            final="SYNTHETIC_UTTERANCE_1",
            partial_at_bytes=(1000, 3000),
        ),
        AsrScript(
            partials=("syn-utt-2",),
            final="SYNTHETIC_UTTERANCE_2",
            partial_at_bytes=(1000,),
        ),
    ]
    asr_sim = ScriptedAsrTransport(scripts, auto_emit=True)
    pipeline = VoiceInputPipeline(
        FMT16,
        frame_ms=20,
        vad_config=VAD_CFG,
        asr_transport=asr_sim,
        asr_config=AsrConfig(final_timeout_ms=None),
        turn_id="demo-turn",
        input_generation=1,
    )
    staged_events = []
    partials_before_end = []

    # Stage 1: prefix through the end of the confirmation frame (7 frames).
    staged_events.extend(pipeline.feed(stream[: 7 * frame_bytes]))
    assert [e.type for e in staged_events] == ["noise_rejected", "speech_start"]
    assert asr_sim.opened_generations == (1,)
    assert dict(asr_sim.end_audio_counts) == {1: 0}
    assert len(asr_sim.audio_bytes(1)) == 2560
    early_partials = pipeline.poll_asr()
    assert len(early_partials) == 1
    assert early_partials[0].state == "partial"
    assert not early_partials[0].is_final and not early_partials[0].terminal
    assert early_partials[0].end_sample is None
    partials_before_end.extend(early_partials)
    assert not any(r.terminal or r.is_final for r in pipeline.results)
    print(
        "STREAMING_BEFORE_SPEECH_END opened=True "
        f"bytes_sent={len(asr_sim.audio_bytes(1))} "
        f"partial={early_partials[0].text!r} final_seen=False "
        "end_audio_calls=0"
    )

    # Stage 2: speech continues (with an internal pause) before the sentence ends.
    staged_events.extend(pipeline.feed(stream[7 * frame_bytes : 12 * frame_bytes]))
    assert len(asr_sim.audio_bytes(1)) == 5760
    assert dict(asr_sim.end_audio_counts) == {1: 0}
    second_partials = pipeline.poll_asr()
    assert [r.text for r in second_partials] == ["syn-utt-1"]
    assert all(r.state == "partial" and not r.is_final for r in second_partials)
    partials_before_end.extend(second_partials)
    assert not any(r.terminal for r in pipeline.results)
    print(
        f"STREAMING_CONTINUE bytes_sent={len(asr_sim.audio_bytes(1))} "
        "partials_before_end=2 end_audio_calls=0"
    )

    # Stage 3: trailing silence endpoints utterance 1 -> end_audio once + final.
    staged_events.extend(pipeline.feed(stream[12 * frame_bytes : 17 * frame_bytes]))
    end1 = [e for e in staged_events if e.type == "speech_end"]
    assert [e.utterance.utterance_id for e in end1] == [1]
    assert dict(asr_sim.end_audio_counts) == {1: 1}
    assert asr_sim.audio_bytes(1) == end1[0].utterance.pcm
    final1 = pipeline.poll_asr()
    assert [r.text for r in final1] == ["SYNTHETIC_UTTERANCE_1"]
    assert final1[0].is_final and final1[0].terminal
    assert final1[0].end_sample == end1[0].utterance.end_sample
    print(
        "STREAMING_END reason=silence end_audio_calls=1 "
        "audio_matches_utterance=True "
        f"final={final1[0].text!r} end_sample={final1[0].end_sample}"
    )

    # Stage 4: second utterance opens and exposes its partial before speech_end.
    staged_events.extend(pipeline.feed(stream[17 * frame_bytes : 19 * frame_bytes]))
    assert asr_sim.opened_generations == (1, 2)
    assert [e.type for e in staged_events[-1:]] == ["speech_start"]
    assert len(asr_sim.audio_bytes(2)) == 2560
    assert dict(asr_sim.end_audio_counts)[2] == 0
    partial2 = pipeline.poll_asr()
    assert [r.text for r in partial2] == ["syn-utt-2"]
    assert not partial2[0].is_final and partial2[0].end_sample is None
    partials_before_end.extend(partial2)
    print(
        "STREAMING_SECOND_UTT opened=True "
        f"bytes_sent={len(asr_sim.audio_bytes(2))} "
        f"partial={partial2[0].text!r} final_seen=False end_audio_calls=0"
    )

    # Stage 5: final utterance endpoint -> end_audio once + final; finish input.
    staged_events.extend(pipeline.feed(stream[19 * frame_bytes :]))
    staged_events.extend(pipeline.finish_input())
    assert staged_events == whole_events
    assert dict(asr_sim.end_audio_counts) == {1: 1, 2: 1}
    final2 = pipeline.poll_asr()
    assert [r.text for r in final2] == ["SYNTHETIC_UTTERANCE_2"]
    assert final2[0].is_final and final2[0].terminal
    speech_ends = [e for e in staged_events if e.type == "speech_end"]
    assert len(speech_ends) == 2
    assert asr_sim.audio_bytes(1) == speech_ends[0].utterance.pcm
    assert asr_sim.audio_bytes(2) == speech_ends[1].utterance.pcm
    assert [r.state for r in partials_before_end] == ["partial", "partial", "partial"]
    assert sum(1 for r in pipeline.results if r.terminal) == 2
    assert all(r.state == "completed" for r in pipeline.results if r.terminal)
    print(
        "ASR_ORDERED_PCM full_utterance_bytes_sent_in_order=True "
        "partial_not_final=True end_audio_once_per_sentence=True"
    )

    # Independent odd/1-byte chunking produces identical events, results, chunks.
    odd_sim = ScriptedAsrTransport(scripts, auto_emit=True)
    odd_pipeline = VoiceInputPipeline(
        FMT16,
        frame_ms=20,
        vad_config=VAD_CFG,
        asr_transport=odd_sim,
        asr_config=AsrConfig(final_timeout_ms=None),
        turn_id="demo-turn",
        input_generation=1,
    )
    odd_events = feed_chunked(odd_pipeline, stream, [7, 3, 11, 1])
    odd_events.extend(odd_pipeline.finish_input())
    odd_pipeline.poll_asr()
    assert odd_events == whole_events == staged_events
    assert odd_pipeline.results == pipeline.results
    assert odd_sim.audio_chunks(1) == asr_sim.audio_chunks(1)
    assert odd_sim.audio_chunks(2) == asr_sim.audio_chunks(2)
    print("CHUNK_INVARIANCE whole_vs_odd_chunks=True results_equal=True")

    print("VAD events:")
    for event in staged_events:
        if event.type == "speech_end":
            u = event.utterance
            print(
                f"  {event.type} utt={event.utterance_id} reason={event.reason} "
                f"samples=[{u.start_sample},{u.end_sample}) "
                f"ms=[{u.start_ms:.3f},{u.end_ms:.3f}) "
                f"pre_roll_ms={u.pre_roll_ms:.1f} bytes={len(u.pcm)}"
            )
        else:
            print(
                f"  {event.type} utt={event.utterance_id} "
                f"samples=[{event.start_sample},{event.end_sample}) "
                f"reason={event.reason}"
            )
    print("Scripted ASR results (not audio inference):")
    for result in pipeline.results:
        end_sample = "?" if result.end_sample is None else str(result.end_sample)
        end_ms = "?" if result.end_ms is None else f"{result.end_ms:.1f}"
        print(
            f"  gen={result.recognition_generation} turn={result.turn_id} "
            f"utt={result.utterance_id} state={result.state} "
            f"terminal={result.terminal} is_final={result.is_final} "
            f"text={result.text!r} samples=[{result.start_sample},{end_sample}) "
            f"ms=[{result.start_ms:.1f},{end_ms})"
        )

    # Section 2: explicit barge-in, default off then enabled, plus recovery.
    playback_sim = SimulatedTransport(plan_on_start=True)
    sink = DeterministicSilentSink(FMT24)
    engine = PlaybackEngine(playback_sim, sink)
    first_handle = engine.start_turn(
        "reuse-turn", [SegmentSpec(0, "SYNTHETIC_PLAYBACK")]
    )
    playback_sim.deliver_all()
    engine.advance(20)
    pending_before = sink.pending_bytes()
    assert engine.active_handle == first_handle and pending_before > 0
    print(
        f"BARGE_IN playback_id={first_handle.playback_id} turn={first_handle.turn_id} "
        f"pending_bytes={pending_before} mouth={engine.current_mouth:.3f}"
    )

    controller = BargeInController(engine)  # default disabled
    binding_off = controller.arm(
        input_generation=1, playback_id=first_handle.playback_id
    )
    disabled_pipeline = VoiceInputPipeline(
        FMT16,
        vad_config=VAD_CFG,
        asr_transport=ScriptedAsrTransport([AsrScript(final="SYNTHETIC_OFF")], auto_emit=True),
        input_generation=1,
    )
    off_events = disabled_pipeline.feed(tone(40) + silence(100))
    start_event = [e for e in off_events if e.type == "speech_start"][0]
    disabled_result = controller.on_vad_event(binding_off, start_event)
    assert disabled_result.reason == "disabled"
    assert engine.active_handle == first_handle
    assert sink.pending_bytes() == pending_before
    assert engine.turn_receipts == []
    print(
        f"BARGE_IN_DEFAULT_OFF action={disabled_result.action} "
        f"reason={disabled_result.reason} playback_still_active=True"
    )

    controller.set_enabled(True)
    binding_on = controller.arm(
        input_generation=2, playback_id=first_handle.playback_id
    )
    barge_pipeline = VoiceInputPipeline(
        FMT16,
        vad_config=VAD_CFG,
        asr_transport=ScriptedAsrTransport([AsrScript(final="SYNTHETIC_BARGE")], auto_emit=True),
        turn_id="reuse-turn",
        input_generation=2,
    )
    barge_events = barge_pipeline.feed(tone(40) + silence(100))
    for event in barge_events:
        outcome = controller.on_vad_event(binding_on, event)
        if event.type == "speech_start":
            assert outcome.action == "interrupted"
            print(
                f"BARGE_IN_CONFIRMED action={outcome.action} reason={outcome.reason} "
                f"playback_id={outcome.playback_id} utterance_id={outcome.utterance_id}"
            )
        else:
            assert outcome.action == "ignored"
    barge_pipeline.finish_input()
    assert engine.active_handle is None
    assert sink.pending_bytes() == 0
    assert engine.current_mouth == 0.0
    assert len(engine.turn_receipts) == 1
    assert engine.turn_receipts[-1].state == "interrupted"
    assert engine.lipsync_timeline[-1].kind == "reset"
    assert engine.lipsync_timeline[-1].openness == 0.0
    print(
        f"BARGE_IN_CLEANUP sink_pending=0 mouth=0.0 "
        f"turn_terminal={engine.turn_receipts[-1].state} reset_cue=True"
    )
    repeat = controller.on_vad_event(binding_on, speech_start_event(2))
    assert repeat.reason == "already_triggered"
    assert len(engine.turn_receipts) == 1
    print(f"BARGE_IN_REPEAT_IGNORED reason={repeat.reason}")

    # Recovery: new playback generation reuses the same business turn_id.
    second_handle = engine.start_turn(
        "reuse-turn", [SegmentSpec(0, "SYNTHETIC_PLAYBACK_2")]
    )
    playback_sim.deliver_all()
    engine.advance(20)
    assert engine.active_handle == second_handle and sink.pending_bytes() > 0
    pending_second = sink.pending_bytes()
    binding_new = controller.arm(
        input_generation=3, playback_id=second_handle.playback_id
    )
    late = controller.on_vad_event(binding_on, speech_start_event(2))
    assert late.reason == "stale_binding"
    assert engine.active_handle == second_handle
    assert sink.pending_bytes() == pending_second
    print(
        f"BARGE_IN_RECOVERY old_binding_ignored_reason={late.reason} "
        f"new_playback_id={second_handle.playback_id} still_active=True"
    )
    recovery_pipeline = VoiceInputPipeline(
        FMT16,
        vad_config=VAD_CFG,
        asr_transport=ScriptedAsrTransport([AsrScript(final="SYNTHETIC_RECOVERY")], auto_emit=True),
        turn_id="reuse-turn",
        input_generation=3,
    )
    recovery_events = recovery_pipeline.feed(tone(40) + silence(100))
    for event in recovery_events:
        if event.type == "speech_start":
            recovery_outcome = controller.on_vad_event(binding_new, event)
            assert recovery_outcome.action == "interrupted"
    recovery_pipeline.finish_input()
    assert engine.active_handle is None and sink.pending_bytes() == 0
    assert engine.current_mouth == 0.0
    assert len(engine.turn_receipts) == 2
    assert [r.playback_id for r in engine.turn_receipts] == [
        first_handle.playback_id,
        second_handle.playback_id,
    ]
    assert all(r.state == "interrupted" for r in engine.turn_receipts)
    print(
        f"BARGE_IN_RECOVERY_INTERRUPTED new_playback_id={second_handle.playback_id} "
        f"terminal_states={[r.state for r in engine.turn_receipts]} mouth=0.0"
    )

    # Section 3: abnormal path - ASR final timeout, cleanup, late result, recovery.
    timeout_sim = ScriptedAsrTransport(auto_emit=False)
    timeout_pipeline = VoiceInputPipeline(
        FMT16,
        frame_ms=20,
        vad_config=VAD_CFG,
        asr_transport=timeout_sim,
        asr_config=AsrConfig(final_timeout_ms=60),
        turn_id="timeout-turn",
        input_generation=4,
    )
    timeout_events = timeout_pipeline.feed(tone(40) + silence(100))
    assert any(e.type == "speech_end" for e in timeout_events)
    assert timeout_sim.opened_generations == (1,)
    timed_out = timeout_pipeline.advance(60)
    assert len(timed_out) == 1
    assert (timed_out[0].state, timed_out[0].terminal, timed_out[0].is_final) == (
        "failed",
        True,
        False,
    )
    assert timed_out[0].error_code == "asr_timeout"
    assert timed_out[0].text is None
    assert timeout_sim.cancelled_calls == ((1, "asr_timeout"),)
    timeout_sim.emit_final(1, "SYNTHETIC_LATE_MUST_NOT_COMMIT")
    assert timeout_pipeline.poll_asr() == []
    recover_events = timeout_pipeline.feed(tone(40) + silence(100))
    assert any(e.type == "speech_end" for e in recover_events)
    assert timeout_sim.opened_generations == (1, 2)
    timeout_sim.emit_final(2, "SYNTHETIC_TIMEOUT_RECOVERY")
    recovered = timeout_pipeline.poll_asr()
    assert len(recovered) == 1 and recovered[0].state == "completed"
    assert recovered[0].text == "SYNTHETIC_TIMEOUT_RECOVERY"
    assert len([r for r in timeout_pipeline.results if r.terminal]) == 2
    print(
        "ASR_TIMEOUT_RECOVERY timeout_state=failed timeout_text=None "
        "late_result_dropped=True recovered=completed"
    )
    timeout_pipeline.close()

    print("VOICE INPUT DEMO OK")


if __name__ == "__main__":
    main()
