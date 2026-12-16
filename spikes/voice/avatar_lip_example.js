"use strict";

// V08 example adapter for low-refresh (30/60 fps) avatar lip display.
// No browser, renderer, character asset, or external dependency is used.
// The fixture is a static resampled timeline: timeline:[{ms,value}] where ms
// is relative to playback start and value is normalized openness [0,1].
// Frame positions are absolute (frameIndex * 1000 / fps), never accumulated,
// so late frames cannot drift the clock. Stale/out-of-order frames are skipped.
// Interrupt/revoke/stop must call forceZero() immediately (never wait a frame).

function sampleAt(fixture, relativeMs) {
  const timeline = fixture && fixture.timeline;
  if (!Array.isArray(timeline) || timeline.length === 0) return 0;
  for (const bp of fixture.breakpoints || []) {
    if (relativeMs >= Number(bp.ms) - 1e-9) return 0;
  }
  if (relativeMs <= Number(timeline[0].ms)) return Number(timeline[0].value);
  const last = timeline[timeline.length - 1];
  if (relativeMs >= Number(last.ms)) return Number(last.value);
  let lo = 0;
  let hi = timeline.length - 1;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (Number(timeline[mid].ms) <= relativeMs) lo = mid;
    else hi = mid;
  }
  const a = timeline[lo];
  const b = timeline[hi];
  const t0 = Number(a.ms);
  const t1 = Number(b.ms);
  const v0 = Number(a.value);
  const v1 = Number(b.value);
  if (t1 <= t0) return Math.min(1, Math.max(0, v1));
  const f = (relativeMs - t0) / (t1 - t0);
  return Math.min(1, Math.max(0, v0 + (v1 - v0) * f));
}

function framePlaybackMs(frameIndex, fps) {
  if (!Number.isInteger(frameIndex) || frameIndex < 0) throw new Error("invalid_frame_index");
  if (fps !== 30 && fps !== 60) throw new Error("invalid_fps");
  return (frameIndex * 1000) / fps;
}

class AvatarLipFrameGate {
  constructor(fixture) {
    this.fixture = fixture;
    this.playbackId = fixture.playback_id;
    this.lastAppliedMs = -1;
    this.current = 0;
    this.staleSkipped = 0;
    this.forcedBreaks = [];
  }

  applyFrame(frameIndex, fps, playbackId = this.playbackId) {
    if (playbackId !== this.playbackId) {
      this.staleSkipped += 1;
      return { applied: false, reason: "playback_id_mismatch", value: this.current };
    }
    const ms = framePlaybackMs(frameIndex, fps);
    if (ms + 1e-9 < this.lastAppliedMs) {
      this.staleSkipped += 1;
      return { applied: false, reason: "stale_frame", value: this.current };
    }
    let value = sampleAt(this.fixture, ms);
    for (const b of this.forcedBreaks) {
      if (ms >= b - 1e-9) value = 0;
    }
    this.lastAppliedMs = ms;
    this.current = value;
    return { applied: true, reason: "ok", ms, value };
  }

  // Immediate breakpoint (interrupt/stop/cancel/fail/revoke/character switch).
  forceZero(atMs = null) {
    const ms = atMs === null ? Math.max(0, this.lastAppliedMs) : Number(atMs);
    this.forcedBreaks.push(ms);
    this.lastAppliedMs = Math.max(this.lastAppliedMs, ms);
    this.current = 0;
  }
}

module.exports = { sampleAt, framePlaybackMs, AvatarLipFrameGate };

if (require.main === module) {
  const fs = require("fs");
  const fixture = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
  const gate = new AvatarLipFrameGate(fixture);
  const fps = Number(process.argv[3] || fixture.fps || 30);
  const frames = [];
  for (let i = 0; i < 5; i += 1) frames.push(gate.applyFrame(i, fps));
  process.stdout.write(JSON.stringify({ fps, frames, playback_id: fixture.playback_id }) + "\n");
}
