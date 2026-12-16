#!/usr/bin/env python3
"""Offline V02 incremental text stream + stall recovery demo.

Run from the repository root:
    python3 spikes/voice/demo_incremental.py

No network, microphone, audio device, TTS service, or credentials are used.
"""

from __future__ import annotations

from simulated_transport import SimulatedTransport
from synthetic import tone_pcm
from voice_engine import (
    DeterministicSilentSink,
    PcmFormat,
    PlaybackEngine,
)

FMT = PcmFormat()
TICK_BYTES = 480


def _make(plan_on_start=False, **engine_kwargs):
    sim = SimulatedTransport(
        chunk_ms=20,
        plan_on_start=plan_on_start,
    )
    sink = DeterministicSilentSink(FMT)
    engine = PlaybackEngine(sim, sink, block_ms=10, **engine_kwargs)
    return sim, sink, engine


def _drain_until(engine, sim, predicate, *, limit=1000):
    steps = 0
    while not predicate():
        sim.deliver_next()
        engine.advance(10)
        steps += 1
        if steps > limit:
            raise RuntimeError("demo drain exceeded step limit")
    return steps


def section_incremental_stream():
    print("== 1. 增量文本流：首段早播、暂停等待、续接、最终封口 ==")
    sim, sink, engine = _make(
        plan_on_start=True,
        input_idle_timeout_ms=500,
        first_audio_timeout_ms=500,
        stall_timeout_ms=500,
    )
    handle = engine.open_turn("turn-inc-demo")
    engine.append_segment(handle, 0, "你好，这是首段。", "seg-0")
    print(
        f"open/append seg0: playback_id={handle.playback_id} segment_count="
        f"{engine.diagnostics().segment_count} phase={engine.diagnostics().wait_phase}"
    )
    assert engine.diagnostics().segment_count == 1
    assert engine.diagnostics().wait_phase == "awaiting_first_audio"

    # Deliver only the first synthetic 20 ms chunk and advance 10 ms.
    assert sim.deliver_next()
    engine.advance(10)
    early = engine.segment_receipts[-1]
    print(
        "首段早播（第二段尚未追加）: "
        f"seq={early.seq} segment_id={early.segment_id} state={early.state} "
        f"consumed={early.consumed_bytes}B position={early.position_ms:.1f}ms "
        f"segment_count={engine.diagnostics().segment_count} "
        f"turn_terminal={len(engine.turn_receipts)}"
    )
    assert early.seq == 0 and early.state == "playing"
    assert early.consumed_bytes == TICK_BYTES
    assert engine.diagnostics().segment_count == 1
    assert engine.turn_receipts == []

    # Finish segment 0; the unsealed turn must stay open waiting for upstream.
    steps0 = _drain_until(
        engine,
        sim,
        lambda: any(
            r.terminal and r.seq == 0 for r in engine.segment_receipts
        ),
    )
    diag = engine.diagnostics()
    print(
        f"seg0 播完（等待后续段，不提前结束轮次）: active={diag.active} "
        f"sealed={diag.sealed} phase={diag.wait_phase} "
        f"turn_terminal={len(engine.turn_receipts)} mouth={engine.current_mouth:.1f} "
        f"ticks={steps0}"
    )
    assert diag.active and not diag.sealed
    assert diag.wait_phase == "awaiting_input"
    assert engine.turn_receipts == []
    assert engine.current_mouth == 0.0
    assert sink.pending_bytes() == 0

    # Upstream returns later with segment 1 (same turn, second appended segment).
    engine.append_segment(handle, 1, "第二段随后到达。", "seg-1")
    print(
        f"append seg1: segment_count={engine.diagnostics().segment_count} "
        f"appended={[s.segment_id for s in sim.appended_segments(handle.playback_id)]} "
        f"phase={engine.diagnostics().wait_phase}"
    )
    assert engine.diagnostics().segment_count == 2
    assert [s.segment_id for s in sim.appended_segments(handle.playback_id)] == [
        "seg-0",
        "seg-1",
    ]
    steps1 = _drain_until(
        engine,
        sim,
        lambda: any(
            r.terminal and r.seq == 1 for r in engine.segment_receipts
        ),
    )
    diag = engine.diagnostics()
    print(
        f"seg1 播完（仍未封口）: active={diag.active} sealed={diag.sealed} "
        f"phase={diag.wait_phase} turn_terminal={len(engine.turn_receipts)} "
        f"ticks={steps1}"
    )
    assert diag.active and not diag.sealed
    assert diag.wait_phase == "awaiting_input"
    assert engine.turn_receipts == []

    # Explicit seal: only now does the turn get its single terminal receipt.
    assert engine.end_input(handle)
    turn = engine.turn_receipts[-1]
    print(
        f"end_input 封口: state={turn.state} terminal_count={len(engine.turn_receipts)} "
        f"segments={turn.segment_states} consumed={turn.consumed_bytes}B "
        f"position={turn.position_ms:.1f}ms input_end_calls={sim.input_end_calls}"
    )
    assert len(engine.turn_receipts) == 1
    assert turn.state == "completed"
    assert turn.segment_states == ("completed", "completed")
    assert turn.consumed_bytes == turn.received_bytes
    assert sink.pending_bytes() == 0
    assert engine.current_mouth == 0.0
    assert engine.lipsync_timeline[-1].kind == "reset"
    assert sim.input_end_calls == (handle.playback_id,)
    print()


