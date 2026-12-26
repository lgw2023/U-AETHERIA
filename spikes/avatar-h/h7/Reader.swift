import Foundation

enum Reading: Int { case daily, open, hold, pinch, released }

// All times in 120 Hz ticks. The cursor itself is the continuation, including
// unspent fixation time and the generator state for its next fixation.
struct Bookmark: Equatable {
  var page = 1, line = 0, point = 0, ordinal = 0, remaining = 40, age = 0
  var seed: UInt64 = 0x728170
  var u = 0.0, origin = 0.0
  var revisiting = false
  var atEnd: Bool { line == 8 && point == 7 && remaining == 1 }
  var gaze: SIMD2<Double> {
    let t = ease(Double(age) / (point == 0 ? 18 : 10))
    return SIMD2((origin + (u - origin) * t - 0.5) * 1.32, 0.54 + 0.041 * Double(line))
  }
  mutating func advance() {
    if atEnd { return }
    age += 1
    remaining -= 1
    guard remaining == 0 else { return }
    seed = seed &* 6_364_136_223_846_793_005 &+ 1
    origin = gaze.x / 1.32 + 0.5
    ordinal += 1
    age = 0
    if !revisiting && (2...5).contains(point) && seed % 23 == 1 {
      revisiting = true
      u = Double(point - 1) / 7
      remaining = 39 + Int(seed % 19)
      return
    }
    if !revisiting { point += 1 }
    revisiting = false
    if point == 8 {
      point = 0
      line += 1
    }
    u = Double(point) / 7
    remaining = point == 7 ? 62 + Int(seed % 39) : 28 + Int(seed % 21) + (point == 4 ? 11 : 0)
  }
}

func ease(_ value: Double) -> Double {
  let t = max(0, min(1, value))
  return t * t * (3 - 2 * t)
}

enum Request {
  case read, leave, turn, undo, closeAfterPage, park, resume, reinterruptAtOpen, abandon
  case call(Int)
  case end(Int)
  case voice(Int?, Double)
  case expression(Int)
}

struct Cue {
  var shift = SIMD2<Float>.zero
  var flags = SIMD2<Float>.zero
  var lift: Float = 1, fold: Float = 0, leaf: Float = 0, reserved: Float = 0
}

struct Reader {
  static let release = 617.738
  enum Action { case read, turn, brake, land, wait, close, answer, reopen, seek }
  // A focus session owns page timing, including pauses while composing.
  var automaticPages = true
  private(set) var cursor = Bookmark()
  private(set) var saved: Bookmark?
  private(set) var action = Action.read
  private(set) var token = 0, serial = 0, committed = 0, restores = 0, reversals = 0, calls = 0
  private(set) var turn = 0.0, fold = 0.0, entry = 0
  private var velocity = 1.0, reverseRate = 0.0, openingRate = 1.0
  private var gazeAge = 0, quiet = 0, seek = 0, opened = 0
  private(set) var interaction = false, wantsBook = false
  private(set) var expression = 5, phone: Int?, volume = 0.0
  private(set) var markErrors = 0, ticks = 0, lastDrop = 0
  private(set) var closeAfterPage = false
  private var exitPending = false
  var active: Bool { interaction || saved != nil || action != .read || (entry > 0 && entry < 156) }
  var needPages: Bool { wantsBook || entry > 0 }
  var hasBookmark: Bool { saved != nil }
  var canCloseBook: Bool {
    wantsBook && entry == 156 && !exitPending && (saved == nil || action == .reopen || action == .seek)
  }
  var canCloseAfterPage: Bool {
    wantsBook && entry == 156 && action == .read && saved == nil && !exitPending
  }
  var canReopenBook: Bool {
    saved != nil && (mode == .hold || (!wantsBook && interaction && action == .answer))
  }
  var looking: Double {
    if action == .seek { return 1 - ease(Double(seek) / 73) }
    return saved == nil ? 0 : ease(Double(gazeAge) / 25)
  }
  var head: Double {
    if action == .seek { return 1 - ease(Double(seek - 19) / 60) }
    return saved == nil ? 0 : ease(Double(gazeAge - 16) / 50)
  }
  var shoulders: Double {
    if action == .seek { return 1 - ease(Double(seek - 36) / 84) }
    return saved == nil ? 0 : ease(Double(gazeAge - 35) / 72)
  }
  var mode: Reading {
    if entry == 0 { return .daily }
    if fold == 660 { return .hold }
    if turn >= Self.release { return .released }
    if turn >= 259 { return .pinch }
    return .open
  }
  var cue: Cue {
    Cue(lift: Float(ease(Double(entry) / 156)), fold: Float(fold / 660), leaf: Float(turn / 120))
  }

