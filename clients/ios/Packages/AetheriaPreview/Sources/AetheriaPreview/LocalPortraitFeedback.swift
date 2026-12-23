import Foundation

/// A single, explicitly triggered local UI acknowledgement. No timers,
/// image changes, dialogue, persistence, or Core events belong to this value.
public struct LocalPortraitFeedback: Equatable, Sendable {
    public private(set) var isEnabled = true
    public private(set) var activeToken: UUID?

    public init() {}

    /// Repeated taps during the same acknowledgement do not enqueue work.
    @discardableResult
    public mutating func begin(isAvailable: Bool) -> UUID? {
        guard isAvailable, isEnabled, activeToken == nil else { return nil }
        let token = UUID()
        activeToken = token
        return token
    }

    /// Only the current acknowledgement may finish.
    @discardableResult
    public mutating func finish(_ token: UUID) -> Bool {
        guard activeToken == token else { return false }
        activeToken = nil
        return true
    }

    /// Visibility and source changes retire feedback without changing the
    /// user's process-local pause preference.
    public mutating func retire() {
        activeToken = nil
    }

    public mutating func setEnabled(_ enabled: Bool) {
        isEnabled = enabled
        if !enabled { retire() }
    }
}
