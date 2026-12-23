import Foundation

#if !NATIVE_SCENES
private func ease(_ x: Double) -> Double {
    let u = max(0, min(1, x))
    return u*u*(3-2*u)
}
#endif

private struct Rhythm {
    var seed: UInt64
    mutating func random() -> Double {
        seed = seed &* 6364136223846793005 &+ 1442695040888963407
        return Double(seed >> 11) / 9007199254740992
    }
    static func breath(_ phase: Double) -> Double {
        let u = phase - floor(phase)
        return u < 0.366 ? ease(u/0.366) : 1 - ease((u-0.405)/0.595)
    }
}

extension Signal {
    // A value supplied by H4 replaces the offline envelope, including explicit silence.
    static func syllables(_ age: Double) -> Double {
        let t = age.truncatingRemainder(dividingBy: 3.42)
        let beats = [(0.14,0.68), (0.37,0.93), (0.63,0.47), (0.86,0.72), (1.12,0.38),
                     (1.72,0.84), (2.01,0.56), (2.23,0.98), (2.53,0.63), (2.77,0.32)]
        return beats.reduce(0) { result, beat in
            let offset = t - beat.0
            return max(result,beat.1 * ease(1-abs(offset)/(offset < 0 ? 0.12 : 0.175)))
        }
    }
}

private struct Blink {
    var start = -10.0, next = 0.0, depth = 1.0
    var pair = false, pendingTouch = false
    var count = 0, doubles = 0

    mutating func sample(_ now: Double, _ random: inout Rhythm, touch: Bool, turn: Bool) -> Double {
        if touch {
            // Finish an in-flight close. Never reverse an opening eyelid mid-stroke.
            if now-start < 0.08 {
                depth = 1
                pair = false
            } else { pendingTouch = true }
        }
        let respond = pendingTouch && now-start >= (pair ? 0.65 : 0.32)
        if respond || (!pendingTouch && now-start > 0.6 && turn && random.random() < 0.33) {
            pendingTouch = false
            start = now
            next = now + 2.4 + random.random()*3
            depth = respond ? 1 : 0.50
            pair = false
        } else if now >= next {
            start = now
            next = now + 2.5 + random.random()*3.8
            depth = 1
            pair = random.random() < 0.125
            count += 1
            if pair { doubles += 1 }
        }
        let t = now-start
        func wave(_ age: Double) -> Double {
            ease(age/0.080)*(1-ease((age-0.110)/0.145))
        }
        return wave(t)*depth + (pair ? 0.73*wave((t-0.354)*1.13) : 0)
    }
}

// Signed preview only. H0's deterministic fixture and its original timing remain isolated.
struct Life {
    private var random: Rhythm
    private var blink = Blink()
    private var tuft = Spring(), rear = Spring(), locks = Spring(), plaque = Spring(), ribbon = Spring()
    private var last: Double?, current: Intent?
    private var age = 0.0, time = 0.0, phase = 0.0
    private var point: SIMD2<Double>?, changed = 0.0
    private var nextGlance = 4.3, glance = SIMD2<Double>.zero
    private var history = [(Double,SIMD2<Double>)]()
    private var delayed = SIMD2<Double>.zero
    private(set) var pose = Pose()
    private(set) var speechEnergy = 0.0
    var blinkCounts: (Int,Int) { (blink.count,blink.doubles) }

    // Wake before onset and stay at full cadence through the second opening.
    // Wake before a scheduled blink even if neutral frames are coalesced.
    var untilBlink: Double { max(0, blink.next-time-0.04) }
    var blinkWindow: Bool {
        blink.next-time <= 0.075 || time-blink.start < (blink.pair ? 0.60 : 0.27) || blink.pendingTouch
    }

    init(seed: UInt64 = 817) {
        random = Rhythm(seed:seed)
        blink.next = 1.65 + 1.4*random.random()
    }