  mutating func receive(_ input: Request) {
    switch input {
    case .read:
      wantsBook = true
      exitPending = false
    case .leave:
      closeAfterPage = false
      exitPending = true
      interaction = false
      quiet = 0
      volume = 0
      if action == .turn { stopPage() }
    case .turn:
      if action == .read && saved == nil && entry == 156 && !exitPending {
        closeAfterPage = false
        startPage()
      }
    case .undo:
      if action == .turn { stopPage() }
    case .closeAfterPage:
      if canCloseAfterPage { closeAfterPage.toggle() }
    case .park:
      guard saved != nil else { return }
      wantsBook = false
      exitPending = false
      closeAfterPage = false
      entry = 0
      turn = 0
      fold = 660
      interaction = true
      quiet = 0
      phone = nil
      volume = 0
      action = .answer
    case .resume:
      guard saved != nil else { return }
      wantsBook = true
      exitPending = false
      closeAfterPage = false
      entry = 156
      turn = 0
      fold = 0
      interaction = false
      quiet = 0
      phone = nil
      volume = 0
      seek = 0
      action = .seek
    case .reinterruptAtOpen:
      guard saved != nil else { return }
      wantsBook = true
      exitPending = false
      closeAfterPage = false
      entry = 156
      turn = 0
      fold = 0
      gazeAge = 0
      interaction = true
      quiet = 0
      action = .wait
    case .abandon:
      closeAfterPage = false
      saved = nil
      interaction = false
      quiet = 0
      phone = nil
      volume = 0
      fold = 0
      seek = 0
      opened = 0
      gazeAge = 0
      if action != .turn && action != .brake && action != .land {
        action = .read
      }
      if wantsBook {
        exitPending = true
        if action == .turn { stopPage() }
      }
    case .call(let id):
      let parked = !wantsBook && saved != nil && action == .answer
      if !parked {
        wantsBook = true
        exitPending = false
      }
      closeAfterPage = false
      if saved == nil {
        saved = cursor
        gazeAge = 0
      }
      if action == .seek {
        gazeAge = Int(looking * 25)
        action = .wait
      }
      token += 1
      calls += 1
      interaction = true
      quiet = 0
      expression = min(12, max(1, id))
      if action == .turn { stopPage() }
      if action == .read { action = .wait }
    case .end(let id):
      guard id == token && interaction else { return }
      interaction = false
      quiet = 288
      phone = nil
      volume = 0
    case .voice(let slot, let energy):
      if energy.isFinite && energy > 0 {
        if !interaction { receive(.call(5)) }
        volume = min(1, energy)
        phone = slot.flatMap { (0..<9).contains($0) ? $0 : nil }
      } else {
        volume = 0
        phone = nil
      }
    case .expression(let id):
      if !interaction { receive(.call(id)) }
      expression = min(12, max(1, id))
    }
  }

  private mutating func startPage() {
    serial += 1
    action = .turn
    velocity = 1
    turn = 0
  }
  private mutating func stopPage() {
    // Even the final pre-release sample can be recalled. Shorten the
    // braking ramp inside the remaining distance, never cross the latch.
    if turn >= Self.release {
      action = .land
      return
    }
    action = .brake
    reverseRate = min(1, (Self.release - turn) / 8)
    reversals += 1
  }
  private mutating func settle() {
    turn = 0
    action = saved == nil ? .read : .wait
    if saved == nil && cursor.atEnd && !exitPending {
      action = .seek
      seek = 0
    }
  }
  mutating func step(loaded: Bool, blink: Double) {
    ticks += 1
    if exitPending && action == .read {
      wantsBook = false
      exitPending = false
    }
    if !wantsBook {
      entry = max(0, entry - 1)
      return
    }
    if saved != nil { gazeAge += 1 }
    if quiet > 0 { quiet -= 1 }
    guard loaded else { return }
    if entry < 156 {
      entry += 1
      return
    }
    switch action {
    case .read:
      if blink < 0.36 {
        if cursor.atEnd && closeAfterPage {
          closeAfterPage = false
          saved = cursor
          gazeAge = 84
          token += 1
          calls += 1
          interaction = true
          quiet = 0
          action = .close
        } else if cursor.atEnd && automaticPages {
          startPage()
        } else {
          cursor.advance()
        }
      }
    case .brake:
      velocity = min(velocity, reverseRate) - 1.0 / 16
      velocity = max(-1.35, velocity)
      turn = max(0, turn + velocity)
      if turn == 0 { settle() }
    case .turn, .land:
      turn += 1
      if turn >= 980 && lastDrop != serial {
        lastDrop = serial
        committed += 1
        cursor = Bookmark(page: cursor.page + 1, ordinal: cursor.ordinal + 1, seed: cursor.seed)
        if saved != nil { saved = cursor }
      }
      if turn >= 996 { settle() }
    case .wait:
      if interaction && gazeAge >= 84 { action = .close }
      if !interaction && quiet == 0 {
        seek = 0
        action = .seek
      }
    case .close:
      fold = min(660, fold + 1)
      if fold == 660 { action = .answer }
    case .answer:
      if !interaction && quiet == 0 {
        opened = 0
        openingRate = 1
        action = .reopen
      }
    case .reopen:
      opened += 1
      let target = interaction && opened <= 198 ? 0.68 : 1.0
      openingRate += min(1.0 / 24, max(-1.0 / 24, target - openingRate))
      fold = max(0, fold - openingRate)
      if fold == 0 {
        seek = 0
        action = interaction || quiet > 0 ? .wait : .seek
      }
    case .seek:
      seek += 1
      if seek >= 154 && blink < 0.25 {
        if let saved {
          if cursor != saved { markErrors += 1 }
          cursor = saved
          restores += 1
        }
        saved = nil
        action = .read
      }
    }
  }
}
