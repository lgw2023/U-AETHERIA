import Foundation

struct Acting {
  private var body = Driver()
  private var face = Mixer()
  private var id = 1
  private var slot = 1
  private var fatigue = 0.0
  private var sleepy = 0, nextRest = 12000
  var reader = Reader()
  var pose = Pose()
  var affect = Affect()
  var cue = Cue()
  var energy = 0.0
  var elapsed: Double { Double(reader.ticks) / 120 }

  mutating func step(loaded: Bool = true, reduced: Bool = false) {
    reader.step(loaded: loaded, blink: pose.blink)
    let t = elapsed
    let target = reader.saved == nil || reader.action == .seek ? 1 : reader.expression
    if target != id {
      id = target
      if id == 6 {
        face.select(.E06)
      } else if id == 1 {
        face.select(nil)
      } else {
        face.painted(id)
      }
    }
    face.advance(1 / 120)
    pose = body.step(t, Signal(state: .idle, gaze: nil), reduce: reduced)
    cue = reader.cue
    let reading = Double(cue.lift) * (1 - reader.looking)
    if !reader.active && reader.wantsBook && reader.cursor.point == 7 && reader.cursor.line < 8
      && reader.ticks >= nextRest
    {
      sleepy = 110
      nextRest = reader.ticks + 10800 + Int(reader.cursor.seed % 7201)
    }
    if reader.active { sleepy = 0 }
    let nod = sleepy > 0 ? sin(Double(sleepy) * Double.pi / 110) : 0
    if sleepy > 0 {
      sleepy -= 1
      let blink = Double(min(abs(sleepy - 78), abs(sleepy - 36)))
      pose.blink = max(pose.blink, 1 - ease(blink / 13))
    }
    fatigue += (nod * 0.18 - fatigue) * 0.12
    pose.nod = 0.25 * Double(cue.lift) * (1 - reader.head) + fatigue
    pose.shoulders = 0.23 * sin(1.36 * t - 0.14) - 0.07 * reader.shoulders
    pose.breath *= 0.78
    pose.locks = pose.hair * 0.27
    pose.ribbon = pose.pendant * 0.67
    affect = face.current
    if reading > 0 {
      let turn = reader.turn
      let lead = ease(turn / 70) * (1 - ease((turn - 740) / 240))
      let guide = SIMD2(0.64 - 1.15 * ease((turn - 360) / 435), 0.42)
      let gaze = reader.cursor.gaze * (1 - lead) + guide * lead
      affect.trackedGaze = gaze * reading
      affect.lids = 0.22 * reading
      if fatigue > 0.001 && affect.plate == 0 {
        affect.plate = 12
        affect.amount = fatigue
      }
    }
    // Cache by actual face inputs. Driver jitter is not another gaze source.
    if affect.trackedGaze != nil || affect.plate > 0 {
      pose.x = 0
      pose.y = 0
    }
    let speaking = reader.volume > 0
    if speaking { slot = reader.phone ?? 1 }
    energy += (reader.volume - energy) * (speaking ? 0.253 : 0.167)
    if energy < 0.003 { energy = 0 }
    pose.mouth = energy
    if energy > 0 { affect.phoneme = slot }
    cue.shift = Self.shift(pose.breath, sin(t * 2.47), sin(t * 1.61))
    if reduced {
      pose = Pose(mouth: energy)
      cue.shift = .zero
    }
  }
  static func shift(_ breath: Double, _ sway: Double, _ lateral: Double) -> SIMD2<Float> {
    SIMD2(Float(lateral * 1.2), Float(-4.5 * breath + 1.5 * sway))
  }
}

// The movie and interactive auto-demo run this identical event score.
enum Program {
  static let length = 48 * 120
  static func demo(_ tick: Int, _ r: inout Reader) {
    switch tick {
    case 120: r.receive(.read)
    case 720, 1680: r.receive(.turn)
    case 1080: r.receive(.undo)
    case 3000: r.receive(.call(8))
    case 3090: r.receive(.expression(5))
    case 4080: r.receive(.expression(2))
    case 4300: r.receive(.end(r.token))
    case 5550: r.receive(.leave)
    default: break
    }
    speech(tick - 3760, &r)
  }
  static func speech(_ t: Int, _ r: inout Reader) {
    if (0..<432).contains(t) {
      r.receive(.voice(t / 48, 0.82 + 0.17 * sin(Double(t) * 0.13)))
    } else if t == 432 {
      r.receive(.voice(nil, 0))
    }
  }
  static func stress(_ tick: Int, _ r: inout Reader) {
    if tick == 0 { r.receive(.read) }
    let time = tick - 240
    // Allow the full seek, lowering of the book and a daily dwell before
    // the next request. Otherwise read cancels leave before the atlas retires.
    let period = 58 * 120
    guard time >= 0 && time < 28 * period else { return }
    let c = time % period
    let lap = time / period
    if c < 4 * 780 {
      switch c % 780 {
      case 0: r.receive(.turn)
      case 276: r.receive(.call(5))
      case 283: r.receive(.end(r.token))
      default: break
      }
    } else {
      let j = c - 3120
      if j == 0 { r.receive(.turn) }
      if j == (lap % 3 == 0 ? 380 : 660) { r.receive(.call(8)) }
      if j == 750 { r.receive(.expression(lap % 12 + 1)) }
      speech(j - 1670, &r)
      if j == 2105 { r.receive(.end(r.token)) }
      if lap % 2 == 1 && j == 2530 {
        r.receive(.call(5))
        r.receive(.end(r.token))
      }
      if j == 3130 { r.receive(.leave) }
      if j == 3550 { r.receive(.read) }
    }
  }
}
