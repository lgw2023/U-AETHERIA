import Foundation

/// Deterministic, in-memory client state for the IOS-03 dialogue experiment.
/// These phases and limits are local UI policy, not a frozen transport contract.
/// The caller supplies a separately owned Mock authority and schedules callbacks.
public struct DialoguePreviewSession: Equatable, Sendable {
    public enum Phase: String, Equatable, Sendable {
        case idle, submitting, accepted, streaming, cancelRequested, reconciling
        case completed, interrupted, unknown, failed
    }

    public enum Suspension: String, Equatable, Sendable {
        case offline, background
    }

    public enum Issue: String, Equatable, Sendable {
        case invalidAcceptance, sequenceGap, conflictingDelta, invalidCompletion
        case bufferLimit, transport, invalidSnapshot
    }

    /// Immutable identity of one explicit submission, retained through recovery.
    /// `expectedGeneration` is the Mock authority's generation, not a callback lease.
    public struct Request: Equatable, Sendable {
        public let requestID: String
        public let idempotencyKey: String
        public let receiptID: String
        public let characterID: String
        public let conversationID: String
        public let expectedGeneration: Int
        public let text: String
    }

    /// An opaque local callback lease. Retiring a stream never reuses its lease.
    public struct CallbackToken: Equatable, Hashable, Sendable {
        public let requestID: String
        public let lease: UInt64
    }

    public struct CommittedMessage: Equatable, Sendable, Identifiable {
        public let id: String
        public let text: String

        public init(id: String, text: String) {
            self.id = id
            self.text = text
        }
    }

    /// Cancellation is its own operation; its completion does not complete a turn.
    public struct Cancellation: Equatable, Sendable {
        public let operationID: String
        public let status: String
    }

    public static let partialCharacterLimit = 16_000
    public static let partialByteLimit = 65_536
    public static let deltaLimit = 1_024
    public static let committedMessageLimit = 32
    public static let toolLimit = 32

    public private(set) var request: Request?
    public private(set) var callbackToken: CallbackToken?
    public private(set) var phase: Phase = .idle
    public private(set) var turnID: String?
    public private(set) var messageID: String?
    public private(set) var partialText = ""
    public private(set) var committedMessages: [CommittedMessage] = []
    public private(set) var cancellation: Cancellation?
    public private(set) var tools: [String: String] = [:]
    public private(set) var suspension: Suspension?
    public private(set) var issue: Issue?

    private var requestSequence: UInt64 = 0
    private var leaseSequence: UInt64 = 0
    private var deltas: [Int: String] = [:]
    private var lastSequence = 0
    private var cancellationRequested = false

    public init() {}

    public var canBegin: Bool {
        suspension == nil && [.idle, .completed, .interrupted, .failed].contains(phase)
    }

    public var canCancel: Bool {
        suspension == nil && turnID != nil && !cancellationRequested
            && [.accepted, .streaming].contains(phase)
    }

    public var canReconcile: Bool {
        request != nil && suspension == nil
            && [.reconciling, .unknown, .cancelRequested].contains(phase)
    }

    public var isBusy: Bool {
        request != nil && ![.completed, .interrupted, .failed].contains(phase)
    }

