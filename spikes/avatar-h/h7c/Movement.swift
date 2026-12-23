import Foundation

enum Destination: Int { case stand, balance, sit, read, rest }

struct Movement {
  var goal = Destination.stand
  private(set) var squat = 0, rest = 0
  private var speed = 0, callUntil = 0, pendingTurn = false
  private(set) var book = 0.0, page = 0.0, head = Head()
  var standing: Bool { squat == 0 }
  var quiet: Bool {
    (squat == endpoint && (rest == 0 || rest == 144)) && page == 0 && callUntil == 0
      && (book == 1 || book == 0)
  }
  private var endpoint: Int { goal == .stand ? 0 : goal == .balance ? 90 : 180 }
  var contact: Double { ease(Double(rest-80)/64) }
  var armDrop: Double { ease(Double(144-rest)/84) }
  var uniforms: [SIMD4<Float>] {
    [SIMD4(Float(ease(Double(squat)/180)), Float(book),Float(ease(Double(rest)/144)),Float(page)),
     SIMD4(Float(contact),Float(ease(Double(rest-32)/48)),Float(armDrop),0)]
  }

  mutating func command(_ tag: Int,_ r: inout Reader) {
    if let target = Destination(rawValue:tag-10) {
      goal = target
      pendingTurn = false
      if target != .read {
        if r.needPages { r.receive(.leave) }
        callUntil = 0
      }
    } else if tag == 15 {
      goal = .read
      pendingTurn = true
    } else if tag == 16 {
      pendingTurn = false
      r.receive(.undo)
    } else if tag == 17 {
      pendingTurn = false
      if goal == .read && r.needPages {
        r.receive(.call(5))
        callUntil = r.ticks + 1190
      } else {
        goal = .sit
      }
    } else if tag == 18 && r.interaction {
      r.receive(.end(r.token))
      callUntil = 0
    }
  }

  // Two 120 Hz substeps per movie frame, including the full H7 close/reopen.
  static let length = 6600
  mutating func demo(_ t: Int,_ r: inout Reader) {
    switch t {
    case 120: command(12,&r)
    case 470: command(13,&r)
    case 920,2070: command(15,&r)
    case 2400: command(16,&r)
    case 2820: command(17,&r)
    case 5480: command(14,&r)
    case 6020: command(10,&r)
    default: break
    }
    Program.speech(t-3565,&r)
  }

  mutating func advance(_ r: inout Reader) {
    if callUntil > 0 && r.ticks >= callUntil { command(18,&r) }
    if goal != .read && r.needPages && r.action == .read && r.wantsBook {
      r.receive(.leave)
    }
    if !r.needPages {
      let canRest = goal == .rest && squat == 180
      rest = min(144,max(0,rest + (canRest ? 1 : -1)))
      if rest == 0 {
        let delta = endpoint-squat
        // Reversing first brakes the weight transfer before crossing zero.
        let dir = delta.signum()
        speed += (dir*8-speed).signum()
        if delta == 0 { speed = 0 }
        squat = max(0,min(180,squat + (abs(speed)+4)/8*speed.signum()))
        if goal == .read && squat == 180 { r.receive(.read) }
      }
    }
    if pendingTurn && r.entry == 156 && r.action == .read && r.saved == nil {
      r.receive(.turn)
      pendingTurn = false
    }
  }

  mutating func resolve(_ a: inout Acting,_ free: Head) {
    let r = a.reader
    book = ease(Double(r.entry)/156)*(1-ease(r.fold/660))
    page = r.turn
    let lock = ease(Double(rest-32)/48)
    head = free
    head.yaw *= 1-lock; head.pitch = head.pitch*(1-lock)-lock*2
    head.swing *= 1-lock; head.lag *= 1-lock
    if lock > 0 {
      a.pose.head *= 1-lock
      a.pose.nod *= 1-lock
      a.pose.shoulders *= 1-lock
      a.pose.breath *= 1-lock
      let glance = pow(max(0,cos(a.elapsed*1.44)),10)
      a.affect.lids = max(a.affect.lids,lock*(0.93-0.49*glance))
      a.affect.trackedGaze = SIMD2(0.38*glance,0.36)
    }
  }

  // Direct pose probes should display the selected key on the very first drawable.
  mutating func previewPose() { book = goal == .read ? 1 : 0; page = 0 }

  // Stress mode traverses every destination on the same rig without a new reader.
  mutating func sample(_ pose: Destination,_ r: inout Reader) {
    goal = pose
    squat = pose == .stand ? 0 : pose == .balance ? 90 : 180
    rest = pose == .rest ? 144 : 0
    if pose == .read {
      r.receive(.read)
    } else if r.needPages { r.receive(.leave) }
  }
}

// The display clock owns the ramp. A single 60 → 12 Hz request can hold the
// previous drawable for 11 refreshes. Allow two pulses at each divisor of 60.
struct QuietRamp {
  private static let rates: [Float] = [60,30,30,20,20,15,15,12]
  private var index = 0

  mutating func next(quiet: Bool) -> Float {
    index = quiet ? min(index + 1, Self.rates.count - 1) : 0
    return Self.rates[index]
  }
}

// The same coordinate is sampled in reverse during a pre-release brake.
enum PageTime {
  static func location(_ t:Double) -> Double {
    if t<Reader.release { return max(0,t)*9/Reader.release }
    return min(12.999999,9+(t-Reader.release)*4/(996-Reader.release))
  }
}