def section_first_audio_timeout_recovery():
    print("== 2. 已追加但一直无音频：first_audio_timeout 失败、迟到丢弃、新轮次恢复 ==")
    sim, sink, engine = _make(
        plan_on_start=False,
        input_idle_timeout_ms=None,
        first_audio_timeout_ms=50,
        stall_timeout_ms=None,
    )
    handle = engine.open_turn("turn-timeout")
    engine.append_segment(handle, 0, "一直等不到音频。", "seg-0")
    engine.advance(50)
    turn = engine.turn_receipts[-1]
    print(
        f"超时: state={turn.state} error_code={turn.error_code} "
        f"terminal_count={len(engine.turn_receipts)} sink_pending={sink.pending_bytes()} "
        f"stops={sim.stops}"
    )
    assert turn.state == "failed" and turn.error_code == "first_audio_timeout"
    assert len(engine.turn_receipts) == 1
    assert sink.pending_bytes() == 0
    assert engine.diagnostics().active is False
    assert engine.current_mouth == 0.0
    assert engine.lipsync_timeline[-1].kind == "reset"

    dropped_before = engine.diagnostics().dropped_events
    sim.emit_chunk(handle.playback_id, 0, tone_pcm(20, amplitude=0.4))
    sim.emit_end(handle.playback_id, 0)
    sim.emit_error(handle.playback_id, "late", "late callback")
    engine.advance(10)
    print(
        f"迟到回调: dropped={engine.diagnostics().dropped_events - dropped_before} "
        f"turn_terminal_count={len(engine.turn_receipts)} active={engine.diagnostics().active}"
    )
    assert engine.diagnostics().dropped_events == dropped_before + 3
    assert len(engine.turn_receipts) == 1
    assert sink.pending_bytes() == 0

    # No automatic retry: recovery is an explicit new turn.
    recovered = engine.open_turn("turn-recovered")
    engine.append_segment(recovered, 0, "手动恢复的新轮次。", "seg-0")
    sim.emit_chunk(recovered.playback_id, 0, tone_pcm(20, amplitude=0.4))
    sim.emit_end(recovered.playback_id, 0)
    engine.advance(20)
    assert engine.end_input(recovered)
    turn2 = engine.turn_receipts[-1]
    print(
        f"新轮次: playback_id={recovered.playback_id} state={turn2.state} "
        f"turn_terminal_count={len(engine.turn_receipts)}"
    )
    assert turn2.playback_id == recovered.playback_id
    assert turn2.state == "completed"
    assert len(engine.turn_receipts) == 2
    engine.close()
    print()


def section_midstream_stall_after_drain():
    print("== 3. 中途停滞：先安全排空缓冲，再在真正饥饿后 stall_timeout 清理 ==")
    sim, sink, engine = _make(
        plan_on_start=False,
        input_idle_timeout_ms=None,
        first_audio_timeout_ms=None,
        stall_timeout_ms=50,
    )
    handle = engine.open_turn("turn-stall")
    engine.append_segment(handle, 0, "已收到一部分音频。", "seg-0")
    engine.end_input(handle)
    pcm = tone_pcm(100, amplitude=0.4)
    sim.emit_chunk(handle.playback_id, 0, pcm)  # 100 ms audio, no end event
    engine.advance(100)  # drains 100 ms > 50 ms timeout without false failure
    print(
        f"排空 100ms 缓冲（超时阈值 50ms）: active={engine.diagnostics().active} "
        f"phase={engine.diagnostics().wait_phase} consumed={engine.segment_receipts[-1].consumed_bytes}B"
    )
    assert engine.diagnostics().active
    assert engine.diagnostics().wait_phase == "awaiting_continuation"
    assert engine.segment_receipts[-1].consumed_bytes == len(pcm)
    assert engine.turn_receipts == []

    engine.advance(50)  # now starved for 50 ms -> stall_timeout
    turn = engine.turn_receipts[-1]
    terminal_seg = [r for r in engine.segment_receipts if r.terminal]
    print(
        f"停滞超时: state={turn.state} error_code={turn.error_code} "
        f"segment_state={terminal_seg[-1].state} received={terminal_seg[-1].received_bytes}B "
        f"consumed={terminal_seg[-1].consumed_bytes}B sink_pending={sink.pending_bytes()} "
        f"stops={sim.stops}"
    )
    assert turn.state == "failed" and turn.error_code == "stall_timeout"
    assert terminal_seg[-1].state == "failed"
    assert terminal_seg[-1].consumed_bytes == len(pcm)
    assert sink.pending_bytes() == 0
    assert engine.diagnostics().active is False
    assert engine.current_mouth == 0.0
    assert engine.lipsync_timeline[-1].kind == "reset"
    engine.close()
    print()


def main():
    print("U-AETHERIA V02 增量文本流与停滞回收离线演示（无网络、无真实播音、无凭据）")
    print(f"格式: PCM16LE mono {FMT.sample_rate}Hz；输出块 10ms；传输: SimulatedTransport")
    print()
    section_incremental_stream()
    section_first_audio_timeout_recovery()
    section_midstream_stall_after_drain()
    print("INCREMENTAL DEMO OK")


if __name__ == "__main__":
    main()
