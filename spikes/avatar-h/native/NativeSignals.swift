import Foundation

// Only the native Motion validator supplies packets. No wire extensions, text or PCM.
struct NativeSignals {
    private var contactUntil = -1.0
    private var gaze: SIMD2<Double>?
    private var energy: Double?
    private var energyUntil = -1.0
    private var command: String?
    private var lastInteraction: Double?
    private var previous = Intent.idle

    mutating func accept(_ packet: NSDictionary?) {
        let id = packet?["phase"] as? String == "speaking" ? packet?["command_id"] as? String : nil
        if command != id { energy = nil; energyUntil = -1 }
        command = id
    }

    mutating func playback(_ value: Double, at t: Double) {
        guard command != nil else { return }
        energy = value.isFinite ? max(0,min(1,value)) : 0
        energyUntil = t+0.12
    }

    mutating func input(_ packet: NSDictionary?, at t: Double, invite: Bool,
                        tap: Bool, pointer: SIMD2<Double>?, cancel: Bool) -> Signal {
        accept(packet)
        var phase = Intent(rawValue:packet?["phase"] as? String ?? "") ?? .idle
        if tap { contactUntil = t+1.1 }
        if cancel { gaze = nil }
        if let p = pointer { gaze = Signal.pointer(p.x,p.y) }
        if phase == .idle {
            if invite { phase = .invite }
            else if t < contactUntil { phase = .touch }
        }
        if lastInteraction == nil || tap || pointer != nil || phase != previous { lastInteraction = t }
        previous = phase
        // A missing playback source uses the offline envelope. Once audio takes
        // authority, starvation is silence until the command changes.
        let level = phase == .speaking ? energy.map { t <= energyUntil ? $0 : 0 } : 0
        return Signal(state:phase,gaze:gaze,speechEnergy:level,contact:tap)
    }

    func quiet(_ t: Double) -> Bool { previous == .idle && t-(lastInteraction ?? t) >= 15 }
}
