import Foundation

struct Head: Equatable {
  var yaw = 0.0, pitch = 0.0, swing = 0.0, lag = 0.0
  var active: Bool { self != Head() }
  init(_ x: Double = 0, _ y: Double = 0) {
    yaw = x.isFinite ? max(-12,min(12,x)) : 0
    pitch = y.isFinite ? max(-4,min(2.5,y)) : 0
  }
}

// One step per H7 tick. Only reads the reader and writes transient face inputs.
struct Tracking {
  private(set) var head = Head()
  private var velocity = SIMD2<Double>.zero, eye = SIMD2<Double>.zero
  private var torque = 0.0
  private var trail = Array(repeating:SIMD2<Double>.zero,count:16)
  private var index = 0
  mutating func step(_ a: inout Acting, pointer: SIMD2<Double>?, demo: Bool, reduced: Bool) {
    if reduced { self = Tracking(); return }
    let r = a.reader
    let follow = Double(a.cue.lift)
    let target = pointer ?? (demo ? SIMD2(sin(a.elapsed*1.19)*1.22,cos(a.elapsed*0.88)*0.86) : .zero)
    let v = SIMD2(max(-1,min(1,target.x)),max(-1,min(1,target.y)))
    eye += (v-eye)*0.22
    let old = trail[index]
    trail[index] = v
    index = (index+1)%trail.count
    let speaking = r.saved != nil
    let look = (1-follow)+follow*r.head
    let x = pointer == nil && speaking && !demo ? (r.token%2 == 0 ? -0.8 : 0.8) : old.x
    let goal = SIMD2(12*x*look, (old.y*3 + (speaking ? 1.3 : 0))*look-3.4*(1-look))
    if (pointer != nil || demo) && (!speaking || r.looking > 0) {
      let attention = (1-follow)+follow*r.looking
      let gaze = SIMD2(eye.x-head.yaw/19,-eye.y+head.pitch/6)
      if attention > 0 && (pointer != nil || a.affect.plate != 9) {
        a.affect.trackedGaze = (a.affect.trackedGaze ?? .zero)+gaze*attention
      }
    }
    let acceleration = (goal-SIMD2(head.yaw,head.pitch))*280-velocity*32
    velocity += acceleration/120
    var next = Head(head.yaw+velocity.x/120,head.pitch+velocity.y/120)
    let dt = 1.0/120
    torque += dt*(-83*sin(head.swing)-7.8*torque-0.0016*acceleration.x)
    next.swing = max(-0.095,min(0.095,head.swing+torque*dt))
    next.lag = head.lag+(-velocity.x*0.029-head.lag)*0.14
    if goal == .zero && abs(next.yaw)+abs(next.pitch)+abs(next.lag)+abs(next.swing)
      + abs(velocity.x)+abs(velocity.y)+abs(torque) < 0.0001 {
      next = Head()
      torque = 0
      velocity = .zero
    }
    head = next
  }
}