    /// Called once, after an explicit user send. Recovery never calls this method.
    @discardableResult
    public mutating func begin(
        text: String, receiptID: String, characterID: String,
        conversationID: String = "synthetic-conversation", expectedGeneration: Int = 0
    ) -> CallbackToken? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard canBegin, !trimmed.isEmpty, trimmed.count <= PreviewSession.draftLimit,
              !receiptID.isEmpty, !characterID.isEmpty, !conversationID.isEmpty,
              expectedGeneration >= 0, requestSequence < UInt64.max,
              leaseSequence < UInt64.max else { return nil }
        requestSequence += 1
        let identifier = "mock-dialogue-request-\(requestSequence)"
        request = Request(
            requestID: identifier, idempotencyKey: "mock-dialogue-key-\(requestSequence)",
            receiptID: receiptID, characterID: characterID, conversationID: conversationID,
            expectedGeneration: expectedGeneration, text: trimmed
        )
        turnID = nil
        messageID = nil
        partialText = ""
        committedMessages = []
        cancellation = nil
        cancellationRequested = false
        tools = [:]
        deltas = [:]
        lastSequence = 0
        issue = nil
        phase = .submitting
        return renewToken()
    }

    @discardableResult
    public mutating func receiveAccepted(
        token: CallbackToken, requestID: String, turnID: String, status: String = "accepted"
    ) -> Bool {
        guard matches(token), request?.requestID == requestID,
              [.submitting, .accepted].contains(phase) else { return false }
        guard !turnID.isEmpty, ["accepted", "queued"].contains(status),
              self.turnID == nil || self.turnID == turnID else {
            requireReconciliation(.invalidAcceptance)
            return false
        }
        let changed = self.turnID != turnID || phase != .accepted
        self.turnID = turnID
        phase = .accepted
        return changed
    }

    /// Sequence numbers start at one in this Mock candidate. Duplicate content is
    /// ignored; gaps/conflicts retire the entire stream instead of guessing a repair.
    @discardableResult
    public mutating func receiveDelta(
        token: CallbackToken, turnID: String, messageID: String,
        sequence: Int, text: String
    ) -> Bool {
        guard matches(token), self.turnID == turnID,
              [.accepted, .streaming].contains(phase) else { return false }
        guard !messageID.isEmpty, self.messageID == nil || self.messageID == messageID else {
            requireReconciliation(.conflictingDelta)
            return false
        }
        if let previous = deltas[sequence] {
            if previous != text { requireReconciliation(.conflictingDelta) }
            return false
        }
        guard sequence == lastSequence + 1 else {
            requireReconciliation(.sequenceGap)
            return false
        }
        guard deltas.count < Self.deltaLimit,
              partialText.utf8.count + text.utf8.count <= Self.partialByteLimit else {
            requireReconciliation(.bufferLimit)
            return false
        }
        let candidate = partialText + text
        guard candidate.count <= Self.partialCharacterLimit else {
            requireReconciliation(.bufferLimit)
            return false
        }
        self.messageID = messageID
        partialText = candidate
        deltas[sequence] = text
        lastSequence = sequence
        phase = .streaming
        return true
    }

    /// A stream hint never promotes provisional text into committed messages.
    @discardableResult
    public mutating func receiveCompletionHint(
        token: CallbackToken, turnID: String, messageID: String, finalSequence: Int
    ) -> Bool {
        guard matches(token), self.turnID == turnID,
              [.accepted, .streaming].contains(phase) else { return false }
        guard !messageID.isEmpty,
              self.messageID == nil || self.messageID == messageID,
              finalSequence >= 0, finalSequence == lastSequence else {
            requireReconciliation(.invalidCompletion)
            return false
        }
        self.messageID = messageID
        requireReconciliation(nil)
        return true
    }

    /// Stop accepting old deltas immediately. The new lease belongs to the cancel
    /// request; receiving an HTTP 202 still leaves the original turn unresolved.
    @discardableResult
    public mutating func requestCancellation() -> CallbackToken? {
        guard canCancel, leaseSequence < UInt64.max else { return nil }
        cancellationRequested = true
        phase = .cancelRequested
        issue = nil
        deltas = [:]
        return renewToken()
    }

    @discardableResult
    public mutating func receiveCancellationAccepted(
        token: CallbackToken, operationID: String, status: String = "accepted"
    ) -> Bool {
        guard matches(token), cancellationRequested, phase == .cancelRequested,
              !operationID.isEmpty, Self.operationStatuses.contains(status),
              cancellation == nil || cancellation?.operationID == operationID else { return false }
        let value = Cancellation(operationID: operationID, status: status)
        guard cancellation != value else { return false }
        cancellation = value
        return true
    }

    /// A new query lease supersedes all older stream, cancel and query callbacks.
    /// It retains the original request identity, text, authority generation and turn.
    @discardableResult
    public mutating func beginReconciliation() -> CallbackToken? {
        guard canReconcile, leaseSequence < UInt64.max else { return nil }
        phase = .reconciling
        return renewToken()
    }

    /// Applies a snapshot from the separately owned Mock authority. The real GET
    /// turn status remains open-ended; unrecognized statuses stay unresolved.
    /// Message content is a full authoritative replacement, never a delta append.
    @discardableResult
    public mutating func receiveSnapshot(
        token: CallbackToken, turnID: String, status: String,
        messages: [CommittedMessage], cancellationStatus: String? = nil,
        tools incomingTools: [String: String] = [:]
    ) -> Bool {
        guard matches(token), phase == .reconciling else { return false }
        guard !turnID.isEmpty, self.turnID == nil || self.turnID == turnID,
              messages.count <= Self.committedMessageLimit,
              Set(messages.map(\.id)).count == messages.count,
              messages.allSatisfy({ !$0.id.isEmpty }),
              messages.reduce(0, { $0 + $1.text.utf8.count }) <= Self.partialByteLimit,
              incomingTools.count <= Self.toolLimit,
              incomingTools.allSatisfy({ !$0.key.isEmpty && !$0.value.isEmpty }),
              cancellationStatus == nil || Self.operationStatuses.contains(cancellationStatus!) else {
            requireReconciliation(.invalidSnapshot)
            return false
        }
        self.turnID = turnID
        committedMessages = messages
        if let cancellation, let cancellationStatus {
            self.cancellation = Cancellation(operationID: cancellation.operationID, status: cancellationStatus)
        }
        mergeTools(incomingTools)
        callbackToken = nil
        deltas = [:]
        issue = nil
        switch status {
        case "completed":
            // A completed turn can legitimately have no assistant text (for example,
            // tool-only work); provisional text is never used to invent that text.
            phase = .completed
            partialText = ""
        case "interrupted", "cancelled":
            phase = .interrupted
            partialText = ""
        case "failed":
            phase = .failed
            partialText = ""
        default:
            phase = .unknown
        }
        return true
    }

    /// Tool state is independent of response text and cancellation. Once a tool
    /// is reported completed, a later cancel projection cannot undo that fact.
    @discardableResult
    public mutating func receiveToolStatus(
        token: CallbackToken, turnID: String, toolCallID: String, status: String
    ) -> Bool {
        guard matches(token), self.turnID == turnID,
              [.accepted, .streaming].contains(phase), !toolCallID.isEmpty, !status.isEmpty,
              tools[toolCallID] != nil || tools.count < Self.toolLimit else { return false }
        let previous = tools[toolCallID]
        mergeTools([toolCallID: status])
        return previous != tools[toolCallID]
    }

    /// Connectivity and scene changes retire callbacks synchronously. Calling code
    /// may continue editing the separate draft while this request is suspended.
    @discardableResult
    public mutating func suspend(_ reason: Suspension) -> Bool {
        guard request != nil, isBusy else { return false }
        let changed = suspension != reason || callbackToken != nil
        suspension = reason
        callbackToken = nil
        phase = .reconciling
        deltas = [:]
        return changed
    }

    /// Resume only permits a query of the original operation; it starts no send.
    @discardableResult
    public mutating func resume() -> Bool {
        guard suspension != nil else { return false }
        suspension = nil
        phase = .reconciling
        return true
    }

    /// A transport failure is an unknown result, never permission to resubmit.
    @discardableResult
    public mutating func fail(token: CallbackToken, reason: Issue = .transport) -> Bool {
        guard matches(token) else { return false }
        callbackToken = nil
        phase = .unknown
        issue = reason
        deltas = [:]
        return true
    }

    /// Clears all content and retires all callbacks, but not the monotonic identity
    /// counters. Resetting the surrounding preview cannot resurrect an old lease.
    @discardableResult
    public mutating func retire() -> Bool {
        guard request != nil || suspension != nil || phase != .idle else { return false }
        request = nil
        callbackToken = nil
        phase = .idle
        turnID = nil
        messageID = nil
        partialText = ""
        committedMessages = []
        cancellation = nil
        cancellationRequested = false
        tools = [:]
        suspension = nil
        issue = nil
        deltas = [:]
        lastSequence = 0
        return true
    }

    private static let operationStatuses = ["accepted", "running", "completed", "failed", "unknown", "cancelled"]

    private func matches(_ token: CallbackToken) -> Bool {
        suspension == nil && callbackToken == token && request?.requestID == token.requestID
    }

    private mutating func renewToken() -> CallbackToken? {
        guard let request, leaseSequence < UInt64.max else { return nil }
        leaseSequence += 1
        let token = CallbackToken(requestID: request.requestID, lease: leaseSequence)
        callbackToken = token
        return token
    }

    private mutating func requireReconciliation(_ reason: Issue?) {
        callbackToken = nil
        phase = .reconciling
        issue = reason
        deltas = [:]
    }

    private mutating func mergeTools(_ incoming: [String: String]) {
        for (id, status) in incoming {
            if tools[id] == "completed" { continue }
            if tools[id] != nil || tools.count < Self.toolLimit { tools[id] = status }
        }
    }
}