    mutating func step(_ now: Double, _ input: Signal, reduce: Bool) -> Pose {
        guard now.isFinite && now >= 0 && now > (last ?? -1) else { return pose }
        let dt = now - (last ?? now)
        if reduce || dt > 0.25 {
            self = Life(seed:random.seed)
            return pose
        }
        last = now
        let touch = input.contact || (current != input.state && input.state == .touch)
        if current != input.state || (input.contact && input.state == .touch) { age = 0; current = input.state }
        time += dt
        age += dt
        let gaze = input.gaze.flatMap { Signal.pointer($0.x,$0.y) }
        let delta = (gaze ?? .zero) - (point ?? .zero)
        let travel = delta.x*delta.x + delta.y*delta.y
        if travel > 0.0004 || (point == nil) != (gaze == nil) { changed = time; point = gaze }
        if time > nextGlance + 0.72 {
            nextGlance = time + 3.5 + random.random()*5
            glance = SIMD2(random.random()*0.52-0.26,random.random()*0.24-0.12)
        }
        let glanceAge = time-nextGlance
        let glanceWeight = ease(glanceAge/0.16)*(1-ease((glanceAge-0.4)/0.32))
        let attention = gaze == nil ? 0 : 1-ease((time-changed-2.1)/1.7)
        var goal = (gaze ?? .zero)*attention + glance*(glanceWeight*(1-attention))
        var brow = 0.06, smile = 0.085, tilt = 0.0
        let react = ease(age/0.20)*(1-ease((age-0.24)/0.73))
        switch input.state {
        case .idle: break
        case .listening:
            brow = 0.76 + 0.14*react
            tilt = 0.019 + 0.004*react
        case .thinking:
            brow = -0.78
            tilt = -0.019
            let look = ease(age/0.17)*(1-ease((age-1.28)/0.80))
            goal += (SIMD2(0.77,-0.64)-goal)*look
            smile = 0
        case .speaking: brow = 0.15; smile = 0
        case .invite:
            smile = 0.76
            brow = 0.38
            tilt = -0.012
            goal *= 1-ease(age/0.36)*(1-ease((age-1.1)/0.65))
        case .touch:
            tilt = 0.030*react
            brow += 0.61*react
            smile += 0.72*react
        }
        let energy = input.speechEnergy ?? Signal.syllables(age)
        speechEnergy = input.state == .speaking && energy.isFinite ? max(0,min(1,energy)) : 0
        func follow(_ a: Double, _ b: Double, _ rate: Double) -> Double { a+(b-a)*(1-exp(-dt*rate)) }
        pose.mouth = input.state == .speaking ? follow(pose.mouth,speechEnergy,24) : 0
        pose.smile = follow(pose.smile,smile,9)
        pose.brow = follow(pose.brow,brow+0.30*pose.mouth-0.08*goal.y,10)
        pose.x = follow(pose.x,goal.x,16)
        pose.y = follow(pose.y,goal.y+0.048*pose.mouth,16)
        pose.blink = blink.sample(time,&random,touch:touch,turn:gaze != nil && travel > 1.20)
        phase += dt/(4.45 + 0.34*sin(time*0.23) + 0.17*sin(time*0.49))
        pose.breath = Rhythm.breath(phase)*(0.92+0.08*sin(time*0.31))
        pose.shoulders = follow(pose.shoulders,pose.breath,9)
        history.append((time,SIMD2(pose.x,pose.y)))
        while let item = history.first, time-item.0 >= 0.104 {
            delayed = item.1
            history.removeFirst()
        }
        let old = pose.head
        pose.head = follow(old,tilt + 0.016*delayed.x,8)
        pose.nod = follow(pose.nod,0.48*delayed.y + 0.51*pose.mouth + (input.state == .listening ? 0.34 : 0),11)
        let velocity = dt > 0 ? (pose.head-old)/dt : 0
        if touch {
            tuft.velocity += 1.04
            locks.velocity -= 0.34
            rear.velocity -= 0.21
            plaque.velocity -= 1.09
            ribbon.velocity += 0.81
        }
        let breeze = 0.007*sin(time*2.3) + 0.004*sin(time*3.7)
        tuft.advance(target:breeze-0.19*velocity,omega:19,damping:0.32,dt:dt)
        locks.advance(target:breeze*0.42-0.11*velocity,omega:10,damping:0.64,dt:dt)
        rear.advance(target:breeze*0.28-0.07*velocity,omega:7,damping:0.74,dt:dt)
        plaque.advance(target:-pose.head-0.26*velocity,omega:12,damping:0.25,dt:dt)
        ribbon.advance(target:-pose.head-0.19*velocity,omega:8,damping:0.44,dt:dt)
        pose.hair = tuft.value
        pose.locks = locks.value
        pose.rear = rear.value
        pose.pendant = plaque.value
        pose.ribbon = ribbon.value
        return pose
    }
}

func simulateLife(seconds: Double, fixed: Intent?, reduce: Bool) throws {
    struct Sample: Encodable {
        let seconds: Double
        let state: String
        let speechEnergy: Double
        let pose: Pose
    }
    var life = Life()
    let encoder = JSONEncoder()
    encoder.outputFormatting = .sortedKeys
    for frame in 0...Int(seconds*60) {
        let t = Double(frame)/60
        let signal = fixed.map { Signal(state:$0,gaze:nil) } ?? Signal.demo(t)
        let p = life.step(t,signal,reduce:reduce)
        let item = Sample(seconds:t,state:signal.state.rawValue,speechEnergy:life.speechEnergy,pose:p)
        print(String(decoding:try encoder.encode(item),as:UTF8.self))
    }
}
