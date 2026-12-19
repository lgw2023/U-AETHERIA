import Foundation

enum Intent: String, CaseIterable {
    case idle, listening, thinking, speaking, invite, touch

    static func demo(_ seconds: Double) -> Intent {
        allCases[Int(seconds / 3) % allCases.count]
    }
}

struct Signal {
    let state: Intent
    let gaze: SIMD2<Double>?
    var speechEnergy: Double? = nil
    var contact = false

    static func demo(_ t: Double) -> Signal {
        Signal(state: .demo(t), gaze: SIMD2(sin(t * 1.6), cos(t * 1.1)) * 0.8)
    }

    static func pointer(_ x: Double, _ y: Double) -> SIMD2<Double>? {
        guard x.isFinite, y.isFinite, abs(x) <= 1, abs(y) <= 1 else { return nil }
        return SIMD2(x, y)
    }
}

struct Spring {
    var value = 0.0
    var velocity = 0.0

    mutating func advance(target: Double, omega: Double, damping: Double, dt: Double) {
        let count = max(1, Int(ceil(dt * 120)))
        let h = dt / Double(count)
        for _ in 0..<count {
            let force = omega * omega * (target - value) - 2 * damping * omega * velocity
            velocity += force * h
            value += velocity * h
        }
    }
}

struct Pose: Codable, Equatable {
    var x = 0.0, y = 0.0, brow = 0.0, blink = 0.0, mouth = 0.0
    var breath = 0.0, head = 0.0, hair = 0.0, pendant = 0.0
    var shoulders = 0.0, nod = 0.0, smile = 0.0, rear = 0.0, locks = 0.0, ribbon = 0.0

    var uniforms: [SIMD4<Float>] {
        [SIMD4(Float(x), Float(y), Float(brow), Float(blink)),
         SIMD4(Float(mouth), Float(breath), Float(head), Float(hair)),
         SIMD4(Float(pendant), 0, 0, 0)]
    }
}

struct Driver {
    private(set) var pose = Pose()
    private var hair = Spring(), pendant = Spring()
    private var last: Double?
    private var time = 0.0
    private var age = 0.0
    private var current: Intent = .idle
    private var reduced = false

    mutating func step(_ now: Double, _ signal: Signal, reduce: Bool) -> Pose {
        guard now.isFinite, now >= (last ?? 0) else { return pose }
        let gap = now - (last ?? now)
        last = now
        if gap > 0.25 || reduce || reduced {
            time = 0
            age = 0
            hair = Spring()
            pendant = Spring()
            pose = Pose()
        }
        let dt = gap > 0.25 || reduced ? 0 : gap
        reduced = reduce
        if signal.state != current {
            current = signal.state
            age = 0
        }
        var brow: Double
        switch current {
        case .idle: brow = 0
        case .listening: brow = 0.38
        case .thinking: brow = -0.55
        case .speaking: brow = 0.2
        case .invite: brow = 0.86
        case .touch: brow = 0.62
        }
        if reduce {
            pose.brow = brow
            return pose
        }
        age += dt
        time += dt
        let point = signal.gaze.flatMap { Signal.pointer($0.x, $0.y) }
        let goal = point ?? (current == .thinking && age < 1.6 ? SIMD2(-0.55, -0.45) : .zero)
        let follow = 1 - exp(-dt * 12)
        pose.x += (goal.x - pose.x) * follow
        pose.y += (goal.y - pose.y) * follow
        pose.breath = sin(time * 1.36)
        let phase = time.truncatingRemainder(dividingBy: 5.3) - 2.1
        pose.blink = min(1, max(0, min(phase / 0.085, (0.22 - phase) / 0.10)))
        let speech = current == .speaking ? 0.55 + 0.29 * sin(age * 19) + 0.15 * sin(age * 31) : 0
        pose.mouth = current == .speaking ? pose.mouth + (speech - pose.mouth) * (1 - exp(-dt * 27)) : 0
        brow += 0.11 * pose.mouth - 0.14 * pose.y
        pose.brow += (brow - pose.brow) * follow
        let tilt = current == .touch ? 0.09 * exp(-age * 2) :
                   current == .invite ? -0.058 * exp(-age) : 0
        let old = pose.head
        pose.head += (tilt + 0.035 * pose.x + pose.breath * 0.009 - pose.head) * follow
        let speed = dt > 0 ? (pose.head - old) / dt : 0
        hair.advance(target: 0.024 * sin(time * 2.1) - 0.12 * speed, omega: 10, damping: 0.54, dt: dt)
        pendant.advance(target: -pose.head - 0.2 * speed + 0.55 * hair.value,
                        omega: 14, damping: 0.37, dt: dt)
        pose.hair = max(-0.11, min(0.11, hair.value))
        pose.pendant = max(-0.24, min(0.24, pendant.value))
        return pose
    }
}

func simulate(seconds: Double, fixed: Intent?, reduce: Bool) throws {
    var driver = Driver()
    let encoder = JSONEncoder()
    encoder.outputFormatting = .sortedKeys
    struct Sample: Encodable {
        let seconds: Double
        let state: String
        let pose: Pose
    }
    for frame in 0...Int(seconds * 30) {
        let t = Double(frame) / 30
        let input = fixed.map { Signal(state: $0, gaze: nil) } ?? Signal.demo(t)
        let pose = driver.step(t, input, reduce: reduce)
        let item = Sample(seconds: t, state: input.state.rawValue, pose: pose)
        print(String(decoding: try encoder.encode(item), as: UTF8.self))
    }
}
