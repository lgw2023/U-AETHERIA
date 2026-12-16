#!/usr/bin/env python3
"""Offline V01 streaming voice playback demo.

Run from the repository root:
    python3 spikes/voice/demo.py

No network, microphone, audio device, TTS service, or credentials are used.
"""

from __future__ import annotations

from dataclasses import asdict
import json

from simulated_transport import SimulatedTransport
from synthetic import silence_pcm, tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    PcmFormat,
    PlaybackEngine,
    SegmentSpec,
)

FMT = PcmFormat()


def _engine(plan_on_start=False):
    sim = SimulatedTransport(
        chunk_ms=20,
        plan_on_start=plan_on_start,
    )
    sink = DeterministicSilentSink(FMT)
    engine = PlaybackEngine(sim, sink, block_ms=10)
    return sim, sink, engine


def _print_receipt(label, receipt):
    print(f"{label}: {json.dumps(asdict(receipt), ensure_ascii=False, sort_keys=True)}")


def section_streaming():
    print("== 1. 流式多段播放：首块早播、严格顺序、接收/完成分离 ==")
    sim, sink, engine = _engine(plan_on_start=True)
    handle = engine.start_turn(
        "turn-demo-1",
        [
            SegmentSpec(0, "你好，我是栖光。", "seg-0"),
            SegmentSpec(1, "这是离线流式语音演示。", "seg-1"),
        ],
    )
    print(f"turn_id={handle.turn_id} playback_id={handle.playback_id}")

    assert sim.deliver_next(), "planned first chunk should exist"
    engine.advance(10)
    early = engine.segment_receipts[-1]
    print(
        "首块早播（尚未收到段结束）: "
        f"state={early.state} consumed={early.consumed_bytes}B "
        f"position={early.position_ms:.1f}ms terminal={early.terminal}"
    )
    assert not early.terminal and early.consumed_bytes == 480 and early.state == "playing"

    while engine.diagnostics().active:
        sim.deliver_next()
        engine.advance(10)
        assert engine.now_ms < 5000, "demo streaming clock ran away"

    completed = [r for r in engine.segment_receipts if r.terminal]
    for receipt in completed:
        _print_receipt("segment terminal", receipt)
    _print_receipt("turn terminal", engine.turn_receipts[-1])
    assert [r.state for r in completed] == ["completed", "completed"]
    assert engine.turn_receipts[-1].state == "completed"
    assert engine.turn_receipts[-1].consumed_bytes == engine.turn_receipts[-1].received_bytes
    assert sink.pending_bytes() == 0
    assert engine.current_mouth == 0.0
    audio = [c for c in engine.lipsync_timeline if c.kind == "audio"]
    assert [c.seq for c in audio] == sorted(c.seq for c in audio)
    reset = engine.lipsync_timeline[-1]
    print(
        f"口型时间轴: {len(engine.lipsync_timeline)} cues, "
        f"audio={len(audio)}, 最后={reset.kind} openness={reset.openness}"
    )
    print()


def section_interrupt_and_reused_ids():
    print("== 2. 播放中打断、切换复用业务 ID 的新轮次、迟到回调丢弃 ==")
    sim, sink, engine = _engine(plan_on_start=False)
    old = engine.start_turn("turn-reused", [SegmentSpec(0, "旧轮次", "seg-reused")])
    sim.emit_chunk(old.playback_id, 0, tone_pcm(40, amplitude=0.4))
    engine.advance(10)
    interrupted = engine.interrupt("user_barge_in", playback_id=old.playback_id)
    assert interrupted
    old_turn = engine.turn_receipts[-1]
    print(
        f"打断 old playback_id={old.playback_id}: state={old_turn.state} "
        f"consumed={old_turn.consumed_bytes}B position={old_turn.position_ms:.1f}ms"
    )
    assert old_turn.state == "interrupted" and sink.pending_bytes() == 0

    new = engine.start_turn("turn-reused", [SegmentSpec(0, "新轮次", "seg-reused")])
    dropped_before = engine.diagnostics().dropped_events
    sim.emit_chunk(old.playback_id, 0, tone_pcm(20, amplitude=0.9))
    sim.emit_end(old.playback_id, 0)
    sim.emit_error(old.playback_id, "late_error", "late callback")
    assert engine.active_handle == new, "old callbacks must not replace the new turn"
    sim.emit_chunk(new.playback_id, 0, tone_pcm(20, amplitude=0.3))
    sim.emit_end(new.playback_id, 0)
    engine.advance(20)
    new_turn = engine.turn_receipts[-1]
    print(
        f"新轮次复用同一 turn_id/segment_id: playback_id={new.playback_id} "
        f"state={new_turn.state} dropped_late_events="
        f"{engine.diagnostics().dropped_events - dropped_before}"
    )
    assert new.playback_id > old.playback_id
    assert new_turn.state == "completed"
    assert engine.diagnostics().dropped_events == dropped_before + 3
    print()


