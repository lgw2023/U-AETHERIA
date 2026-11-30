import Foundation

/// Foreground-only renderer ownership for the local iOS preview.
///
/// The host owns the actual renderer and its resources. A request identifies one
/// renderer lifetime; removing or replacing it requires the host to destroy that
/// renderer. A first-frame receipt is valid only for the current request. This
/// type performs no loading, scheduling, rendering, or production synchronization.
public struct AvatarPreviewSession: Equatable, Sendable {
    public enum Mode: String, Equatable, Sendable {
        case animated
        case staticFrame
    }

    public struct Context: Equatable, Sendable {
        /// An opaque local resource identity, not an endpoint or credential.
        public var sourceID: String?
        public var hasCharacter: Bool
        /// The host combines scene activity and companion-page visibility.
        public var isVisible: Bool
        public var reduceMotion: Bool
        public var lowPower: Bool
        public var thermalLimited: Bool
        public var userPaused: Bool

        public init(
            sourceID: String? = nil,
            hasCharacter: Bool = false,
            isVisible: Bool = false,
            reduceMotion: Bool = false,
            lowPower: Bool = false,
            thermalLimited: Bool = false,
            userPaused: Bool = false
        ) {
            self.sourceID = sourceID
            self.hasCharacter = hasCharacter
            self.isVisible = isVisible
            self.reduceMotion = reduceMotion
            self.lowPower = lowPower
            self.thermalLimited = thermalLimited
            self.userPaused = userPaused
        }
    }

    public struct Request: Equatable, Sendable, Identifiable {
        public let generation: UInt64
        public let sourceID: String
        public let mode: Mode

        public var id: UInt64 { generation }
    }

    public enum PlaceholderReason: String, Equatable, Sendable {
        case noCharacter
        case noSource
        case inactive
    }

    /// Fixed categories keep URLs, local paths, and WebKit error text out of state.
    public enum Failure: String, Equatable, Sendable {
        case loadFailed
        case firstFrameTimeout
        case webProcessTerminated
        case invalidMessage
    }

    public enum Phase: Equatable, Sendable {
        case placeholder(PlaceholderReason)
        case loading
        case displayed
        case failed(Failure)
    }

    public private(set) var context = Context()
    public private(set) var request: Request?
    public private(set) var phase: Phase = .placeholder(.noCharacter)
    /// Last issued request identity. Identities are never reset during a session.
    public private(set) var generation: UInt64 = 0

    private struct Intent: Equatable, Sendable {
        let sourceID: String
        let mode: Mode
    }

    // Retained after failure so identical UI updates cannot create a retry loop.
    private var intent: Intent?

    public init(context: Context = Context()) {
        update(context)
    }

    /// Reconcile ownership with current visibility, resource identity and policy.
    /// Multiple reasons for a static frame share one effective mode; changing a
    /// reason without changing that mode does not reload an otherwise valid view.
    public mutating func update(_ context: Context) {
        self.context = context
        let next = desiredIntent
        guard next != intent else {
            if next == nil { phase = .placeholder(placeholderReason) }
            return
        }

        intent = next
        guard let next else {
            request = nil
            phase = .placeholder(placeholderReason)
            return
        }
        begin(next)
    }

    /// Loading/navigation completion is insufficient. The host calls this only
    /// after validating an actual first frame from this renderer lifetime.
    @discardableResult
    public mutating func receiveFirstFrame(generation: UInt64) -> Bool {
        guard request?.generation == generation, phase == .loading else {
            return false
        }
        phase = .displayed
        return true
    }

    /// A failed renderer is no longer owned, even if it previously showed a frame.
    /// The host must release it and ignore any further callbacks from that view.
    @discardableResult
    public mutating func fail(generation: UInt64, reason: Failure) -> Bool {
        guard request?.generation == generation else { return false }
        request = nil
        phase = .failed(reason)
        return true
    }

    /// Retry is an explicit user action, available only after a failure while the
    /// current context still permits rendering. It always creates a new identity.
    @discardableResult
    public mutating func retry() -> Bool {
        guard case .failed = phase,
              let intent,
              intent == desiredIntent else { return false }
        begin(intent)
        return true
    }

    private var desiredIntent: Intent? {
        guard context.hasCharacter,
              context.isVisible,
              let sourceID = context.sourceID,
              !sourceID.isEmpty else { return nil }
        let staticFrame = context.reduceMotion || context.lowPower
            || context.thermalLimited || context.userPaused
        return Intent(sourceID: sourceID, mode: staticFrame ? .staticFrame : .animated)
    }

    private var placeholderReason: PlaceholderReason {
        if !context.hasCharacter { return .noCharacter }
        if context.sourceID == nil || context.sourceID?.isEmpty == true { return .noSource }
        return .inactive
    }

    private mutating func begin(_ intent: Intent) {
        // Checked arithmetic deliberately refuses identity reuse on exhaustion.
        generation += 1
        request = Request(generation: generation, sourceID: intent.sourceID, mode: intent.mode)
        phase = .loading
    }
}
