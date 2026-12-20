import Foundation

// Additional controls live outside the v1 manifest. Sides are the character's.
struct Affect: Equatable, Codable {
    var gazeX = 0.0, gazeY = 0.0
    var lids = 0.0, crescent = 0.0, squeeze = 0.0
    var left = 0.0, right = 0.0, inner = 0.0
    var corners = 0.0, blush = 0.0

    var plate = 0, amount = 0.0
    // nil uses the preset. A tracked center is a real override too.
    var trackedGaze: SIMD2<Double>?
    var phoneme = -1
    var muted = false

    func toward(_ goal: Affect, _ fraction: Double) -> Affect {
        if fraction >= 1 { return goal }
        let u = max(0, fraction)
        let t = u*u*(3-2*u)
        var next = self
        for key in [\Self.gazeX, \.gazeY, \.lids, \.crescent, \.squeeze,
                    \.left, \.right, \.inner, \.corners, \.blush] {
            next[keyPath:key] += (goal[keyPath:key] - self[keyPath:key])*t
        }
        // Cross through neutral when changing painted identities.
        if plate != 0 && goal.plate != 0 && plate != goal.plate {
            next.plate = t < 0.5 ? plate : goal.plate
            next.amount = t < 0.5 ? amount*(1-2*t) : goal.amount*(2*t-1)
        } else {
            next.plate = goal.plate == 0 ? plate : goal.plate
            next.amount = amount+(goal.amount-amount)*t
        }
        return next
    }
}

enum Emotion: String, CaseIterable {
    case E04, E02, E05, E06, E09, E07, E10, E11, E12

    var name: String {
        switch self {
        case .E04: return "闭眼浅笑"
        case .E02: return "温柔微笑"
        case .E05: return "温柔倾听"
        case .E06: return "抬眼思考"
        case .E09: return "害羞"
        case .E07: return "疑惑"
        case .E10: return "关切"
        case .E11: return "守望"
        case .E12: return "困倦"
        }
    }

    var target: Affect {
        switch self {
        case .E04: return Affect(lids:1, crescent:1, squeeze:0.9, left:0.18, right:0.18, corners:0.82)
        case .E02: return Affect(squeeze:0.82, left:0.25, right:0.25, corners:1)
        case .E05: return Affect(gazeX:0.35, gazeY:0.25, left:0.6, right:0.8, inner:0.3, corners:0.26)
        case .E06: return Affect(gazeX:-1, gazeY:-1, left:0.24, right:0.78, corners:-0.27)
        case .E09: return Affect(gazeX:0.95, gazeY:0.88, lids:0.28, squeeze:0.45,
                                 left:-0.28, right:-0.16, inner:0.64, corners:0.5, blush:1)
        case .E07: return Affect(gazeX:-0.33, gazeY:-0.15, squeeze:0.22, left:-0.65,
                                 right:1, inner:-0.3, corners:-0.66)
        case .E10: return Affect(gazeY:0.48, lids:0.16, squeeze:0.3, left:-0.56,
                                 right:-0.25, inner:1, corners:-0.95)
        case .E11: return Affect(gazeX:-0.65, lids:0.21, squeeze:0.35, left:-0.36,
                                 right:-0.36, inner:0.84, corners:0.69)
        case .E12: return Affect(gazeY:0.78, lids:0.67, left:-0.68, right:-0.68, corners:-0.2)
        }
    }
}

struct Mixer {
    private var from = Affect(), to = Affect()
    private var elapsed = 0.0, duration = 0.45
    private(set) var current = Affect()
    private(set) var speech = 0.0
    private var speaking = false

    mutating func select(_ emotion: Emotion?) {
        from = current
        to = emotion?.target ?? Affect()
        duration = emotion == nil ? 0.68 : 0.45
        elapsed = 0
    }

    mutating func painted(_ id: Int) {
        from = current
        to = Affect(gazeX:id == 9 ? 0.42:0,gazeY:id == 9 ? 0.38:0,
                    blush:id == 9 ? 1:0,plate:id,amount:1)
        duration = 0.45
        elapsed = 0
    }

    mutating func beginSpeech() { speaking = true }
    mutating func energy(_ value: Double) {
        if speaking { speech = value.isFinite ? min(1,max(0,value)) : 0 }
    }

    mutating func interrupt() {
        speaking = false
        speech = 0
        if current.plate != 0 { current.muted = true }
        select(nil)
    }

    mutating func advance(_ dt: Double) {
        guard dt.isFinite && dt > 0 else { return }
        elapsed += dt
        current = from.toward(to, elapsed/duration)
    }
}

// A deterministic 60 Hz score, also played by the desktop viewer.
struct Score {
    static let frames = 156
    static let titles = Emotion.allCases.map { $0.rawValue + "  " + $0.name } +
        ["微笑 × 自然眨眼", "说话 → 关切 → 打断"]
    static let extra = ["E01  中性","E03  开心露齿","E08  惊喜","露齿 × 打断","惊喜 × 打断"]
    private static let ids = [4,2,5,6,9,7,10,11,12,2,2,1,3,8,3,8]
    var mix = Mixer()
    var pose = Pose()

    mutating func step(_ scene: Int, _ frame: Int, painted: Bool = false) {
        if frame == 0 { self = Score() }
        mix.advance(1/60)
        if painted {
            let id = Self.ids[scene]
            if frame == 12 {
                if id == 6 { mix.select(.E06) }
                else if id != 1 { mix.painted(id) }
            }
            if scene == 10 || scene >= 14 {
                if frame == 40 { mix.beginSpeech() }
                if scene == 10 && frame == 52 { mix.painted(10) }
                if frame == 90 { mix.interrupt() }
                mix.energy(0.76 + 0.22*cos(Double(frame-52)*0.32))
                pose.mouth = mix.speech
            } else if frame == 99 { mix.select(nil) }
            if scene == 9 {
                let age = Double(frame-62)/60
                func ease(_ x: Double) -> Double {
                    let t = min(1,max(0,x))
                    return t*t*(3-2*t)
                }
                pose.blink = ease(age/0.080)*(1-ease((age-0.110)/0.145))
            }
            return
        }
        if frame == 12 {
            mix.select(scene < 9 ? Emotion.allCases[scene] : .E02)
        }
        if scene == 10 {
            if frame == 40 { mix.beginSpeech() }
            if frame == 52 { mix.select(.E10) }
            if frame == 90 { mix.interrupt() }
            mix.energy(0.76 + 0.22*cos(Double(frame-52)*0.32))
            pose.mouth = mix.speech
        } else {
            if scene == 9 {
                let age = Double(frame-62)/60
                func ease(_ x: Double) -> Double {
                    let t = min(1,max(0,x))
                    return t*t*(3-2*t)
                }
                pose.blink = ease(age/0.080)*(1-ease((age-0.110)/0.145))
            }
            if frame == 99 { mix.select(nil) }
        }
    }
}