def section_cancel_and_cleanup():
    print("== 3. 主动取消与缓冲/调度回收 ==")
    sim, sink, engine = _engine(plan_on_start=True)
    handle = engine.start_turn(
        "turn-cancel",
        [SegmentSpec(0, "第一段", "s0"), SegmentSpec(1, "第二段", "s1")],
    )
    sim.deliver_next()
    engine.advance(10)
    cancelled = engine.cancel("user_cancel", playback_id=handle.playback_id)
    assert cancelled
    diag = engine.diagnostics()
    print(
        f"cancel playback_id={handle.playback_id}: "
        f"turn_state={engine.turn_receipts[-1].state} sink_pending={sink.pending_bytes()} "
        f"engine_buffered={diag.engine_buffered_bytes} "
        f"transport_scheduled={sim.pending_event_count} "
        f"transport_active={len(sim.active_playbacks)} discarded_total={diag.discarded_bytes_total}B"
    )
    assert engine.turn_receipts[-1].state == "cancelled"
    assert sink.pending_bytes() == 0
    assert diag.engine_buffered_bytes == 0
    assert sim.pending_event_count == 0
    assert len(sim.active_playbacks) == 0
    assert diag.discarded_bytes_total > 0
    print()


def section_lipsync():
    print("== 4. 口型时间轴：有声音频、静音、underrun、停止归零 ==")
    sim, sink, engine = _engine(plan_on_start=False)
    handle = engine.start_turn("turn-lip", [SegmentSpec(0, "口型", "s0")])
    pb = handle.playback_id
    sim.emit_chunk(pb, 0, tone_pcm(10, amplitude=0.5))
    engine.advance(10)
    sim.emit_chunk(pb, 0, silence_pcm(10))
    engine.advance(10)
    engine.advance(10)  # no queued PCM -> underrun silence
    engine.cancel("demo_stop", playback_id=pb)
    for cue in engine.lipsync_timeline:
        print(
            f"t=[{cue.start_ms},{cue.end_ms}) kind={cue.kind} "
            f"openness={cue.openness:.4f} rms={cue.rms:.4f} "
            f"reason={cue.reason}"
        )
    assert engine.lipsync_timeline[0].kind == "audio"
    assert engine.lipsync_timeline[0].openness > 0.3
    assert engine.lipsync_timeline[1].openness == 0.0  # silent PCM
    underrun = next(c for c in engine.lipsync_timeline if c.kind == "underrun")
    assert underrun.openness == 0.0
    reset = engine.lipsync_timeline[-1]
    assert reset.kind == "reset" and reset.openness == 0.0 and engine.current_mouth == 0.0
    print(
        "语义: 时间单位 ms（确定性静音时钟）；openness=clamp(normalized RMS * 1.0, 0..1)，"
        "为能量近似而非音素/viseme。"
    )
    engine.close()


def main():
    print("U-AETHERIA V01 离线语音播放引擎演示（无网络、无真实播音、无凭据）")
    print(f"格式: PCM16LE mono {FMT.sample_rate}Hz；输出块 10ms；传输: SimulatedTransport")
    print()
    section_streaming()
    section_interrupt_and_reused_ids()
    section_cancel_and_cleanup()
    section_lipsync()
    print()
    print("DEMO OK")


if __name__ == "__main__":
    main()
