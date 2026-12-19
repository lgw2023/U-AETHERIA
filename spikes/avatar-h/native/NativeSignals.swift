import Foundation

// Only the native Motion validator supplies packets. No wire extensions, text or PCM.
struct NativeSignals {
    private var contactUntil = -1.0
    private var gaze: SIMD2<Double>?
    private var lastInteraction: Double?
    private var previous = Intent.idle

    mutating func input(_ packet: NSDictionary?, at t: Double, invite: Bool, energy: Double?,
                        tap: Bool, pointer: SIMD2<Double>?, cancel: Bool) -> Signal {
        var phase = Intent(rawValue:packet?["phase"] as? String ?? "") ?? .idle
        // Local narration can outlive the Core speaking lease. Change only
        // the visual intent, never the accepted packet or receipt phase.
        if energy != nil { phase = .speaking }
        if tap { contactUntil = t+1.1 }
        if cancel { gaze = nil }
        if let p = pointer { gaze = Signal.pointer(p.x,p.y) }
        if phase == .idle {
            if invite { phase = .invite }
            else if t < contactUntil { phase = .touch }
        }
        if lastInteraction == nil || tap || pointer != nil || phase != previous { lastInteraction = t }
        previous = phase
        let level = energy.map { $0.isFinite ? max(0,min(1,$0)) : 0 }
        return Signal(state:phase,gaze:gaze,speechEnergy:level,contact:tap)
    }

    func quiet(_ t: Double) -> Bool { previous == .idle && t-(lastInteraction ?? t) >= 15 }
}
