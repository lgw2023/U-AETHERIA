import Foundation

struct Acting {
  var body = Driver()
  var face = Mixer()
  var id = 1
  var energy = 0.0
  var slot = 1
  var elapsed = 0.0
  var scene = Reading.daily
  var offset = SIMD2<Float>.zero
  var pose = Pose()
  var affect = Affect()

  mutating func step(_ next: Reading, _ value: Int, _ phone: Int?, _ volume: Double, _ dt: Double) {
    elapsed += dt
    let t = elapsed
    let target = next == .hold ? value : 1
    if target != id || scene != next {
      id = target
      if id == 6 {
        face.select(.E06)
      } else if id == 1 {
        face.select(nil)
      } else {
        face.painted(id)
      }
    }
    scene = next
    face.advance(dt)
    pose = body.step(t, Signal(state: .idle, gaze: nil), reduce: false)
    pose.shoulders = 0.23 * sin(1.36 * t - 0.14)
    pose.breath *= 0.78
    affect = face.current
    if scene == .open {
      let line = t / 2.25
      let phase = line - floor(line)
      let s = phase < 0.88 ? phase / 0.88 : (1 - phase) / 0.12
      let sweep = s * 0.68 + (floor(7 * s) + min(1, (7 * s - floor(7 * s)) * 4)) * 0.32 / 7
      affect = Affect(lids: 0.22)
      affect.trackedGaze = SIMD2(
        (sweep - 0.5) * 1.32, 0.59 + 0.04 * floor(line).truncatingRemainder(dividingBy: 7))
    }
    let speaking = scene == .hold && volume.isFinite && volume > 0
    if speaking { slot = phone.flatMap { Painted.speech.indices.contains($0) ? $0 : nil } ?? 1 }
    energy += ((speaking ? min(1, volume) : 0) - energy) * (1 - exp(-dt * (speaking ? 35 : 22)))
    if energy < 0.003 || scene != .hold { energy = 0 }
    pose.mouth = energy
    if energy > 0 { affect.phoneme = slot }
    offset = Self.shift(pose.breath, sin(t * 2.47), sin(t * 1.61))
  }

  static func shift(_ breath: Double, _ sway: Double, _ lateral: Double) -> SIMD2<Float> {
    SIMD2(Float(lateral * 1.2), Float(-4.5 * breath + 1.5 * sway))
  }
}
